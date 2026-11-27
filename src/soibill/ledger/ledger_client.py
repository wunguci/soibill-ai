"""Ledger_Client: truy cập DynamoDB cho Ledger_Table.

Chỉ module này import boto3 (import trễ, tạo client một lần cho mỗi môi trường
thực thi). Chính sách lỗi: mỗi lệnh gọi có giới hạn 200 ms và đúng một lần thử
lại, tối đa 4 lệnh gọi và 500 ms cho một yêu cầu; mọi lỗi cho kết quả
``LedgerClientError``, không bao giờ đoán kết quả.

Phân trang: ``query_seller`` chỉ gọi Query một lần (yêu cầu 14.3, tối đa 2 lệnh
gọi khi không lỗi). Nếu DynamoDB báo còn trang sau (``LastEvaluatedKey``), danh
sách chưa đầy đủ nên không thể kết luận ``no_ledger``/``not_found``/ứng viên
duy nhất; hàm trả ``DYNAMODB_UNAVAILABLE`` thay vì dùng kết quả cắt.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from datetime import datetime as _datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Callable

from soibill import config
from soibill.utils.logger import get_logger

log = get_logger(__name__)

CALL_TIMEOUT_MS = 200
BUDGET_LIMIT_MS = 500
MAX_CALLS = 4

BRAND_IDS = ("vi_mau", "ngan_hang_sen", "ngan_hang_lua")


@dataclass(frozen=True)
class LedgerEntry:
    seller_id: str
    txn_id: str
    amount_vnd: int
    datetime: str  # ISO 8601 có múi giờ
    sender_name: str
    receiver_account_last4: str  # đúng 4 chữ số
    brand: str  # một trong BRAND_IDS
    expires_at: int  # Unix seconds


class LedgerClientError(Enum):
    DYNAMODB_UNAVAILABLE = "DYNAMODB_UNAVAILABLE"  # lỗi sau thử lại, hoặc quá ngân sách 500 ms
    ENTRY_INVALID = "ENTRY_INVALID"  # mục đọc được không qua kiểm tra thuộc tính


# ---------------------------------------------------------------------------
# Ngân sách và client
# ---------------------------------------------------------------------------


def _now_ms() -> float:
    return time.monotonic() * 1000.0


class Budget:
    """Ngân sách một yêu cầu: 500 ms và tối đa 4 lệnh gọi DynamoDB.

    ``start_ms`` là mốc bắt đầu handler (đồng hồ đơn điệu, mili giây). ``clock``
    cho phép test điều khiển thời gian.
    """

    def __init__(
        self,
        start_ms: float | None = None,
        limit_ms: int = BUDGET_LIMIT_MS,
        max_calls: int = MAX_CALLS,
        clock: Callable[[], float] = _now_ms,
    ) -> None:
        self._clock = clock
        self.start_ms = clock() if start_ms is None else start_ms
        self.limit_ms = limit_ms
        self.max_calls = max_calls
        self.calls = 0

    def elapsed_ms(self) -> int:
        return max(0, int(self._clock() - self.start_ms))

    def remaining_ms(self) -> int:
        return max(0, self.limit_ms - self.elapsed_ms())

    def exhausted(self) -> bool:
        return self.elapsed_ms() >= self.limit_ms

    def can_call(self) -> bool:
        return self.calls < self.max_calls and not self.exhausted()

    def record_call(self) -> None:
        self.calls += 1


_client: Any = None


def set_client(client: Any) -> None:
    """Gán client (test hoặc môi trường thực thi); ``None`` để tạo lại."""
    global _client
    _client = client


def _get_client() -> Any:
    """Tạo client boto3 một lần cho mỗi môi trường thực thi (import trễ)."""
    global _client
    if _client is None:
        import boto3  # noqa: PLC0415 - import trễ, chỉ module này dùng boto3
        from botocore.config import Config  # noqa: PLC0415

        cfg = Config(
            connect_timeout=CALL_TIMEOUT_MS / 1000.0,
            read_timeout=CALL_TIMEOUT_MS / 1000.0,
            retries={"max_attempts": 1, "mode": "standard"},  # module tự thử lại
        )
        _client = boto3.client("dynamodb", region_name=config.aws_region() or None, config=cfg)
    return _client


def _log_error(exc_or_name: BaseException | str, budget: Budget) -> None:
    name = exc_or_name if isinstance(exc_or_name, str) else type(exc_or_name).__name__
    log.warning("dynamodb_error", extra={"error_class": name, "elapsed_ms": budget.elapsed_ms()})


# ---------------------------------------------------------------------------
# Chuyển đổi attribute-value (client mức thấp) và kiểm tra mục
# ---------------------------------------------------------------------------

_LAST4 = re.compile(r"^[0-9]{4}$")


def _to_av(value: str) -> dict[str, str]:
    return {"S": value}


def _from_av(av: Any) -> Any:
    """Attribute-value -> giá trị Python. Kiểu lạ giữ nguyên để bước kiểm tra loại bỏ."""
    if isinstance(av, dict) and len(av) == 1:
        (kind, raw), = av.items()
        if kind == "S" and isinstance(raw, str):
            return raw
        if kind == "N" and isinstance(raw, str):
            try:
                return Decimal(raw)
            except InvalidOperation:
                return av
    return av


def _deserialize(item: dict) -> dict:
    return {k: _from_av(v) for k, v in item.items()}


def _hash_txn_id(txn_id: Any) -> str:
    """Băm một chiều (SHA-256, 16 hex đầu) chỉ để ghi nhật ký."""
    raw = txn_id if isinstance(txn_id, str) else repr(txn_id)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value():
        return int(value)
    return None


def _validate_entry(item: dict) -> LedgerEntry | None:
    """Trả ``LedgerEntry`` hợp lệ, hoặc ``None`` (loại bỏ, ghi băm ``txn_id``)."""
    entry = _build_entry(item)
    if entry is None:
        log.warning("ledger_entry_discarded", extra={"txn_id_hash": _hash_txn_id(item.get("txn_id"))})
    return entry


def _build_entry(item: dict) -> LedgerEntry | None:
    seller_id = item.get("seller_id")
    txn_id = item.get("txn_id")
    sender = item.get("sender_name")
    last4 = item.get("receiver_account_last4")
    brand = item.get("brand")
    dt = item.get("datetime")
    if not isinstance(seller_id, str) or not seller_id:
        return None
    if not isinstance(txn_id, str) or not txn_id:
        return None
    if not isinstance(sender, str) or not isinstance(dt, str):
        return None
    if not isinstance(last4, str) or not _LAST4.match(last4):
        return None
    if not isinstance(brand, str) or brand not in BRAND_IDS:
        return None
    amount = _as_int(item.get("amount_vnd"))
    if amount is None or amount < 1:
        return None
    expires = _as_int(item.get("expires_at"))
    if expires is None:
        return None
    try:
        parsed = _datetime.fromisoformat(dt)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return LedgerEntry(
        seller_id=seller_id,
        txn_id=txn_id,
        amount_vnd=amount,
        datetime=dt,
        sender_name=sender,
        receiver_account_last4=last4,
        brand=brand,
        expires_at=expires,
    )


def _is_expired(entry: LedgerEntry, now: _datetime) -> bool:
    return entry.expires_at <= int(now.timestamp())


# ---------------------------------------------------------------------------
# Lệnh gọi có thử lại
# ---------------------------------------------------------------------------


def _call_with_retry(op: Callable[[Any], Any], budget: Budget, client: Any = None) -> Any:
    """Chạy ``op(client)``; lỗi thì thử lại đúng một lần nếu còn ngân sách.

    Trả kết quả của ``op`` hoặc ``LedgerClientError.DYNAMODB_UNAVAILABLE``.
    """
    try:
        client = client if client is not None else _get_client()
    except Exception as exc:  # noqa: BLE001
        _log_error(exc, budget)
        return LedgerClientError.DYNAMODB_UNAVAILABLE
    for _attempt in range(2):  # lần đầu + đúng một lần thử lại
        if not budget.can_call():
            _log_error("BudgetExhausted", budget)
            return LedgerClientError.DYNAMODB_UNAVAILABLE
        budget.record_call()
        try:
            result = op(client)
        except Exception as exc:  # noqa: BLE001 - mọi lỗi DynamoDB/mạng/timeout
            _log_error(exc, budget)
            continue
        if budget.exhausted():
            _log_error("BudgetExhausted", budget)
            return LedgerClientError.DYNAMODB_UNAVAILABLE
        return result
    return LedgerClientError.DYNAMODB_UNAVAILABLE


def _get_item_with_retry(
    key: dict, *, budget_ms: Budget, client: Any = None
) -> dict | None | LedgerClientError:
    """GetItem (đọc nhất quán). ``None`` khi không có mục; dict đã chuyển kiểu khi có."""
    table = config.ledger_table()
    if not table:
        _log_error("MissingTableName", budget_ms)
        return LedgerClientError.DYNAMODB_UNAVAILABLE
    av_key = {k: _to_av(v) for k, v in key.items()}

    def op(c: Any) -> dict | None:
        resp = c.get_item(TableName=table, Key=av_key, ConsistentRead=True)
        item = resp.get("Item") if isinstance(resp, dict) else None
        return _deserialize(item) if item else None

    return _call_with_retry(op, budget_ms, client)


def _query_with_retry(
    seller_id: str, *, budget_ms: Budget, client: Any = None
) -> list[dict] | LedgerClientError:
    """Một Query theo ``seller_id`` (đọc nhất quán). Còn trang sau thì coi là lỗi."""
    table = config.ledger_table()
    if not table:
        _log_error("MissingTableName", budget_ms)
        return LedgerClientError.DYNAMODB_UNAVAILABLE

    def op(c: Any) -> list[dict]:
        resp = c.query(
            TableName=table,
            KeyConditionExpression="seller_id = :s",
            ExpressionAttributeValues={":s": _to_av(seller_id)},
            ConsistentRead=True,
        )
        if resp.get("LastEvaluatedKey"):
            # Danh sách chưa đầy đủ: không được kết luận gì từ nó.
            raise _QueryTruncatedError()
        return [_deserialize(i) for i in resp.get("Items", [])]

    return _call_with_retry_once_if_not_truncated(op, budget_ms, client)


class _QueryTruncatedError(Exception):
    """Query còn trang sau; kết quả không đầy đủ."""


def _call_with_retry_once_if_not_truncated(
    op: Callable[[Any], Any], budget: Budget, client: Any
) -> Any:
    # Cắt cụt mang tính xác định, thử lại không giúp: dừng ngay, không tốn lệnh gọi.
    def guarded(c: Any) -> Any:
        try:
            return op(c)
        except _QueryTruncatedError:
            return _TRUNCATED

    result = _call_with_retry(guarded, budget, client)
    if result is _TRUNCATED:
        _log_error("QueryTruncated", budget)
        return LedgerClientError.DYNAMODB_UNAVAILABLE
    return result


_TRUNCATED = object()


# ---------------------------------------------------------------------------
# API công khai
# ---------------------------------------------------------------------------


def exact_lookup(
    seller_id: str,
    normalized_txn_id: str,
    now: _datetime,
    *,
    budget_ms: Budget,
    client: Any = None,
) -> LedgerEntry | None | LedgerClientError:
    """GetItem theo (seller_id, txn_id đã chuẩn hóa).

    ``None``: không có mục, hoặc mục đã hết hạn (Expired_Entry coi như vắng).
    Mục đọc được nhưng không hợp lệ cho ``ENTRY_INVALID`` (handler trả ``unavailable``).
    """
    item = _get_item_with_retry(
        {"seller_id": seller_id, "txn_id": normalized_txn_id}, budget_ms=budget_ms, client=client
    )
    if isinstance(item, LedgerClientError) or item is None:
        return item
    entry = _validate_entry(item)
    if entry is None or entry.seller_id != seller_id or entry.txn_id != normalized_txn_id:
        return LedgerClientError.ENTRY_INVALID
    return None if _is_expired(entry, now) else entry


def query_seller(
    seller_id: str,
    now: _datetime,
    *,
    budget_ms: Budget,
    client: Any = None,
) -> list[LedgerEntry] | LedgerClientError:
    """Một Query dùng chung cho Linked_Ledger và Fuzzy_Lookup.

    Bỏ Expired_Entry (``expires_at <= now``), loại mục không hợp lệ (chỉ ghi băm).
    Danh sách rỗng nghĩa là không có mục còn hạn: ``no_ledger``.
    """
    items = _query_with_retry(seller_id, budget_ms=budget_ms, client=client)
    if isinstance(items, LedgerClientError):
        return items
    entries: list[LedgerEntry] = []
    for item in items:
        entry = _validate_entry(item)
        if entry is None or entry.seller_id != seller_id:
            continue
        if not _is_expired(entry, now):
            entries.append(entry)
    return entries
