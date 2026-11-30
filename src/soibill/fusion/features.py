"""Feature_Builder: the fixed 21-feature vector built from the Evidence_Set (requirement 3).

Pure and total: it never raises, reads no free text of the bill, and returns values that are
finite or NaN, never infinite. Python 3.11 compatible.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from soibill.fusion.types import FLAG_EVIDENCE_OUT_OF_RANGE, EvidenceSet

FEATURE_NAMES = (
    "ledger_is_match", "ledger_is_not_found", "ledger_is_mismatch",
    "ledger_is_no_ledger", "ledger_is_ambiguous", "ledger_is_unavailable",
    "ledger_matched_count", "ledger_mismatched_count",
    "consistency_violation_count", "consistency_applicable_count", "layout_distance",
    "score_amount_vnd", "score_datetime", "score_txn_id", "score_receiver",
    "image_score", "matches_phone_screen", "jpeg_recompression_count",
    "exif_present", "exif_software_present", "reader_read_count",
)

_LEDGER_STATUS_ORDER = ("match", "not_found", "mismatch", "no_ledger", "ambiguous", "unavailable")
_AVAILABLE_FORENSICS_STATUSES = ("OK", "PARTIAL", "NO_KEY_FIELDS")
NAN = math.nan


@dataclass(frozen=True)
class FeatureVector:
    values: tuple[float, ...]
    flags: tuple[str, ...] = ()


def feature_names_match(artifact_names: Any) -> bool:
    """True only when the artifact feature names equal the 21 names, in order."""
    return tuple(artifact_names) == FEATURE_NAMES if isinstance(artifact_names, (list, tuple)) else False


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def forensics_available(forensics: Any) -> bool:
    """Forensics_Available: status OK, PARTIAL or NO_KEY_FIELDS and `image_score` not null."""
    data = _dict(forensics)
    summary = _dict(data.get("forensics"))
    return (
        data.get("forensics_status") in _AVAILABLE_FORENSICS_STATUSES
        and summary.get("image_score") is not None
    )


class _Collector:
    def __init__(self) -> None:
        self.out_of_range = False

    def number(self, value: Any, lo: float | None, hi: float | None) -> float:
        """Clip into [lo, hi]; None and NaN stay NaN; infinite and non-numeric become NaN."""
        if value is None:
            return NAN
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.out_of_range = True
            return NAN
        value = float(value)
        if value != value:
            return NAN
        if math.isinf(value):
            self.out_of_range = True
            return NAN
        if lo is not None and value < lo:
            self.out_of_range = True
            return lo
        if hi is not None and value > hi:
            self.out_of_range = True
            return hi
        return value

    def flag(self, value: Any) -> float:
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        return NAN


def _group_scores(forensics: dict) -> tuple[Any, Any, Any, Any]:
    by_name = {
        f.get("name"): f.get("forensic_score")
        for f in forensics.get("fields", []) or []
        if isinstance(f, dict)
    }
    receiver = [
        v for v in (by_name.get("receiver_name"), by_name.get("receiver_account_last4"))
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
    ]
    return (
        by_name.get("amount_vnd"),
        by_name.get("datetime"),
        by_name.get("txn_id"),
        max(receiver) if receiver else None,
    )


def build(evidence: EvidenceSet) -> FeatureVector:
    """Build the 21-feature vector. Never raises."""
    try:
        return _build(evidence)
    except Exception:  # noqa: BLE001 - total by contract (requirement 3.4)
        return FeatureVector(values=tuple(NAN for _ in FEATURE_NAMES), flags=(FLAG_EVIDENCE_OUT_OF_RANGE,))


def _build(evidence: EvidenceSet) -> FeatureVector:
    c = _Collector()
    ledger = _dict(_dict(evidence.ledger).get("ledger"))
    consistency = _dict(evidence.consistency)
    forensics = _dict(evidence.forensics)
    reading = _dict(evidence.bill_reading)

    status = ledger.get("status")
    if status not in _LEDGER_STATUS_ORDER:
        status = "unavailable"
    one_hot = [1.0 if status == name else 0.0 for name in _LEDGER_STATUS_ORDER]
    matched = ledger.get("matched_on")
    mismatched = ledger.get("mismatched_fields")
    matched_count = float(len(matched)) if isinstance(matched, list) else NAN
    mismatched_count = float(len(mismatched)) if isinstance(mismatched, list) else NAN

    violation = c.number(consistency.get("violation_count"), 0.0, None)
    rules = consistency.get("rules")
    applicable = (
        float(sum(1 for r in rules if isinstance(r, dict) and r.get("applicable") is True))
        if isinstance(rules, list)
        else NAN
    )
    layout = c.number(consistency.get("layout_distance"), 0.0, None)

    available = forensics_available(forensics)
    if available:
        amount, when, txn, receiver = _group_scores(forensics)
        scores = [c.number(v, 0.0, 1.0) for v in (amount, when, txn, receiver)]
        image = c.number(_dict(forensics.get("forensics")).get("image_score"), 0.0, 1.0)
    else:
        scores = [NAN] * 4
        image = NAN

    meta = _dict(forensics.get("image_meta"))
    if meta:
        phone = c.flag(meta.get("matches_phone_screen"))
        recompression = c.number(meta.get("jpeg_recompression_count"), 0.0, None)
        exif_present = c.flag(meta.get("exif_present"))
        software = 1.0 if meta.get("exif_software") is not None else 0.0
    else:
        phone, recompression, exif_present, software = NAN, NAN, NAN, NAN

    fields = _dict(reading.get("fields"))
    read_count = float(
        sum(1 for f in fields.values() if isinstance(f, dict) and f.get("status") == "READ")
    )

    values = (
        *one_hot, matched_count, mismatched_count, violation, applicable, layout,
        *scores, image, phone, recompression, exif_present, software, read_count,
    )
    flags = (FLAG_EVIDENCE_OUT_OF_RANGE,) if c.out_of_range else ()
    return FeatureVector(values=values, flags=flags)
