"""ReconcileResult: dựng kết quả hình dạng cố định và tuần tự hóa JSON.

Kết quả là dict thuần JSON (yêu cầu 8). Module này không I/O và không ghi nhật ký.
"""

from __future__ import annotations

import json
from typing import Any

from soibill.ledger.matcher import (
    COMPARED_FIELDS,
    LEDGER_CHECKS,
    LEDGER_STATUSES,
    RECONCILE_REASONS,
    FieldComparison,
)

DETAIL_MAX_LEN = 160
MAX_CANDIDATES = 10

# Từ không được xuất hiện trong chuỗi do hệ thống sinh ra (13.1, 13.5).
BANNED_WORDS = ("fake", "scam", "fraud", "forged", "counterfeit")
# Ba kết luận thuộc tầng 5, so sánh không phân biệt hoa thường (8.9).
VERDICT_STRINGS = ("received", "not_found", "tampered_suspected")

_LEDGER_KEYS = (
    "status",
    "reason",
    "txn_id",
    "matched_on",
    "mismatched_fields",
    "candidates_count",
    "detail",
)
_FIELD_KEYS = ("name", "value", "line_id", "bbox", "ledger_value", "ledger_check")
_TOP_KEYS = ("ledger", "fields", "timings_ms")
_TIMING_KEYS = ("lookup", "match", "total")

DETAIL_INVALID_INPUT = "The bill reading or the request is invalid, so the ledger was not checked."
DETAIL_UNAVAILABLE = "The ledger could not be read in time, so no comparison was made."
DETAIL_INTERNAL_ERROR = "An internal error stopped the ledger check, so no comparison was made."


def check_detail(detail: str) -> str:
    """Trả lại `detail` nếu hợp lệ (1 đến 160 ký tự, không từ cấm), ngược lại ValueError."""
    if not isinstance(detail, str) or not 1 <= len(detail) <= DETAIL_MAX_LEN:
        raise ValueError("detail must be a string of 1 to 160 characters")
    lowered = detail.lower()
    for word in BANNED_WORDS:
        if word in lowered:
            raise ValueError("detail contains a banned word")
    for verdict in VERDICT_STRINGS:
        if verdict in lowered:
            raise ValueError("detail contains a verdict string")
    return detail


def _empty_fields() -> list[dict]:
    return [
        FieldComparison(
            name=name,
            value=None,
            line_id=None,
            bbox=None,
            ledger_value=None,
            ledger_check="not_compared",
        ).to_dict()
        for name in COMPARED_FIELDS
    ]


def _non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _fixed_result(
    status: str, reason: str, detail: str, *, lookup_ms: int, total_ms: int
) -> dict:
    lookup = _non_negative_int(lookup_ms, "lookup_ms")
    total = max(_non_negative_int(total_ms, "total_ms"), lookup)
    return {
        "ledger": {
            "status": status,
            "reason": reason,
            "txn_id": None,
            "matched_on": [],
            "mismatched_fields": [],
            "candidates_count": 0,
            "detail": check_detail(detail),
        },
        "fields": _empty_fields(),
        "timings_ms": {"lookup": lookup, "match": 0, "total": total},
    }


def build_invalid_input_result(*, total_ms: int = 0) -> dict:
    """INVALID_INPUT (1.5, 1.6, 1.7): `not_found`, không gọi Ledger_Table nên lookup = 0."""
    return _fixed_result(
        "not_found", "INVALID_INPUT", DETAIL_INVALID_INPUT, lookup_ms=0, total_ms=total_ms
    )


def build_unavailable_result(*, lookup_ms: int = 0, total_ms: int = 0) -> dict:
    """LEDGER_ERROR (7.2, 7.3, thiếu biến môi trường). `lookup_ms` = 0 khi chưa gọi bảng."""
    return _fixed_result(
        "unavailable", "LEDGER_ERROR", DETAIL_UNAVAILABLE, lookup_ms=lookup_ms, total_ms=total_ms
    )


def build_internal_error_result(*, total_ms: int = 0) -> dict:
    """Lỗi bất ngờ trong handler (1.8): `unavailable` / LEDGER_ERROR, không lộ chi tiết lỗi."""
    return _fixed_result(
        "unavailable", "LEDGER_ERROR", DETAIL_INTERNAL_ERROR, lookup_ms=0, total_ms=total_ms
    )


def validate_reconcile_result(result: Any) -> dict:
    """Kiểm tra hình dạng theo yêu cầu 8; trả lại chính `result`, hoặc ValueError."""
    if not isinstance(result, dict) or tuple(result) != _TOP_KEYS:
        raise ValueError("ReconcileResult must have exactly the keys ledger, fields, timings_ms")

    ledger = result["ledger"]
    if not isinstance(ledger, dict) or tuple(ledger) != _LEDGER_KEYS:
        raise ValueError("ledger object has the wrong keys")
    if ledger["status"] not in LEDGER_STATUSES:
        raise ValueError("unknown ledger status")
    if ledger["reason"] not in RECONCILE_REASONS:
        raise ValueError("unknown ledger reason")
    if ledger["txn_id"] is not None and not isinstance(ledger["txn_id"], str):
        raise ValueError("ledger txn_id must be a string or null")
    for key in ("matched_on", "mismatched_fields"):
        names = ledger[key]
        if not isinstance(names, list) or any(n not in COMPARED_FIELDS for n in names):
            raise ValueError(f"{key} must be a list of compared field names")
    count = _non_negative_int(ledger["candidates_count"], "candidates_count")
    if count > MAX_CANDIDATES:
        raise ValueError("candidates_count must be at most 10")
    check_detail(ledger["detail"])

    fields = result["fields"]
    if not isinstance(fields, list) or len(fields) != len(COMPARED_FIELDS):
        raise ValueError("fields must hold exactly five entries")
    for name, item in zip(COMPARED_FIELDS, fields):
        if not isinstance(item, dict) or tuple(item) != _FIELD_KEYS or item["name"] != name:
            raise ValueError("field comparison has the wrong keys or order")
        if item["ledger_check"] not in LEDGER_CHECKS:
            raise ValueError("unknown ledger_check")

    timings = result["timings_ms"]
    if not isinstance(timings, dict) or tuple(timings) != _TIMING_KEYS:
        raise ValueError("timings_ms has the wrong keys")
    values = [_non_negative_int(timings[k], k) for k in _TIMING_KEYS]
    if values[2] < values[0] + values[1]:
        raise ValueError("total must not be less than lookup plus match")
    return result


def serialize_reconcile_result(result: dict) -> str:
    """Dict -> chuỗi JSON, giữ thứ tự khóa và thứ tự `fields`."""
    validate_reconcile_result(result)
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def deserialize_reconcile_result(text: str) -> dict:
    """Chuỗi JSON -> dict, kiểm tra hình dạng. `deserialize(serialize(r)) == r`."""
    return validate_reconcile_result(json.loads(text))
