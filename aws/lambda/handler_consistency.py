"""Lambda: handler_consistency (Consistency_Handler, layer 3 of SoiBill).

Invoked directly by the Orchestrator Lambda with a dict event::

    {"bill_reading": <BillReading dict>, "request_time": "<ISO 8601 with offset>",
     "expected_receiver": {...}, "font_features": {...}}

``request_time``, ``expected_receiver`` and ``font_features`` are optional; the last two
are ignored when they are not JSON objects. When ``reader_status`` is not ``OK`` every
field is treated as UNREADABLE (done inside ``evaluate``).

No network, DynamoDB, S3 or Bedrock call. No exception escapes ``handler``.
The handler decides nothing about RECEIVED / NOT_FOUND / TAMPERED_SUSPECTED.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_T_IMPORT = time.perf_counter()

try:  # the container image sets PYTHONPATH; this fallback serves a source checkout
    import soibill  # noqa: F401
except ImportError:  # pragma: no cover
    _src = Path(__file__).resolve().parents[2] / "src"
    if _src.is_dir():
        sys.path.insert(0, str(_src))

from soibill.bill_reader.models import FIELD_KEYS, FIELD_STATUSES, BillReading  # noqa: E402
from soibill.consistency import result as result_mod  # noqa: E402
from soibill.consistency import rules  # noqa: E402
from soibill.utils.json_utils import reading_from_dict  # noqa: E402
from soibill.utils.logger import get_logger  # noqa: E402

log = get_logger("soibill.handler_consistency")

_COLD = True


def _log(level: str, message: str, **extra: Any) -> None:
    """Never raises. Only codes, counts and timings are logged; no names or account numbers."""
    try:
        getattr(log, level)(message, extra=extra)
    except Exception:  # noqa: BLE001 - logging must not break the response
        pass


@dataclass(frozen=True)
class ValidatedRequest:
    reading: BillReading
    request_time: datetime
    expected_receiver: dict | None
    font_features: dict | None


def _parse_request_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def _parse_reading(raw: Any) -> BillReading | None:
    """BillReading shape check (1.6): object, nine Field_Keys, status in {READ, UNREADABLE}."""
    if not isinstance(raw, dict):
        return None
    fields = raw.get("fields")
    if not isinstance(fields, dict) or any(k not in fields for k in FIELD_KEYS):
        return None
    shaped_fields: dict[str, dict] = {}
    for key in FIELD_KEYS:
        item = fields[key]
        if not isinstance(item, dict) or item.get("status") not in FIELD_STATUSES:
            return None
        shaped_fields[key] = {
            "value": item.get("value"),
            "line_id": item.get("line_id"),
            "bbox": item.get("bbox"),
            "status": item["status"],
        }
    reader_status = raw.get("reader_status")
    if not isinstance(reader_status, str):
        return None
    lines = raw.get("ocr_lines", [])
    size = raw.get("image_size", {"width": 0, "height": 0})
    if not isinstance(lines, list) or not isinstance(size, dict):
        return None
    try:
        return reading_from_dict(
            {
                "fields": shaped_fields,
                "ocr_lines": lines,
                "image_size": size,
                "reader_status": reader_status,
                "timings_ms": {},
            }
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _validate_request(body: Any) -> ValidatedRequest | None:
    """Return the validated request, or ``None`` for INVALID_INPUT (1.5, 1.6)."""
    if not isinstance(body, dict):
        return None
    if "request_time" in body and body["request_time"] is not None:
        request_time = _parse_request_time(body["request_time"])
        if request_time is None:
            return None
    else:
        request_time = datetime.now(timezone.utc)
    reading = _parse_reading(body.get("bill_reading"))
    if reading is None:
        return None
    expected = body.get("expected_receiver")
    features = body.get("font_features")
    return ValidatedRequest(
        reading,
        request_time,
        expected if isinstance(expected, dict) else None,
        features if isinstance(features, dict) else None,
    )


def _ms(start: float, end: float) -> int:
    return max(0, int((end - start) * 1000))


_STARTUP_MS = int((time.perf_counter() - _T_IMPORT) * 1000)


def handler(event: Any, context: Any = None) -> dict[str, Any]:
    global _COLD
    cold, _COLD = _COLD, False
    t0 = time.perf_counter()
    try:
        if cold:
            _log("info", "invocation", cold_start=True, startup_ms=_STARTUP_MS)
        else:
            _log("info", "invocation", cold_start=False)

        req = _validate_request(event)
        if req is None:
            _log("info", "invalid_input")
            return result_mod.build_invalid_input_result(total_ms=_ms(t0, time.perf_counter()))

        t_rules = time.perf_counter()
        out = rules.evaluate(
            req.reading,
            request_time=req.request_time,
            expected_receiver=req.expected_receiver,
            font_features=req.font_features,
        )
        rules_ms = _ms(t_rules, time.perf_counter())
        out["timings_ms"] = {
            "rules": rules_ms,
            "total": max(rules_ms, _ms(t0, time.perf_counter())),
        }
        result_mod.validate_consistency_result(out)
        _log(
            "info",
            "consistency_decided",
            brand=out["brand"],
            violation_count=out["violation_count"],
            violations=out["violations"],
            timings_ms=out["timings_ms"],
        )
        return out
    except Exception as exc:  # noqa: BLE001 - safety net (1.8): type only, never the message
        _log("error", "handler_failure", error_type=type(exc).__name__)
        try:
            return result_mod.build_internal_error_result(total_ms=_ms(t0, time.perf_counter()))
        except Exception:  # noqa: BLE001
            return {
                "brand": "UNKNOWN",
                "rules": [
                    {
                        "rule": rule,
                        "passed": None,
                        "applicable": False,
                        "detail": "INTERNAL_ERROR: an internal error stopped the rule checks.",
                    }
                    for rule in rules.RULE_IDS
                ],
                "violations": [],
                "violation_count": 0,
                "layout_distance": None,
                "timings_ms": {"rules": 0, "total": 0},
            }
