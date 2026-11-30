"""CheckResult: assemble the fixed 24-key result, the safe default, and JSON round-trip.

Pure functions, no I/O and no logging. The result is a plain JSON dict (requirement 11). It holds
no full account number, OCR line text, raw model response or `seller_id`. Python 3.11 compatible.
"""
from __future__ import annotations

import json
import unicodedata
from typing import Any

from soibill.consistency.rules import RULE_IDS
from soibill.fusion.types import (
    FLAG_FORENSICS_UNAVAILABLE,
    FLAG_FUSION_ERROR,
    FORENSICS_STATES,
    VERDICT_VI,
    VERDICTS,
    ForensicsState,
    LayerStatus,
    verdict_label,
)

TOP_KEYS = (
    "check_id",
    "created_at",
    "expires_at",
    "verdict",
    "verdict_vi",
    "risk",
    "risk_raw",
    "risk_level",
    "risk_source",
    "risk_calibrated",
    "reduced_confidence",
    "flags",
    "ledger",
    "fields",
    "consistency",
    "forensics",
    "pipeline",
    "explanation_vi",
    "explanation_source",
    "stop_point",
    "model_version",
    "demo",
    "forensics_state",
    "timings_ms",
    # Added 28/11 (docs/DECISIONS.md): true only when a demo bill result is served from the cache.
    "cached",
)
FIELD_NAMES = (
    "txn_id",
    "amount_vnd",
    "datetime",
    "sender_name",
    "receiver_name",
    "receiver_account_last4",
)
READER_FIELD_COUNT = 9
RISK_LEVELS = ("low", "medium", "high")
RISK_SOURCES = ("model", "rules_only")
EXPLANATION_SOURCES = ("template", "nova")

_LEDGER_KEYS = (
    "status", "reason", "txn_id", "matched_on", "mismatched_fields", "matched_count",
    "compared_count",
)
_FIELD_KEYS = ("name", "value", "line_id", "bbox", "ledger_value", "ledger_check", "forensic_score")
_CONSISTENCY_KEYS = ("rule", "passed", "applicable", "detail")
_FORENSICS_KEYS = (
    "image_score", "image_key_field", "image_above_threshold", "heatmap_key", "heatmap_url",
    "image_url", "highlight", "status",
)
_PIPELINE_KEYS = ("reader", "ledger", "consistency", "forensics", "fusion")
# `ledger` and `consistency` (each layer inside `parallel`) are added to requirement 2.11 so
# every layer has its own time (docs/DECISIONS.md).
_TIMING_KEYS = (
    "reader", "parallel", "ledger", "consistency", "fusion", "explain", "store", "total",
)

# Verdict words must not appear in generated strings except as the `verdict` value (11.9).
VERDICT_WORDS = ("RECEIVED", "NOT_FOUND", "TAMPERED_SUSPECTED")
# Accusing terms must not appear in any text shown to the user (requirement 9.2, 9.8).
FORBIDDEN_TERMS = (
    "fake", "scam", "fraud", "forged", "counterfeit",
    "bill giả", "hóa đơn giả", "lừa đảo", "gian lận", "giả mạo", "lừa",
)

# Fixed templates for the safe default (requirement 2.9). English meaning: "No matching payment
# was seen in the ledger, so the money is not confirmed." / "Not in the ledger yet means do not
# deliver yet."
SAFE_DEFAULT_EXPLANATION_VI = (
    "Chưa thấy khoản thanh toán khớp trong sổ nên chưa xác nhận được tiền."
)
SAFE_DEFAULT_STOP_POINT_VI = "Chưa thấy trong sổ nghĩa là chưa nên giao hàng."


def contains_forbidden_term(text: str) -> bool:
    lowered = unicodedata.normalize("NFC", text).lower()
    return any(unicodedata.normalize("NFC", term).lower() in lowered for term in FORBIDDEN_TERMS)


def _non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def build_timings(
    *, reader: int = 0, parallel: int = 0, ledger: int = 0, consistency: int = 0,
    fusion: int = 0, explain: int = 0, store: int = 0, total: int = 0,
) -> dict:
    """Non-negative integer timings in ms; `total` is raised to the largest of the others."""
    parts = {
        "reader": _non_negative_int(reader, "reader"),
        "parallel": _non_negative_int(parallel, "parallel"),
        "ledger": _non_negative_int(ledger, "ledger"),
        "consistency": _non_negative_int(consistency, "consistency"),
        "fusion": _non_negative_int(fusion, "fusion"),
        "explain": _non_negative_int(explain, "explain"),
        "store": _non_negative_int(store, "store"),
    }
    return {**parts, "total": max(_non_negative_int(total, "total"), *parts.values())}


def _by_name(items: Any) -> dict:
    if not isinstance(items, list):
        return {}
    return {i["name"]: i for i in items if isinstance(i, dict) and "name" in i}


def _build_fields(bill_reading: dict, ledger_result: dict, forensics: dict) -> list[dict]:
    reading = bill_reading.get("fields") or {}
    compared = _by_name(ledger_result.get("fields"))
    scored = _by_name(forensics.get("fields"))
    fields = []
    for name in FIELD_NAMES:
        read = reading.get(name) or {}
        comp = compared.get(name) or {}
        if name == "receiver_name":
            ledger_value, ledger_check = None, "not_compared"
        else:
            ledger_value = comp.get("ledger_value")
            ledger_check = comp.get("ledger_check", "not_compared")
        score = None if name == "sender_name" else (scored.get(name) or {}).get("forensic_score")
        fields.append(
            {
                "name": name,
                "value": read.get("value"),
                "line_id": read.get("line_id"),
                "bbox": read.get("bbox"),
                "ledger_value": ledger_value,
                "ledger_check": ledger_check,
                "forensic_score": score,
            }
        )
    return fields


def _highlight(fields: list[dict]) -> dict | None:
    best = None
    for item in fields:
        score = item["forensic_score"]
        if score is not None and (best is None or score > best["forensic_score"]):
            best = item
    if best is None:
        return None
    return {"field": best["name"], "bbox": best["bbox"], "score": best["forensic_score"]}


def assemble_check_result(
    *,
    check_id: str,
    created_at: str,
    expires_at: str,
    verdict: str,
    risk: float | None,
    risk_raw: float | None,
    risk_level: str | None,
    risk_source: str,
    risk_calibrated: bool,
    reduced_confidence: bool,
    flags: list[str] | tuple[str, ...] | set[str] | frozenset[str],
    bill_reading: dict,
    ledger_result: dict,
    consistency_result: dict,
    forensics_result: dict,
    layer_status: LayerStatus,
    hard_rules_applied: list[str],
    explanation_vi: str,
    explanation_source: str,
    stop_point: str,
    model_version: str | None,
    demo: bool,
    forensics_state: str,
    timings_ms: dict,
    heatmap_url: str | None = None,
    image_url: str | None = None,
) -> dict:
    """Build a CheckResult with exactly the 24 keys of requirement 11.1 and validate it."""
    ledger = ledger_result["ledger"]
    matched_on = list(ledger["matched_on"])
    compared_count = sum(
        1 for f in ledger_result.get("fields", []) if f.get("ledger_check") != "not_compared"
    )
    fields = _build_fields(bill_reading, ledger_result, forensics_result)
    rules = [
        {k: r[k] for k in _CONSISTENCY_KEYS} for r in consistency_result["rules"]
    ]
    pending = forensics_state == ForensicsState.PENDING.value
    summary = forensics_result["forensics"]
    reading_fields = bill_reading.get("fields") or {}
    read_count = sum(
        1 for f in reading_fields.values() if isinstance(f, dict) and f.get("status") == "READ"
    )
    result = {
        "check_id": check_id,
        "created_at": created_at,
        "expires_at": expires_at,
        "verdict": verdict,
        "verdict_vi": verdict_label(verdict, ledger["status"], ledger["reason"]) if verdict in VERDICTS else "",
        "risk": risk,
        "risk_raw": risk_raw,
        "risk_level": risk_level,
        "risk_source": risk_source,
        "risk_calibrated": risk_calibrated,
        "reduced_confidence": reduced_confidence,
        "flags": sorted(set(flags)),
        "ledger": {
            "status": ledger["status"],
            "reason": ledger["reason"],
            "txn_id": ledger["txn_id"],
            "matched_on": matched_on,
            "mismatched_fields": list(ledger["mismatched_fields"]),
            "matched_count": len(matched_on),
            "compared_count": compared_count,
        },
        "fields": fields,
        "consistency": rules,
        "forensics": {
            "image_score": None if pending else summary["image_score"],
            "image_key_field": summary["image_key_field"],
            "image_above_threshold": summary["image_above_threshold"],
            "heatmap_key": None if pending else summary["heatmap_key"],
            "heatmap_url": None if pending else heatmap_url,
            "image_url": image_url,
            "highlight": None if pending else _highlight(fields),
            "status": forensics_result["forensics_status"],
        },
        "pipeline": {
            "reader": {
                "reader_status": bill_reading["reader_status"],
                "read_fields": read_count,
                "total_fields": READER_FIELD_COUNT,
            },
            "ledger": {"status": ledger["status"]},
            "consistency": {
                "passed_count": sum(1 for r in rules if r["applicable"] and r["passed"] is True),
                "applicable_count": sum(1 for r in rules if r["applicable"]),
                "brand": consistency_result["brand"],
            },
            "forensics": {
                "forensics_status": forensics_result["forensics_status"],
                "missing_key_fields": list(forensics_result["missing_key_fields"]),
            },
            "fusion": {
                "hard_rules_applied": list(hard_rules_applied),
                "risk_source": risk_source,
                "layer_status": layer_status.to_dict(),
            },
        },
        "explanation_vi": explanation_vi,
        "explanation_source": explanation_source,
        "stop_point": stop_point,
        "model_version": model_version,
        "demo": demo,
        "forensics_state": forensics_state,
        "timings_ms": timings_ms,
        "cached": False,
    }
    return validate_check_result(result)


def build_safe_default_check_result(
    *,
    check_id: str,
    created_at: str,
    expires_at: str,
    demo: bool,
    forensics_state: str = ForensicsState.FAILED.value,
    timings_ms: dict | None = None,
) -> dict:
    """Safe default of requirement 2.9: NOT_FOUND, flag FUSION_ERROR, null risk, never RECEIVED."""
    flags = [FLAG_FUSION_ERROR]
    if forensics_state == ForensicsState.FAILED.value:
        flags.append(FLAG_FORENSICS_UNAVAILABLE)
    rules = [
        {
            "rule": rule_id,
            "passed": None,
            "applicable": False,
            "detail": "INTERNAL_ERROR: no rule result is available.",
        }
        for rule_id in RULE_IDS
    ]
    result = {
        "check_id": check_id,
        "created_at": created_at,
        "expires_at": expires_at,
        "verdict": "NOT_FOUND",
        "verdict_vi": verdict_label("NOT_FOUND", "unavailable", "LEDGER_ERROR"),
        "risk": None,
        "risk_raw": None,
        "risk_level": None,
        "risk_source": "rules_only",
        "risk_calibrated": False,
        "reduced_confidence": True,
        "flags": sorted(flags),
        "ledger": {
            "status": "unavailable",
            "reason": "LEDGER_ERROR",
            "txn_id": None,
            "matched_on": [],
            "mismatched_fields": [],
            "matched_count": 0,
            "compared_count": 0,
        },
        "fields": [
            {
                "name": name, "value": None, "line_id": None, "bbox": None,
                "ledger_value": None, "ledger_check": "not_compared", "forensic_score": None,
            }
            for name in FIELD_NAMES
        ],
        "consistency": rules,
        "forensics": {
            "image_score": None, "image_key_field": None, "image_above_threshold": None,
            "heatmap_key": None, "heatmap_url": None, "image_url": None, "highlight": None,
            "status": "MODEL_UNAVAILABLE",
        },
        "pipeline": {
            "reader": {
                "reader_status": "EXTRACTOR_UNAVAILABLE", "read_fields": 0,
                "total_fields": READER_FIELD_COUNT,
            },
            "ledger": {"status": "unavailable"},
            "consistency": {"passed_count": 0, "applicable_count": 0, "brand": "UNKNOWN"},
            "forensics": {
                "forensics_status": "MODEL_UNAVAILABLE",
                "missing_key_fields": ["amount_vnd", "datetime", "txn_id", "receiver"],
            },
            "fusion": {
                "hard_rules_applied": [],
                "risk_source": "rules_only",
                "layer_status": LayerStatus(
                    reader="ERROR", ledger="ERROR", consistency="ERROR", forensics="ERROR"
                ).to_dict(),
            },
        },
        "explanation_vi": SAFE_DEFAULT_EXPLANATION_VI,
        "explanation_source": "template",
        "stop_point": SAFE_DEFAULT_STOP_POINT_VI,
        "model_version": None,
        "demo": demo,
        "forensics_state": forensics_state,
        "timings_ms": timings_ms if timings_ms is not None else build_timings(),
        "cached": False,
    }
    return validate_check_result(result)


def _walk_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _walk_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_strings(item)


def _check_keys(obj: Any, keys: tuple[str, ...], name: str) -> None:
    if not isinstance(obj, dict) or tuple(obj) != keys:
        raise ValueError(f"{name} must have exactly the keys {', '.join(keys)}")


def validate_check_result(result: Any) -> dict:
    """Check the shape of requirement 11; return `result` or raise ValueError."""
    _check_keys(result, TOP_KEYS, "CheckResult")
    ledger = result["ledger"] if isinstance(result["ledger"], dict) else {}
    if result["verdict"] not in VERDICTS or result["verdict_vi"] != verdict_label(
        result["verdict"], ledger.get("status"), ledger.get("reason")
    ):
        raise ValueError("verdict and verdict_vi must be a fixed matching pair")
    risk, level = result["risk"], result["risk_level"]
    if (risk is None) != (level is None):
        raise ValueError("risk and risk_level are both null or both set")
    if risk is not None:
        if isinstance(risk, bool) or not isinstance(risk, (int, float)) or not 0.0 <= risk <= 1.0:
            raise ValueError("risk must be in 0.0 to 1.0")
        if round(risk, 4) != risk:
            raise ValueError("risk must have at most 4 decimal places")
        if level not in RISK_LEVELS:
            raise ValueError("unknown risk_level")
    if result["risk_source"] not in RISK_SOURCES:
        raise ValueError("unknown risk_source")
    if result["explanation_source"] not in EXPLANATION_SOURCES:
        raise ValueError("unknown explanation_source")
    for key in ("risk_calibrated", "reduced_confidence", "demo", "cached"):
        if not isinstance(result[key], bool):
            raise ValueError(f"{key} must be a boolean")
    flags = result["flags"]
    if (
        not isinstance(flags, list)
        or flags != sorted(set(flags))
        or any(not isinstance(f, str) or not f or f != f.upper() for f in flags)
    ):
        raise ValueError("flags must be unique upper-case codes in lexicographic order")
    ledger = result["ledger"]
    _check_keys(ledger, _LEDGER_KEYS, "ledger")
    if ledger["matched_count"] != len(ledger["matched_on"]):
        raise ValueError("matched_count must equal the length of matched_on")
    _non_negative_int(ledger["compared_count"], "compared_count")
    fields = result["fields"]
    if not isinstance(fields, list) or len(fields) != len(FIELD_NAMES):
        raise ValueError("fields must hold exactly six entries")
    for name, item in zip(FIELD_NAMES, fields):
        _check_keys(item, _FIELD_KEYS, "field entry")
        if item["name"] != name:
            raise ValueError("fields are out of order")
    if fields[4]["ledger_value"] is not None or fields[4]["ledger_check"] != "not_compared":
        raise ValueError("receiver_name has no ledger comparison")
    if fields[3]["forensic_score"] is not None:
        raise ValueError("sender_name has no forensic score")
    consistency = result["consistency"]
    if not isinstance(consistency, list) or len(consistency) != len(RULE_IDS):
        raise ValueError("consistency must hold exactly 11 entries")
    for rule_id, item in zip(RULE_IDS, consistency):
        _check_keys(item, _CONSISTENCY_KEYS, "consistency entry")
        if item["rule"] != rule_id:
            raise ValueError("consistency entries are out of order")
    forensics = result["forensics"]
    _check_keys(forensics, _FORENSICS_KEYS, "forensics")
    if result["forensics_state"] not in FORENSICS_STATES:
        raise ValueError("unknown forensics_state")
    if result["forensics_state"] == ForensicsState.PENDING.value:
        for key in ("image_score", "heatmap_key", "heatmap_url", "highlight"):
            if forensics[key] is not None:
                raise ValueError(f"forensics.{key} must be null while forensics_state is PENDING")
    highlight = forensics["highlight"]
    if highlight is not None:
        _check_keys(highlight, ("field", "bbox", "score"), "highlight")
    pipeline = result["pipeline"]
    _check_keys(pipeline, _PIPELINE_KEYS, "pipeline")
    _check_keys(pipeline["reader"], ("reader_status", "read_fields", "total_fields"), "pipeline.reader")
    if pipeline["reader"]["total_fields"] != READER_FIELD_COUNT:
        raise ValueError("total_fields must be 9")
    _check_keys(pipeline["ledger"], ("status",), "pipeline.ledger")
    _check_keys(
        pipeline["consistency"], ("passed_count", "applicable_count", "brand"),
        "pipeline.consistency",
    )
    _check_keys(
        pipeline["forensics"], ("forensics_status", "missing_key_fields"), "pipeline.forensics"
    )
    _check_keys(
        pipeline["fusion"], ("hard_rules_applied", "risk_source", "layer_status"),
        "pipeline.fusion",
    )
    timings = result["timings_ms"]
    _check_keys(timings, _TIMING_KEYS, "timings_ms")
    values = [_non_negative_int(timings[k], k) for k in _TIMING_KEYS]
    if values[-1] < max(values[:-1]):
        raise ValueError("total must not be less than the other timings")
    if "seller_id" in set(_walk_strings(result)):
        raise ValueError("seller_id must not appear in a CheckResult")
    for text in _walk_strings({k: v for k, v in result.items() if k != "verdict"}):
        if any(word in text for word in VERDICT_WORDS):
            raise ValueError("a generated string contains a verdict word")
    for key in ("explanation_vi", "stop_point"):
        if not isinstance(result[key], str) or not result[key]:
            raise ValueError(f"{key} must be a non-empty string")
        if contains_forbidden_term(result[key]):
            raise ValueError(f"{key} contains a forbidden term")
    return result


def serialize_check_result(result: dict) -> str:
    """Dict -> JSON string; keeps key order and the order of `fields` and `consistency`."""
    validate_check_result(result)
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def deserialize_check_result(text: str) -> dict:
    """JSON string -> dict with shape check. `deserialize(serialize(r)) == r`."""
    return validate_check_result(json.loads(text))
