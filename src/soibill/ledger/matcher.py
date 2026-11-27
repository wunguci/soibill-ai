"""Matcher: logic so sánh thuần (không I/O).

Task 1.1 chỉ định nghĩa mô hình và tập giá trị; hàm so sánh thêm ở nhóm task 2.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# Năm trường so sánh, theo thứ tự cố định (yêu cầu 8.3).
COMPARED_FIELDS = (
    "txn_id",
    "amount_vnd",
    "datetime",
    "sender_name",
    "receiver_account_last4",
)

LEDGER_STATUSES = (
    "match",
    "not_found",
    "mismatch",
    "no_ledger",
    "ambiguous",
    "unavailable",
)

RECONCILE_REASONS = (
    "NONE",
    "INSUFFICIENT_FIELDS",
    "TXN_ID_ABSENT_FROM_LEDGER",
    "LEDGER_ERROR",
    "MULTIPLE_CANDIDATES",
    "INVALID_INPUT",
)

LEDGER_CHECKS = ("match", "mismatch", "not_compared")


@dataclass(frozen=True)
class FieldComparison:
    name: str
    value: str | None
    line_id: int | None
    bbox: list[float] | None
    ledger_value: str | None
    ledger_check: str  # một trong LEDGER_CHECKS

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "value": self.value,
            "line_id": self.line_id,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "ledger_value": self.ledger_value,
            "ledger_check": self.ledger_check,
        }


# Ký tự có thuộc tính Unicode White_Space (str.isspace() rộng hơn: gồm U+001C..U+001F).
_WHITE_SPACE = frozenset(
    [chr(c) for c in range(0x09, 0x0E)]
    + [
        "\u0020", "\u0085", "\u00a0", "\u1680",
        *[chr(c) for c in range(0x2000, 0x200B)],
        "\u2028", "\u2029", "\u202f", "\u205f", "\u3000",
    ]
)


def normalize_txn_id(s: str) -> str:
    """Bỏ mọi ký tự White_Space rồi viết hoa (yêu cầu 3.1)."""
    return "".join(ch for ch in s if ch not in _WHITE_SPACE).upper()


def normalize_name(s: str) -> str:
    """Chuẩn hóa tên theo sáu bước của yêu cầu 3.2."""
    s = unicodedata.normalize("NFC", s)
    s = s.replace("đ", "d").replace("Đ", "D")
    s = "".join(
        ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn"
    )
    s = s.upper()
    s = "".join(
        ch
        for ch in s
        if ch == " " or unicodedata.category(ch)[0] == "L" or unicodedata.category(ch) == "Nd"
    )
    return " ".join(s.split())


def names_compatible(a: str, b: str) -> bool:
    """Hai tên đã chuẩn hóa tương thích: cùng số từ, mỗi cặp từ là tiền tố của nhau.

    Tên rỗng không so sánh được nên trả False (yêu cầu 3.4: không được tính là mismatch;
    người gọi phải kiểm tra rỗng trước để đặt not_compared).
    """
    wa, wb = a.split(), b.split()
    if not wa or not wb or len(wa) != len(wb):
        return False
    return all(x.startswith(y) or y.startswith(x) for x, y in zip(wa, wb))


# ---------------------------------------------------------------------------
# So sánh từng trường (task 2.6): yêu cầu 3.5-3.7, 4.2-4.7, 8.3-8.7
# ---------------------------------------------------------------------------

_AMOUNT_RE = re.compile(r"[0-9]+")
_LAST4_RE = re.compile(r"[0-9]{4}")
_VN_TZ = timezone(timedelta(hours=7))


def _parse_aware_utc(value: str | None) -> datetime | None:
    """ISO 8601 có offset -> UTC, bỏ phần thập phân của giây. Không hợp lệ -> None."""
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    try:
        return dt.astimezone(timezone.utc).replace(microsecond=0)
    except (OverflowError, ValueError):
        return None


def datetime_diff_seconds(a: str | None, b: str | None) -> int | None:
    """Chênh lệch tuyệt đối theo giây nguyên (UTC); None nếu một giá trị không phân tích được."""
    da, db = _parse_aware_utc(a), _parse_aware_utc(b)
    if da is None or db is None:
        return None
    return abs(int((da - db).total_seconds()))


def compare_amount(bill_value: str | None, ledger_amount: int) -> str:
    if bill_value is None:
        return "not_compared"
    if not _AMOUNT_RE.fullmatch(bill_value):
        return "mismatch"
    try:
        return "match" if int(bill_value) == ledger_amount else "mismatch"
    except ValueError:  # chuỗi số quá dài
        return "mismatch"


def compare_datetime(bill_value: str | None, ledger_dt: str, tolerance_s: int) -> str:
    if bill_value is None:
        return "not_compared"
    diff = datetime_diff_seconds(bill_value, ledger_dt)
    if diff is None:
        return "mismatch"
    return "match" if diff <= tolerance_s else "mismatch"


def compare_sender_name(bill_value: str | None, ledger_name: str) -> str:
    if bill_value is None:
        return "not_compared"
    a, b = normalize_name(bill_value), normalize_name(ledger_name)
    if not a or not b:
        return "not_compared"
    return "match" if names_compatible(a, b) else "mismatch"


def compare_last4(bill_value: str | None, ledger_last4: str) -> str:
    if bill_value is None:
        return "not_compared"
    if not _LAST4_RE.fullmatch(bill_value):
        return "mismatch"
    return "match" if bill_value == ledger_last4 else "mismatch"


def _ledger_datetime_text(value: str) -> str:
    """YYYY-MM-DDTHH:MM:SS+07:00 (yêu cầu 8.7); giá trị không phân tích được giữ nguyên."""
    dt = _parse_aware_utc(value)
    if dt is None:
        return value
    return dt.astimezone(_VN_TZ).strftime("%Y-%m-%dT%H:%M:%S+07:00")


def _ledger_values(entry) -> dict[str, str]:
    return {
        "txn_id": entry.txn_id,
        "amount_vnd": str(int(entry.amount_vnd)),
        "datetime": _ledger_datetime_text(entry.datetime),
        "sender_name": entry.sender_name,
        "receiver_account_last4": entry.receiver_account_last4,
    }


def _bbox_list(bbox) -> list[float] | None:
    if bbox is None:
        return None
    return list(bbox.to_list()) if hasattr(bbox, "to_list") else list(bbox)


def build_field_comparisons(
    bill_fields: dict,
    entry,
    tolerance_s: int,
) -> list[FieldComparison]:
    """Đúng năm FieldComparison theo thứ tự COMPARED_FIELDS.

    ``entry`` là LedgerEntry đã chọn hoặc None. ``tolerance_s`` là Time_Tolerance
    (Exact_Lookup) hoặc Fuzzy_Window (một ứng viên fuzzy). Với txn_id: so sánh sau
    chuẩn hóa; bill UNREADABLE -> not_compared. Khi entry là None mọi
    ledger_value là null và mọi ledger_check là not_compared (8.6).
    """
    ledger = _ledger_values(entry) if entry is not None else None
    out: list[FieldComparison] = []
    for name in COMPARED_FIELDS:
        vf = bill_fields.get(name)
        is_read = vf is not None and vf.status == "READ" and vf.value is not None
        value = vf.value if is_read else None
        line_id = vf.line_id if is_read else None
        bbox = _bbox_list(vf.bbox) if is_read else None
        ledger_value = ledger[name] if ledger is not None else None
        if ledger is None or not is_read:
            check = "not_compared"
        elif name == "txn_id":
            check = (
                "match"
                if normalize_txn_id(value) == normalize_txn_id(ledger_value)
                else "mismatch"
            )
        elif name == "amount_vnd":
            check = compare_amount(value, entry.amount_vnd)
        elif name == "datetime":
            check = compare_datetime(value, entry.datetime, tolerance_s)
        elif name == "sender_name":
            check = compare_sender_name(value, entry.sender_name)
        else:
            check = compare_last4(value, entry.receiver_account_last4)
        out.append(FieldComparison(name, value, line_id, bbox, ledger_value, check))
    return out


def matched_on(comparisons: list[FieldComparison]) -> list[str]:
    return [c.name for c in comparisons if c.ledger_check == "match"]


def mismatched_fields(comparisons: list[FieldComparison]) -> list[str]:
    return [c.name for c in comparisons if c.ledger_check == "mismatch"]


# ---------------------------------------------------------------------------
# Chọn ứng viên fuzzy và quyết định trạng thái (task 2.7): yêu cầu 4.8-4.10,
# 5.1-5.8, 6.1-6.3, 8.2, 8.13
# ---------------------------------------------------------------------------

MAX_CANDIDATES = 10

DETAIL_MATCH = "All compared fields agree with the linked ledger."
DETAIL_MISMATCH = "At least one compared field differs from the linked ledger."
DETAIL_TXN_ID_MISMATCH = "The transaction code was not found, but one entry matches the other fields."
DETAIL_ABSENT = "No matching transaction found yet in the linked ledger"
DETAIL_AMBIGUOUS = "More than one ledger entry fits the bill, so none was selected."
DETAIL_NO_LEDGER = "The seller has no linked ledger entries to compare with."


@dataclass(frozen=True)
class Decision:
    """Kết quả quyết định thuần: đủ dữ liệu để dựng ReconcileResult (yêu cầu 8)."""

    status: str
    reason: str
    txn_id: str | None
    candidates_count: int
    comparisons: list[FieldComparison]
    detail: str


def _read_value(bill_fields: dict, name: str) -> str | None:
    vf = bill_fields.get(name)
    if vf is not None and vf.status == "READ" and vf.value is not None:
        return vf.value
    return None


def select_fuzzy_candidates(bill_fields: dict, entries, window_s: int) -> list:
    """Các LedgerEntry thỏa 5.3-5.5. Số tiền và cửa sổ thời gian (gồm biên) luôn áp dụng."""
    amount = _read_value(bill_fields, "amount_vnd")
    when = _read_value(bill_fields, "datetime")
    if amount is None or when is None:
        return []
    sender = _read_value(bill_fields, "sender_name")
    bill_name = normalize_name(sender) if sender is not None else ""
    last4 = _read_value(bill_fields, "receiver_account_last4")

    out = []
    for e in entries:
        if compare_amount(amount, e.amount_vnd) != "match":
            continue
        diff = datetime_diff_seconds(when, e.datetime)
        if diff is None or diff > window_s:
            continue
        if bill_name:
            ledger_name = normalize_name(e.sender_name)
            # 3.10: tên sổ rỗng thì không lọc theo người gửi.
            if ledger_name and not names_compatible(bill_name, ledger_name):
                continue
        if last4 is not None and compare_last4(last4, e.receiver_account_last4) != "match":
            continue
        out.append(e)
    return out


def _decision_from_comparisons(
    comparisons: list[FieldComparison], txn_id: str | None, count: int, *, fuzzy_txn_absent: bool
) -> Decision:
    bad = mismatched_fields(comparisons)
    if bad:
        detail = DETAIL_TXN_ID_MISMATCH if fuzzy_txn_absent else DETAIL_MISMATCH
        return Decision("mismatch", "NONE", txn_id, count, comparisons, detail)
    return Decision("match", "NONE", txn_id, count, comparisons, DETAIL_MATCH)


def decide_status(
    bill_fields: dict,
    *,
    reader_status: str = "OK",
    exact_hit=None,
    entries=(),
    tolerance_s: int,
    window_s: int,
) -> Decision:
    """Quyết định thuần cho yêu cầu 4, 5, 6.

    ``entries`` là mọi LedgerEntry chưa hết hạn của seller (kết quả một lần Query).
    ``exact_hit`` là mục Exact_Lookup (hoặc None). Với exact hit dùng ``tolerance_s``
    (Time_Tolerance) cho trường datetime; với một ứng viên fuzzy dùng ``window_s``
    (Fuzzy_Window) theo 5.6.
    """
    entries = list(entries)
    if reader_status != "OK":
        bill_fields = {}  # coi mọi trường là UNREADABLE (1.9)

    if exact_hit is not None:
        comps = build_field_comparisons(bill_fields, exact_hit, tolerance_s)
        return _decision_from_comparisons(comps, exact_hit.txn_id, 0, fuzzy_txn_absent=False)

    linked = bool(entries)
    txn_raw = _read_value(bill_fields, "txn_id")
    txn_read = txn_raw is not None and normalize_txn_id(txn_raw) != ""
    amount_ok = _read_value(bill_fields, "amount_vnd") is not None
    when_ok = _read_value(bill_fields, "datetime") is not None
    empty = build_field_comparisons(bill_fields, None, tolerance_s)

    if not txn_read and not (amount_ok and when_ok):
        if not linked:
            return Decision("no_ledger", "NONE", None, 0, empty, DETAIL_NO_LEDGER)
        missing = ["txn_id"] + [
            n for n, ok in (("amount_vnd", amount_ok), ("datetime", when_ok)) if not ok
        ]
        detail = "Fields not readable, so the ledger lookup was skipped: " + ", ".join(missing)
        return Decision("not_found", "INSUFFICIENT_FIELDS", None, 0, empty, detail)

    if not linked:
        return Decision("no_ledger", "NONE", None, 0, empty, DETAIL_NO_LEDGER)

    if not (amount_ok and when_ok):  # txn_id READ nhưng không có trong sổ (5.8, không fuzzy)
        return Decision("not_found", "TXN_ID_ABSENT_FROM_LEDGER", None, 0, empty, DETAIL_ABSENT)

    candidates = select_fuzzy_candidates(bill_fields, entries, window_s)
    if not candidates:
        return Decision("not_found", "TXN_ID_ABSENT_FROM_LEDGER", None, 0, empty, DETAIL_ABSENT)
    if len(candidates) >= 2:
        return Decision(
            "ambiguous",
            "MULTIPLE_CANDIDATES",
            None,
            min(len(candidates), MAX_CANDIDATES),
            empty,
            DETAIL_AMBIGUOUS,
        )

    cand = candidates[0]
    comps = build_field_comparisons(bill_fields, cand, window_s)
    if txn_read:
        # 5.7: txn_id đọc được nhưng không có trong sổ -> luôn mismatch, không bao giờ match.
        comps = [
            FieldComparison(c.name, c.value, c.line_id, c.bbox, c.ledger_value, "mismatch")
            if c.name == "txn_id"
            else c
            for c in comps
        ]
    return _decision_from_comparisons(comps, cand.txn_id, 1, fuzzy_txn_absent=txn_read)
