"""Lambda: handler_fusion (Fusion_Handler, layer 5 of SoiBill), task 10.1.

Event::

    {"evidence_set": {"bill_reading", "ledger", "consistency", "forensics", "request_time",
                      "layer_status", "ledger_linked"},
     "check_id", "created_at", "expires_at", "forensics_state", "demo",
     "timings_ms": {...}, "txn_already_checked": false, "txn_first_checked_at": null}

Returns the CheckResult, or `{"error_code": "FUSION_ERROR", "message": ...}` when the event is
malformed or fusion fails; the Orchestrator then builds the safe default (requirement 2.9).
The Orchestrator calls `run` in-process (same container image, docs/DECISIONS.md); `handler` is
the Lambda entry point for a separate deployment. No Explainer, no Bedrock call. No risk model is
loaded yet (rules-only, task 4.1 deferred). Never raises.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

_T_IMPORT = time.perf_counter()
try:  # the container image sets PYTHONPATH; this fallback serves a source checkout
    import soibill  # noqa: F401
except ImportError:  # pragma: no cover
    _src = Path(__file__).resolve().parents[2] / "src"
    if _src.is_dir():
        sys.path.insert(0, str(_src))

from soibill.fusion.types import ALLOWED_LAYER_STATUS, FORENSICS_STATES, EvidenceSet, LayerStatus  # noqa: E402
from soibill.fusion.verdict import build_check_result  # noqa: E402
from soibill.utils.logger import get_logger  # noqa: E402

log = get_logger("soibill.handler_fusion")
_STARTUP_MS = int((time.perf_counter() - _T_IMPORT) * 1000)
_COLD = True
_EVIDENCE_KEYS = ("bill_reading", "ledger", "consistency", "forensics", "request_time", "layer_status")
FUSION_ERROR = {"error_code": "FUSION_ERROR", "message": "Fusion could not build a result."}


def _log(level: str, message: str, **extra: Any) -> None:
    """Only codes, statuses and timings; never names, accounts, OCR text or images."""
    try:
        getattr(log, level)(message, extra=extra)
    except Exception:  # noqa: BLE001
        pass


def _evidence(raw: Any) -> EvidenceSet | None:
    if not isinstance(raw, dict) or any(k not in raw for k in _EVIDENCE_KEYS):
        return None
    for key in ("bill_reading", "ledger", "consistency", "forensics"):
        if not isinstance(raw[key], dict):
            return None
    layers = raw["layer_status"]
    if not isinstance(layers, dict) or set(layers) != set(ALLOWED_LAYER_STATUS):
        return None
    try:
        status = LayerStatus(**layers)
    except (TypeError, ValueError):
        return None
    if not isinstance(raw["request_time"], str):
        return None
    linked = raw.get("ledger_linked", True)
    return EvidenceSet(
        bill_reading=raw["bill_reading"],
        ledger=raw["ledger"],
        consistency=raw["consistency"],
        forensics=raw["forensics"],
        request_time=raw["request_time"],
        layer_status=status,
        ledger_linked=bool(linked),
    )


def run(event: Any) -> tuple[dict, int]:
    """Build the CheckResult. Returns (result or FUSION_ERROR, fusion_ms). Never raises."""
    t0 = time.perf_counter()
    try:
        if not isinstance(event, dict):
            raise ValueError("event must be an object")
        evidence = _evidence(event.get("evidence_set"))
        state = event.get("forensics_state")
        if evidence is None or state not in FORENSICS_STATES:
            raise ValueError("invalid evidence set")
        for key in ("check_id", "created_at", "expires_at"):
            if not isinstance(event.get(key), str):
                raise ValueError("invalid identifiers")
        result = build_check_result(
            evidence,
            check_id=event["check_id"],
            created_at=event["created_at"],
            expires_at=event["expires_at"],
            forensics_state=state,
            demo=event.get("demo") is True,
            timings_ms=event["timings_ms"],
            txn_already_checked=event.get("txn_already_checked") is True,
            txn_first_checked_at=event.get("txn_first_checked_at")
            if isinstance(event.get("txn_first_checked_at"), str) else None,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        _log("info", "fusion_decided", verdict=result["verdict"], risk_level=result["risk_level"],
             flags=result["flags"], fusion_ms=ms)
        return result, ms
    except Exception as exc:  # noqa: BLE001 - the caller uses the safe default
        ms = int((time.perf_counter() - t0) * 1000)
        _log("error", "fusion_failure", error_type=type(exc).__name__, fusion_ms=ms)
        return dict(FUSION_ERROR), ms


def handler(event: Any, context: Any = None) -> dict:
    global _COLD
    cold, _COLD = _COLD, False
    _log("info", "invocation", cold_start=cold, startup_ms=_STARTUP_MS if cold else None)
    result, _ = run(event)
    return result
