"""ForensicsResult: build fixed-shape results and serialize them to JSON.

The result is a plain JSON dict (forensics-service requirement 12). No I/O, no logging.
The cause of MODEL_UNAVAILABLE is validated here but is not part of the result; the handler
writes it to the log (requirement 10.5). Python 3.11 compatible.
"""
from __future__ import annotations

import json
import unicodedata
from typing import Any

from soibill.forensics.types import (
    DOMAINS,
    FORENSICS_STATUSES,
    KEY_FIELD_GROUPS,
    SCORED_FIELDS,
    UNAVAILABLE_CAUSES,
)

_TOP_KEYS = (
    "fields",
    "forensics",
    "forensics_status",
    "missing_key_fields",
    "flags",
    "image_meta",
    "model_version",
    "domain",
    "timings_ms",
)
_FIELD_KEYS = ("name", "bbox", "forensic_score", "above_threshold")
_FORENSICS_KEYS = (
    "image_score",
    "heatmap_key",
    "image_key_field",
    "image_threshold",
    "image_above_threshold",
)
_IMAGE_META_KEYS = (
    "width",
    "height",
    "format",
    "matches_phone_screen",
    "jpeg_recompression_count",
    "exif_present",
    "exif_software",
)
TIMING_KEYS = ("load", "meta", "inference", "score", "store", "total")

# Words that must not appear in any string of a result (13.1, 13.3).
VERDICT_WORDS = ("RECEIVED", "NOT_FOUND", "TAMPERED_SUSPECTED")
# English and Vietnamese accusing phrases, compared case-insensitively after Unicode NFC. The bare
# word "giả" is not listed, because "Dữ liệu giả lập" (simulated data) is a valid label.
BANNED_PHRASES = ("fake bill", "scam", "fraud", "ảnh giả", "bill giả", "lừa đảo", "gian lận")
# Statuses computed without the model: no score of any kind may be present (review 29/11).
NO_SCORE_STATUSES = ("SKIPPED_NOT_DEPLOYED", "INVALID_INPUT", "MODEL_UNAVAILABLE")


def _non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def build_timings(
    *,
    load: int = 0,
    meta: int = 0,
    inference: int = 0,
    score: int = 0,
    store: int = 0,
    total: int = 0,
) -> dict:
    """Six non-negative integer timings; `total` is raised to the largest of the others."""
    parts = {
        "load": _non_negative_int(load, "load"),
        "meta": _non_negative_int(meta, "meta"),
        "inference": _non_negative_int(inference, "inference"),
        "score": _non_negative_int(score, "score"),
        "store": _non_negative_int(store, "store"),
    }
    total_ms = max(_non_negative_int(total, "total"), *parts.values())
    return {**parts, "total": total_ms}


def _null_fields() -> list[dict]:
    return [
        {"name": name, "bbox": None, "forensic_score": None, "above_threshold": None}
        for name in SCORED_FIELDS
    ]


def _null_forensics(image_threshold: float | None = None) -> dict:
    return {
        "image_score": None,
        "heatmap_key": None,
        "image_key_field": None,
        "image_threshold": image_threshold,
        "image_above_threshold": None,
    }


def _result(
    *,
    fields: list[dict],
    forensics: dict,
    status: str,
    missing_key_fields: list[str],
    flags: list[str],
    image_meta: dict | None,
    model_version: str | None,
    domain: str | None,
    timings_ms: dict,
) -> dict:
    return {
        "fields": fields,
        "forensics": forensics,
        "forensics_status": status,
        "missing_key_fields": missing_key_fields,
        "flags": flags,
        "image_meta": image_meta,
        "model_version": model_version,
        "domain": domain,
        "timings_ms": timings_ms,
    }


def build_result(
    *,
    status: str,
    fields: list[dict],
    forensics: dict,
    missing_key_fields: list[str],
    flags: list[str],
    image_meta: dict,
    model_version: str,
    domain: str,
    timings_ms: dict,
) -> dict:
    """Result computed by the model: status OK, PARTIAL or NO_KEY_FIELDS."""
    if status not in ("OK", "PARTIAL", "NO_KEY_FIELDS"):
        raise ValueError("build_result accepts only OK, PARTIAL or NO_KEY_FIELDS")
    return validate_forensics_result(
        _result(
            fields=fields,
            forensics=forensics,
            status=status,
            missing_key_fields=missing_key_fields,
            flags=flags,
            image_meta=image_meta,
            model_version=model_version,
            domain=domain,
            timings_ms=timings_ms,
        )
    )


def build_invalid_result(*, domain: str | None = None, timings_ms: dict | None = None) -> dict:
    """INVALID_INPUT: nine keys, every score null, no model loaded."""
    return validate_forensics_result(
        _result(
            fields=_null_fields(),
            forensics=_null_forensics(),
            status="INVALID_INPUT",
            missing_key_fields=list(KEY_FIELD_GROUPS),
            flags=[],
            image_meta=None,
            model_version=None,
            domain=domain if domain in DOMAINS else None,
            timings_ms=timings_ms if timings_ms is not None else build_timings(),
        )
    )


def build_unavailable_result(
    cause: str,
    *,
    domain: str | None = None,
    image_meta: dict | None = None,
    image_threshold: float | None = None,
    model_version: str | None = None,
    timings_ms: dict | None = None,
) -> dict:
    """MODEL_UNAVAILABLE: every score null. Keeps `image_meta` and `timings_ms` when the image
    was decoded. `image_threshold` stays null when the cause is THRESHOLDS_UNAVAILABLE."""
    if cause not in UNAVAILABLE_CAUSES:
        raise ValueError("unknown cause category")
    return validate_forensics_result(
        _result(
            fields=_null_fields(),
            forensics=_null_forensics(
                None if cause == "THRESHOLDS_UNAVAILABLE" else image_threshold
            ),
            status="MODEL_UNAVAILABLE",
            missing_key_fields=list(KEY_FIELD_GROUPS),
            flags=[],
            image_meta=image_meta,
            model_version=model_version,
            domain=domain if domain in DOMAINS else None,
            timings_ms=timings_ms if timings_ms is not None else build_timings(),
        )
    )


def build_skipped_result(*, domain: str | None = None) -> dict:
    """SKIPPED_NOT_DEPLOYED: the forensics Lambda is not deployed, so the image was not checked.
    Same nine-key shape with every score null. This is neutral and says nothing about the image."""
    return validate_forensics_result(
        _result(
            fields=_null_fields(),
            forensics=_null_forensics(),
            status="SKIPPED_NOT_DEPLOYED",
            missing_key_fields=list(KEY_FIELD_GROUPS),
            flags=[],
            image_meta=None,
            model_version=None,
            domain=domain if domain in DOMAINS else None,
            timings_ms=build_timings(),
        )
    )


def build_config_error() -> dict:
    """Missing environment variable: the single-key shape, not a ForensicsResult."""
    return {"error_code": "CONFIG_ERROR"}


def _walk_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _walk_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_strings(item)


def _check_score(value: Any, name: str) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number or null")
    if value != value or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be in 0.0 to 1.0")


def validate_image_meta(meta: Any) -> dict:
    """Seven fixed keys (requirement 11.1); returns `meta` or raises ValueError."""
    if not isinstance(meta, dict) or tuple(meta) != _IMAGE_META_KEYS:
        raise ValueError("image_meta must have exactly the seven fixed keys")
    if meta["format"] not in ("PNG", "JPG"):
        raise ValueError("image_meta format must be PNG or JPG")
    count = meta["jpeg_recompression_count"]
    if count is not None and (
        isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 5
    ):
        raise ValueError("jpeg_recompression_count must be 0 to 5 or null")
    software = meta["exif_software"]
    if software is not None and (not isinstance(software, str) or len(software) > 64):
        raise ValueError("exif_software must be at most 64 characters or null")
    return meta


def validate_forensics_result(result: Any) -> dict:
    """Check the nine-key shape (requirement 12); returns `result` or raises ValueError."""
    if not isinstance(result, dict) or tuple(result) != _TOP_KEYS:
        raise ValueError("ForensicsResult must have exactly the nine fixed keys")
    if result["forensics_status"] not in FORENSICS_STATUSES:
        raise ValueError("unknown forensics_status")
    fields = result["fields"]
    if not isinstance(fields, list) or len(fields) != len(SCORED_FIELDS):
        raise ValueError("fields must hold exactly five entries")
    for name, item in zip(SCORED_FIELDS, fields):
        if not isinstance(item, dict) or tuple(item) != _FIELD_KEYS or item["name"] != name:
            raise ValueError("field entry has the wrong keys or order")
        _check_score(item["forensic_score"], "forensic_score")
        if item["above_threshold"] is not None and not isinstance(item["above_threshold"], bool):
            raise ValueError("above_threshold must be a boolean or null")
    forensics = result["forensics"]
    if not isinstance(forensics, dict) or tuple(forensics) != _FORENSICS_KEYS:
        raise ValueError("forensics object has the wrong keys")
    _check_score(forensics["image_score"], "image_score")
    _check_score(forensics["image_threshold"], "image_threshold")
    key_field = forensics["image_key_field"]
    if key_field is not None and key_field not in KEY_FIELD_GROUPS:
        raise ValueError("image_key_field must be a key field group or null")
    if (key_field is None) != (forensics["image_score"] is None):
        raise ValueError("image_key_field is null exactly when image_score is null")
    if result["forensics_status"] in NO_SCORE_STATUSES:
        for item in fields:
            if item["forensic_score"] is not None or item["above_threshold"] is not None:
                raise ValueError("a result without model scores must have null field scores")
        for key in ("image_score", "image_key_field", "image_above_threshold", "heatmap_key"):
            if forensics[key] is not None:
                raise ValueError(f"forensics.{key} must be null for {result['forensics_status']}")
    for key in ("missing_key_fields", "flags"):
        if not isinstance(result[key], list) or any(not isinstance(v, str) for v in result[key]):
            raise ValueError(f"{key} must be a list of strings")
    if result["image_meta"] is not None:
        validate_image_meta(result["image_meta"])
    if result["domain"] is not None and result["domain"] not in DOMAINS:
        raise ValueError("domain must be one of the three domains or null")
    timings = result["timings_ms"]
    if not isinstance(timings, dict) or tuple(timings) != TIMING_KEYS:
        raise ValueError("timings_ms has the wrong keys")
    values = [_non_negative_int(timings[k], k) for k in TIMING_KEYS]
    if values[-1] < max(values[:-1]):
        raise ValueError("total must not be less than the other timings")
    for text in _walk_strings(
        [result["fields"], result["forensics"], result["flags"],
         result["missing_key_fields"], result["image_meta"]]
    ):
        if any(word in text for word in VERDICT_WORDS):
            raise ValueError("a result string contains a verdict word")
        lowered = unicodedata.normalize("NFC", text).lower()
        if any(unicodedata.normalize("NFC", phrase) in lowered for phrase in BANNED_PHRASES):
            raise ValueError("a result string contains a banned phrase")
    return result


def serialize_forensics_result(result: dict) -> str:
    """Dict -> JSON string; keeps key order and the order of `fields`."""
    validate_forensics_result(result)
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def deserialize_forensics_result(text: str) -> dict:
    """JSON string -> dict with shape check. `deserialize(serialize(r)) == r`."""
    return validate_forensics_result(json.loads(text))


def serialize_image_meta(meta: dict) -> str:
    validate_image_meta(meta)
    return json.dumps(meta, ensure_ascii=False, allow_nan=False)


def deserialize_image_meta(text: str) -> dict:
    return validate_image_meta(json.loads(text))
