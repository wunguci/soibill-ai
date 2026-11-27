"""Ledger loader: nạp ledger.json vào Ledger_Table (Requirement 2.2, 2.6, 2.11).

Hàm kiểm tra là hàm thuần. Việc ghi dùng client DynamoDB truyền vào (boto3 import trễ).
Lỗi chỉ nêu băm của txn_id và tên luật bị vi phạm, không in giá trị txn_id.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from soibill.ledger.ledger_client import _hash_txn_id

TTL_SECONDS = 604_800  # 7 ngày
REQUIRED_KEYS = ("seller_id", "txn_id", "amount_vnd", "datetime", "receiver_account_last4")
# Các thuộc tính được phép chứa chuỗi 5+ chữ số liên tiếp (Requirement 2.6).
DIGIT_RUN_EXEMPT = frozenset({"seller_id", "txn_id", "amount_vnd", "datetime", "expires_at"})

RULE_MISSING_FIELD = "REQUIRED_FIELD_MISSING"
RULE_BAD_TYPE = "FIELD_TYPE_INVALID"
RULE_LAST4 = "RECEIVER_LAST4_NOT_4_DIGITS"
RULE_DIGIT_RUN = "DIGIT_RUN_5_OR_MORE"

_LAST4_RE = re.compile(r"[0-9]{4}")
_DIGIT_RUN_RE = re.compile(r"[0-9]{5,}")
_BATCH_SIZE = 25  # giới hạn của BatchWriteItem


def hash_txn_id(txn_id: object) -> str:
    """Băm một chiều txn_id chỉ dùng để ghi nhật ký; dùng chung hàm của ledger_client."""
    return _hash_txn_id(txn_id)


@dataclass(frozen=True)
class LoadError:
    txn_id_hash: str
    rule: str
    attribute: str

    def __str__(self) -> str:
        return f"rejected txn_id_hash={self.txn_id_hash} rule={self.rule} attribute={self.attribute}"


@dataclass
class LoadReport:
    total: int = 0
    valid: int = 0
    written: int = 0
    errors: list[LoadError] = field(default_factory=list)

    @property
    def rejected(self) -> int:
        return len(self.errors)


def validate_record(record: Any) -> LoadError | None:
    """Trả None nếu hợp lệ, ngược lại trả lỗi đầu tiên tìm thấy."""
    if not isinstance(record, dict):
        return LoadError(hash_txn_id(""), RULE_BAD_TYPE, "<record>")
    h = hash_txn_id(record.get("txn_id", ""))
    for key in REQUIRED_KEYS:
        if key not in record or record[key] is None:
            return LoadError(h, RULE_MISSING_FIELD, key)
    for key in ("seller_id", "txn_id", "datetime"):
        if not isinstance(record[key], str) or not record[key]:
            return LoadError(h, RULE_BAD_TYPE, key)
    if isinstance(record["amount_vnd"], bool) or not isinstance(record["amount_vnd"], int):
        return LoadError(h, RULE_BAD_TYPE, "amount_vnd")
    last4 = record["receiver_account_last4"]
    if not isinstance(last4, str) or _LAST4_RE.fullmatch(last4) is None:
        return LoadError(h, RULE_LAST4, "receiver_account_last4")
    for key, value in record.items():
        if key in DIGIT_RUN_EXEMPT:
            continue
        if _DIGIT_RUN_RE.search(str(value)):
            return LoadError(h, RULE_DIGIT_RUN, str(key))
    return None


def prepare_item(record: dict, now: int) -> dict:
    """Bản sao của record với expires_at = now + 604800 (số nguyên giây Unix)."""
    item = dict(record)
    item["expires_at"] = int(now) + TTL_SECONDS
    return item


def _to_dynamo(item: dict) -> dict:
    out = {}
    for k, v in item.items():
        if isinstance(v, int) and not isinstance(v, bool):
            out[k] = {"N": str(v)}
        else:
            out[k] = {"S": str(v)}
    return out


def _write_batch(client: Any, table: str, items: list[dict], retries: int = 5) -> None:
    requests = [{"PutRequest": {"Item": _to_dynamo(i)}} for i in items]
    for attempt in range(retries + 1):
        resp = client.batch_write_item(RequestItems={table: requests})
        requests = (resp.get("UnprocessedItems") or {}).get(table, [])
        if not requests:
            return
        time.sleep(min(0.05 * 2**attempt, 1.0))
    raise RuntimeError("BatchWriteItem left unprocessed items")


def load_records(
    records: Iterable[Any],
    *,
    client: Any | None,
    table: str | None,
    now: int | None = None,
    dry_run: bool = False,
) -> LoadReport:
    """Kiểm tra từng bản ghi, ghi các bản hợp lệ, bỏ qua bản lỗi và vẫn nạp phần còn lại."""
    report = LoadReport()
    write_time = int(time.time()) if now is None else int(now)
    pending: list[dict] = []
    for record in records:
        report.total += 1
        err = validate_record(record)
        if err is not None:
            report.errors.append(err)
            continue
        report.valid += 1
        pending.append(prepare_item(record, write_time))
        if len(pending) >= _BATCH_SIZE:
            if not dry_run:
                _write_batch(client, table, pending)
            report.written += 0 if dry_run else len(pending)
            pending = []
    if pending:
        if not dry_run:
            _write_batch(client, table, pending)
        report.written += 0 if dry_run else len(pending)
    return report


def _make_client() -> Any:
    import boto3  # import trễ

    return boto3.client("dynamodb", region_name=os.environ["AWS_REGION"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m soibill.ledger.loader")
    parser.add_argument("--file", required=True, help="đường dẫn ledger.json")
    parser.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra, không ghi")
    args = parser.parse_args(argv)

    with open(args.file, encoding="utf-8") as fh:
        records = json.load(fh)
    if not isinstance(records, list):
        print("error: ledger file must contain a JSON array", file=sys.stderr)
        return 2

    client = table = None
    if not args.dry_run:
        table = os.environ.get("LEDGER_TABLE", "")
        if not table or not os.environ.get("AWS_REGION"):
            print("error: LEDGER_TABLE and AWS_REGION must be set", file=sys.stderr)
            return 2
        client = _make_client()

    report = load_records(records, client=client, table=table, dry_run=args.dry_run)
    for err in report.errors:
        print(str(err), file=sys.stderr)
    print(
        f"total={report.total} valid={report.valid} rejected={report.rejected} "
        f"written={report.written} dry_run={args.dry_run}"
    )
    return 0 if report.rejected == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
