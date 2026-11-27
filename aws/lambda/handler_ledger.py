"""Lambda: handler_ledger (Ledger_Handler, layer 2 of SoiBill).

Invoked directly by the Orchestrator Lambda with a dict event::

    {"bill_reading": <BillReading dict>, "seller_id": "<1..64 chars>", "request_time": "<ISO 8601 with offset>"}

``request_time`` is optional (default: now). Sequence: env check -> validate ->
Exact_Lookup (txn_id READ) -> one ``query_seller`` (only when no exact hit) ->
Matcher -> ReconcileResult.

No exception escapes ``handler``. The result never contains the Seller_Id.
The handler decides nothing about RECEIVED / NOT_FOUND / TAMPERED_SUSPECTED.
"""

from __future__ import annotations

import os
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

from soibill import config  # noqa: E402
from soibill.bill_reader.models import FIELD_KEYS, FIELD_STATUSES, READER_STATUS_OK, BillReading  # noqa: E402
from soibill.ledger import ledger_client, matcher, result as result_mod  # noqa: E402
from soibill.ledger.ledger_client import Budget, LedgerClientError  # noqa: E402
from soibill.utils.json_utils import reading_from_dict  # noqa: E402
from soibill.utils.logger import get_logger, mask_account_number, mask_person_name  # noqa: E402

log = get_logger("soibill.handler_ledger")

SELLER_ID_MAX_LEN = 64
MASK_PLACEHOLDER = "[masked]"

_NAME_KEYS = frozenset({"sender_name", "receiver_name", "ledger_name", "person_name"})
_ACCOUNT_KEYS = frozenset({"receiver_account_last4", "sender_account_last4", "account", "account_number"})

_COLD = True


# --- Logging (names and account numbers only through the masker) ----------------------------


def _mask_extra(extra: dict[str, Any]) -> dict[str, Any]:
    """Mask sensitive values; on any masker failure the value becomes a fixed placeholder (13.9)."""
    out: dict[str, Any] = {}
    for key, value in extra.items():
        try:
            if key in _NAME_KEYS:
                out[key] = mask_person_name(value if isinstance(value, str) else None)
            elif key in _ACCOUNT_KEYS:
                out[key] = mask_account_number(value if isinstance(value, str) else None)
            else:
                out[key] = value
        except Exception:  # noqa: BLE001
            out[key] = MASK_PLACEHOLDER
    return out


def _log(level: str, message: str, **extra: Any) -> None:
    """Never raises; the Seller_Id, OCR text and ledger content are never passed here."""
    try:
        getattr(log, level)(message, extra=_mask_extra(extra))
    except Exception:  # noqa: BLE001 - logging must not break the response
        pass


# --- Cold start -----------------------------------------------------------------------------


def _warm_client() -> None:
    """Create the DynamoDB client once during Lambda init (14.4). Never raises."""
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return
    try:
        if not _check_required_env():
            ledger_client._get_client()
    except Exception as exc:  # noqa: BLE001 - created lazily on first request instead
        _log("warning", "client_warmup_failed", error_type=type(exc).__name__)


# --- Helpers --------------------------------------------------------------------------------


def _check_required_env() -> list[str]:
    """Names of required variables that are missing or empty (never their values)."""
    return [name for name in config.REQUIRED_LEDGER_ENV if not os.environ.get(name, "").strip()]


@dataclass(frozen=True)
class ValidatedRequest:
    reading: BillReading
    seller_id: str
    request_time: datetime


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
    for key in FIELD_KEYS:
        item = fields[key]
        if not isinstance(item, dict) or item.get("status") not in FIELD_STATUSES:
            return None
    try:
        shaped = {
            "fields": {k: fields[k] for k in FIELD_KEYS},
            "ocr_lines": [],  # never needed by layer 2; the OCR text is not read here
            "image_size": {"width": 0, "height": 0},
            "reader_status": raw.get("reader_status", ""),
            "timings_ms": {},
        }
        reading = reading_from_dict(shaped)
    except (KeyError, TypeError, ValueError):
        return None
    if not isinstance(reading.reader_status, str):
        return None
    return reading


def _validate_request(body: Any) -> ValidatedRequest | None:
    """Return the validated request, or ``None`` for INVALID_INPUT (1.5, 1.6, 1.7)."""
    if not isinstance(body, dict):
        return None
    seller_id = body.get("seller_id")
    if not isinstance(seller_id, str) or not 1 <= len(seller_id) <= SELLER_ID_MAX_LEN:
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
    return ValidatedRequest(reading, seller_id, request_time)


def _ms(start: float, end: float) -> int:
    return max(0, int((end - start) * 1000))


def _assemble(decision: matcher.Decision, *, lookup_ms: int, match_ms: int, total_ms: int) -> dict[str, Any]:
    comps = decision.comparisons
    total = max(total_ms, lookup_ms + match_ms)
    return {
        "ledger": {
            "status": decision.status,
            "reason": decision.reason,
            "txn_id": decision.txn_id,
            "matched_on": matcher.matched_on(comps),
            "mismatched_fields": matcher.mismatched_fields(comps),
            "candidates_count": decision.candidates_count,
            "detail": decision.detail,
        },
        "fields": [c.to_dict() for c in comps],
        "timings_ms": {"lookup": lookup_ms, "match": match_ms, "total": total},
    }


def _unavailable(t0: float, lookup_ms: int = 0) -> dict[str, Any]:
    total = _ms(t0, time.perf_counter())
    return result_mod.build_unavailable_result(lookup_ms=min(lookup_ms, total), total_ms=total)


def _reconcile(req: ValidatedRequest, t0: float, budget: Budget) -> dict[str, Any]:
    reading = req.reading
    reader_ok = reading.reader_status == READER_STATUS_OK
    bill_fields = reading.fields if reader_ok else {}  # 1.9: every field UNREADABLE

    lookup_ms = 0
    exact_hit = None
    entries: list = []

    txn_vf = bill_fields.get("txn_id")
    txn_value = txn_vf.value if txn_vf is not None and txn_vf.status == "READ" else None
    normalized = matcher.normalize_txn_id(txn_value) if txn_value is not None else ""

    if normalized:  # 4.1
        t = time.perf_counter()
        found = ledger_client.exact_lookup(
            req.seller_id, normalized, req.request_time, budget_ms=budget
        )
        lookup_ms += _ms(t, time.perf_counter())
        if isinstance(found, LedgerClientError):  # DYNAMODB_UNAVAILABLE and ENTRY_INVALID alike
            _log("warning", "ledger_unavailable", stage="exact_lookup", error_code=found.value)
            return _unavailable(t0, lookup_ms)
        exact_hit = found

    if exact_hit is None:  # 5.1, 5.2, 6.2: one query serves Linked_Ledger and Fuzzy_Lookup
        t = time.perf_counter()
        queried = ledger_client.query_seller(req.seller_id, req.request_time, budget_ms=budget)
        lookup_ms += _ms(t, time.perf_counter())
        if isinstance(queried, LedgerClientError):
            _log("warning", "ledger_unavailable", stage="query_seller", error_code=queried.value)
            return _unavailable(t0, lookup_ms)
        entries = queried

    t = time.perf_counter()
    decision = matcher.decide_status(
        bill_fields,
        reader_status=reading.reader_status,
        exact_hit=exact_hit,
        entries=entries,
        tolerance_s=config.ledger_txn_time_tolerance_s(),
        window_s=config.ledger_fuzzy_window_s(),
    )
    match_ms = _ms(t, time.perf_counter())

    out = _assemble(
        decision, lookup_ms=lookup_ms, match_ms=match_ms, total_ms=_ms(t0, time.perf_counter())
    )
    result_mod.validate_reconcile_result(out)
    _log_decision(out, bill_fields)
    return out


def _log_decision(out: dict[str, Any], bill_fields: dict) -> None:
    ledger = out["ledger"]
    sender = bill_fields.get("sender_name")
    last4 = bill_fields.get("receiver_account_last4")
    txn_hash = ledger_client._hash_txn_id(ledger["txn_id"]) if ledger["txn_id"] else None
    _log(
        "info",
        "ledger_decided",
        status=ledger["status"],
        reason=ledger["reason"],
        candidates_count=ledger["candidates_count"],
        txn_id_hash=txn_hash,
        sender_name=sender.value if sender is not None else None,
        receiver_account_last4=last4.value if last4 is not None else None,
        timings_ms=out["timings_ms"],
    )


# --- Entry point ----------------------------------------------------------------------------

_warm_client()
_STARTUP_MS = int((time.perf_counter() - _T_IMPORT) * 1000)


def handler(event: Any, context: Any = None) -> dict[str, Any]:
    global _COLD
    cold, _COLD = _COLD, False
    t0 = time.perf_counter()
    budget = Budget()  # 500 ms window runs from the start of the handler (7.2)
    try:
        if cold:
            _log("info", "invocation", cold_start=True, startup_ms=_STARTUP_MS)
        else:
            _log("info", "invocation", cold_start=False)

        missing = _check_required_env()
        if missing:  # 2.4: names only, never values; DynamoDB is not called
            _log("error", "config_error", missing_env=missing)
            return _unavailable(t0)

        req = _validate_request(event)
        if req is None:
            _log("info", "invalid_input")
            return result_mod.build_invalid_input_result(total_ms=_ms(t0, time.perf_counter()))

        return _reconcile(req, t0, budget)
    except Exception as exc:  # noqa: BLE001 - safety net (1.8): type only, never the message
        _log("error", "handler_failure", error_type=type(exc).__name__)
        try:
            return result_mod.build_internal_error_result(total_ms=_ms(t0, time.perf_counter()))
        except Exception:  # noqa: BLE001
            return {
                "ledger": {
                    "status": "unavailable",
                    "reason": "LEDGER_ERROR",
                    "txn_id": None,
                    "matched_on": [],
                    "mismatched_fields": [],
                    "candidates_count": 0,
                    "detail": result_mod.DETAIL_INTERNAL_ERROR,
                },
                "fields": result_mod._empty_fields(),
                "timings_ms": {"lookup": 0, "match": 0, "total": 0},
            }
