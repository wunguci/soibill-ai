"""ConsistencyResult: dựng kết quả hình dạng cố định và tuần tự hóa JSON.

Kết quả là dict thuần JSON (yêu cầu 12). Module này không I/O và không ghi nhật ký.
"""

from __future__ import annotations

import json
import re
from typing import Any

from soibill.consistency.rules import BRAND_NAMES, RULE_IDS, RuleResult

DETAIL_MAX_LEN = 160
BRAND_UNKNOWN = "UNKNOWN"
BRANDS = (*BRAND_NAMES, BRAND_UNKNOWN)

PREFIX_INVALID_INPUT = "INVALID_INPUT"
PREFIX_INTERNAL_ERROR = "INTERNAL_ERROR"

BANNED_WORDS = ("fake", "scam", "fraud", "forged", "counterfeit")
VERDICT_STRINGS = ("received", "not_found", "tampered_suspected")

_TOP_KEYS = (
    "brand",
    "rules",
    "violations",
    "violation_count",
    "layout_distance",
    "timings_ms",
)
_RULE_KEYS = ("rule", "passed", "applicable", "detail")
_TIMING_KEYS = ("rules", "total")
_DIGIT_RUN = re.compile(r"[0-9]{5,}")


def check_detail(detail: str) -> str:
    """Trả lại `detail` nếu hợp lệ (1 đến 160 ký tự, không từ cấm, không chuỗi 5+ chữ số)."""
    if not isinstance(detail, str) or not 1 <= len(detail) <= DETAIL_MAX_LEN:
        raise ValueError("detail must be a string of 1 to 160 characters")
    lowered = detail.lower()
    for word in BANNED_WORDS + VERDICT_STRINGS:
        if word in lowered:
            raise ValueError("detail contains a banned word")
    if _DIGIT_RUN.search(detail):
        raise ValueError("detail contains a run of 5 or more digits")
    return detail


def _non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _fixed_result(prefix: str, message: str, *, total_ms: int) -> dict:
    total = _non_negative_int(total_ms, "total_ms")
    detail = check_detail(f"{prefix}: {message}")
    rules = [
        RuleResult(rule=rule, passed=None, applicable=False, detail=detail).to_dict()
        for rule in RULE_IDS
    ]
    return {
        "brand": BRAND_UNKNOWN,
        "rules": rules,
        "violations": [],
        "violation_count": 0,
        "layout_distance": None,
        "timings_ms": {"rules": 0, "total": total},
    }


def build_invalid_input_result(*, total_ms: int = 0) -> dict:
    """INVALID_INPUT (1.5, 1.6, 12.11): 11 luật `applicable` = false, không vi phạm."""
    return _fixed_result(
        PREFIX_INVALID_INPUT, "the bill reading or the request is invalid.", total_ms=total_ms
    )


def build_internal_error_result(*, total_ms: int = 0) -> dict:
    """INTERNAL_ERROR (1.8, 12.11): 11 luật `applicable` = false, không lộ chi tiết lỗi."""
    return _fixed_result(
        PREFIX_INTERNAL_ERROR, "an internal error stopped the rule checks.", total_ms=total_ms
    )


def validate_consistency_result(result: Any) -> dict:
    """Kiểm tra hình dạng theo yêu cầu 12; trả lại chính `result`, hoặc ValueError."""
    if not isinstance(result, dict) or tuple(result) != _TOP_KEYS:
        raise ValueError("ConsistencyResult has the wrong top-level keys")
    if result["brand"] not in BRANDS:
        raise ValueError("unknown brand")

    rules = result["rules"]
    if not isinstance(rules, list) or len(rules) != len(RULE_IDS):
        raise ValueError("rules must hold exactly 11 entries")
    violated: list[str] = []
    for rule_id, item in zip(RULE_IDS, rules):
        if not isinstance(item, dict) or tuple(item) != _RULE_KEYS or item["rule"] != rule_id:
            raise ValueError("rule entry has the wrong keys or order")
        passed, applicable = item["passed"], item["applicable"]
        if not isinstance(applicable, bool):
            raise ValueError("applicable must be a boolean")
        if applicable and not isinstance(passed, bool):
            raise ValueError("an applicable rule needs a boolean passed")
        if not applicable and passed is not None:
            raise ValueError("an inapplicable rule needs passed = null")
        check_detail(item["detail"])
        if applicable and passed is False:
            violated.append(rule_id)

    if result["violations"] != violated:
        raise ValueError("violations must list the failed applicable rules in order")
    if result["violation_count"] != len(violated) or isinstance(result["violation_count"], bool):
        raise ValueError("violation_count must equal the number of violations")

    distance = result["layout_distance"]
    if distance is not None and (
        isinstance(distance, bool)
        or not isinstance(distance, (int, float))
        or not 0.0 <= distance <= 1.0
    ):
        raise ValueError("layout_distance must be null or a number from 0.0 to 1.0")

    timings = result["timings_ms"]
    if not isinstance(timings, dict) or tuple(timings) != _TIMING_KEYS:
        raise ValueError("timings_ms has the wrong keys")
    rules_ms = _non_negative_int(timings["rules"], "rules")
    total_ms = _non_negative_int(timings["total"], "total")
    if total_ms < rules_ms:
        raise ValueError("total must not be less than rules")
    return result


def serialize_consistency_result(result: dict) -> str:
    """Dict -> chuỗi JSON, giữ thứ tự khóa và thứ tự `rules`."""
    validate_consistency_result(result)
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def deserialize_consistency_result(text: str) -> dict:
    """Chuỗi JSON -> dict, kiểm tra hình dạng. `deserialize(serialize(r)) == r`."""
    return validate_consistency_result(json.loads(text))
