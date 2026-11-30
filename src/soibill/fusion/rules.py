"""Rules-only scorer and Decision_Table (requirements 4 and 7).

Pure functions of the Evidence_Set and the Risk: no clock, random source, network or file.
Weights and thresholds are read from `soibill.config` at call time, never written here.

The rules-only thresholds in `config.py` are locked on the validation split (2026-11-30,
`scripts/lock-rules-only.py`); the weights are design values. The Risk is still a rules-based estimate,
not a calibrated probability.
Python 3.11 compatible.
"""
from __future__ import annotations

import math
from typing import Any

from soibill import config
from soibill.fusion.features import forensics_available
from soibill.ledger.matcher import normalize_txn_id
from soibill.fusion.types import (
    FLAG_CONSISTENCY_VIOLATIONS_PRESENT,
    FLAG_FORENSICS_PENDING,
    FLAG_FORENSICS_UNAVAILABLE,
    FLAG_IMAGE_SIGNALS_DISAGREE,
    FLAG_LEDGER_AMBIGUOUS,
    FLAG_LEDGER_MATCH_INCOMPLETE,
    FLAG_LEDGER_NOT_CONSULTED,
    FLAG_LEDGER_UNAVAILABLE,
    FLAG_NO_LEDGER_REDUCED_CONFIDENCE,
    FLAG_RETAKE_PHOTO,
    FLAG_TXN_ID_NOT_COMPARED,
    LAYER_OK,
    LAYER_PENDING,
    LAYER_SKIPPED_CONFIRMED_MATCH,
    LAYER_SKIPPED_NO_SELLER,
    DecisionOutcome,
    EvidenceSet,
    Regime,
    ThresholdEntry,
    Verdict,
)


def rules_only_thresholds() -> dict[tuple[str, bool], ThresholdEntry]:
    """The four rules-only Threshold_Table entries, read from config."""
    return {key: ThresholdEntry(*pair) for key, pair in config.RULES_ONLY_THRESHOLDS.items()}


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _ledger(evidence: EvidenceSet) -> dict:
    return _dict(_dict(evidence.ledger).get("ledger"))


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def regime(evidence: EvidenceSet) -> Regime:
    """`linked` unless `ledger.status` is `no_ledger` (Ledger_Linked)."""
    return Regime.NO_LEDGER if _ledger(evidence).get("status") == "no_ledger" else Regime.LINKED


def rules_only_entry(evidence: EvidenceSet) -> ThresholdEntry:
    return rules_only_thresholds()[(regime(evidence).value, forensics_available(evidence.forensics))]


def risk_level(risk: float, entry: ThresholdEntry) -> str:
    """low: risk < medium; medium: medium <= risk < risk_threshold; high: risk >= risk_threshold."""
    if risk >= entry.risk_threshold:
        return "high"
    if risk >= entry.medium_threshold:
        return "medium"
    return "low"


def _clip(value: Any, hi: float | None) -> float | None:
    """Clip to [0, hi]; None, NaN, infinite and non-numeric values are omitted (None)."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        return None
    value = max(value, 0.0)
    return min(value, hi) if hi is not None else value


def rules_only_score(evidence: EvidenceSet) -> float:
    """Largest of the four terms of requirement 7.1, rounded to 4 decimals, within 0.0 to 1.0."""
    terms: list[float] = []
    if forensics_available(evidence.forensics):
        image = _clip(_dict(_dict(evidence.forensics).get("forensics")).get("image_score"), 1.0)
        if image is not None:
            terms.append(image)
    consistency = _dict(evidence.consistency)
    violations = _clip(consistency.get("violation_count"), None)
    if violations is not None:
        terms.append(min(1.0, config.RULES_VIOLATION_WEIGHT * violations))
    layout = _clip(consistency.get("layout_distance"), None)
    if layout is not None:
        terms.append(min(1.0, config.RULES_LAYOUT_WEIGHT * layout))
    if _ledger(evidence).get("status") == "mismatch":
        terms.append(1.0)
    return round(min(1.0, max(terms)), 4) if terms else 0.0


def _reader_status(evidence: EvidenceSet) -> Any:
    return _dict(evidence.bill_reading).get("reader_status")


def _field_unreadable(evidence: EvidenceSet, key: str) -> bool:
    field = _dict(_dict(evidence.bill_reading).get("fields")).get(key)
    return not (isinstance(field, dict) and field.get("status") == "READ")


def retake_condition(evidence: EvidenceSet) -> bool:
    """`reader_status` is not OK, or both `txn_id` and `amount_vnd` are UNREADABLE."""
    return _reader_status(evidence) != "OK" or (
        _field_unreadable(evidence, "txn_id") and _field_unreadable(evidence, "amount_vnd")
    )


def bill_has_txn_id(evidence: EvidenceSet) -> bool:
    """The bill reading has a READ, non-empty `txn_id`."""
    field = _dict(_dict(evidence.bill_reading).get("fields")).get("txn_id")
    return (
        isinstance(field, dict)
        and field.get("status") == "READ"
        and isinstance(field.get("value"), str)
        and normalize_txn_id(field["value"]) != ""
    )


# Fields that must all match when the bill has no readable txn_id (docs/DECISIONS.md).
NO_TXN_REQUIRED_FIELDS = ("amount_vnd", "datetime", "sender_name")


def confirmed_match(evidence: EvidenceSet) -> bool:
    """Confirmed_Match, stricter than the glossary (docs/DECISIONS.md, 28/11):

    - `ledger.status` must be `match` (so `ambiguous` is never confirmed);
    - bill with a readable `txn_id`: `txn_id` and `amount_vnd` both in `matched_on`;
    - bill without a readable `txn_id`: `amount_vnd`, `datetime` and `sender_name` all in
      `matched_on`, and `candidates_count` = 1.

    Both branches imply the glossary condition (`amount_vnd` matched, at least 2 fields).
    """
    ledger = _ledger(evidence)
    if ledger.get("status") != "match":
        return False
    matched = set(_list(ledger.get("matched_on")))
    if "amount_vnd" not in matched:
        return False
    if bill_has_txn_id(evidence):
        return "txn_id" in matched
    count = ledger.get("candidates_count")
    single = isinstance(count, int) and not isinstance(count, bool) and count == 1
    return set(NO_TXN_REQUIRED_FIELDS) <= matched and single


def reduced_confidence(evidence: EvidenceSet, risk_source: str) -> bool:
    """Requirement 4.9. `layer_status.forensics` = SKIPPED_NOT_DEPLOYED counts as an entry that is
    not OK, so it reduces confidence. SKIPPED_NO_SELLER (ledger) and SKIPPED_CONFIRMED_MATCH
    (forensics) are the two skips that do not."""
    ledger_status = _ledger(evidence).get("status")
    if ledger_status in ("no_ledger", "ambiguous", "unavailable"):
        return True
    layers = evidence.layer_status.to_dict()
    if not forensics_available(evidence.forensics) and (
        layers["forensics"] != LAYER_SKIPPED_CONFIRMED_MATCH
    ):
        return True
    if _reader_status(evidence) != "OK" or risk_source == "rules_only":
        return True
    neutral = (LAYER_OK, LAYER_SKIPPED_NO_SELLER, LAYER_SKIPPED_CONFIRMED_MATCH)
    return any(value not in neutral for value in layers.values())


def _ledger_flags(evidence: EvidenceSet) -> set[str]:
    ledger = _ledger(evidence)
    status = ledger.get("status")
    flags: set[str] = set()
    if status == "no_ledger":
        flags.add(FLAG_NO_LEDGER_REDUCED_CONFIDENCE)
    elif status == "ambiguous":
        flags.add(FLAG_LEDGER_AMBIGUOUS)
    elif status == "unavailable":
        flags.add(FLAG_LEDGER_UNAVAILABLE)
    elif status == "not_found" and ledger.get("reason") == "INVALID_INPUT":
        flags.add(FLAG_LEDGER_NOT_CONSULTED)
    elif status == "match":
        matched = _list(ledger.get("matched_on"))
        if not confirmed_match(evidence):
            flags.add(FLAG_LEDGER_MATCH_INCOMPLETE)
        if "txn_id" not in matched and "txn_id" not in _list(ledger.get("mismatched_fields")):
            flags.add(FLAG_TXN_ID_NOT_COMPARED)
    return flags


def _forensics_flags(evidence: EvidenceSet) -> set[str]:
    """Requirement 4.10. SKIPPED_NOT_DEPLOYED adds no flag: the image was not checked, which is
    neutral. Reduced confidence is set separately."""
    if forensics_available(evidence.forensics):
        return set()
    state = evidence.layer_status.forensics
    if state == LAYER_PENDING:
        return {FLAG_FORENSICS_PENDING}
    if state in (LAYER_SKIPPED_CONFIRMED_MATCH, "SKIPPED_NOT_DEPLOYED"):
        return set()
    return {FLAG_FORENSICS_UNAVAILABLE}


def evaluate(evidence: EvidenceSet, risk: float, entry: ThresholdEntry) -> DecisionOutcome:
    """Decision_Table: rows in the fixed order of requirement 4.1."""
    ledger = _ledger(evidence)
    level = risk_level(risk, entry)
    flags = _ledger_flags(evidence) | _forensics_flags(evidence)
    if ledger.get("status") == "mismatch":
        verdict = Verdict.TAMPERED_SUSPECTED
    elif retake_condition(evidence):
        verdict = Verdict.NOT_FOUND
        flags.add(FLAG_RETAKE_PHOTO)
    elif confirmed_match(evidence):
        verdict = Verdict.RECEIVED
    else:
        verdict = Verdict.TAMPERED_SUSPECTED if level == "high" else Verdict.NOT_FOUND
    if verdict is Verdict.RECEIVED:
        if level == "high":
            flags.add(FLAG_IMAGE_SIGNALS_DISAGREE)
        violations = _dict(evidence.consistency).get("violation_count")
        if isinstance(violations, (int, float)) and not isinstance(violations, bool) and violations >= 1:
            flags.add(FLAG_CONSISTENCY_VIOLATIONS_PRESENT)
    return DecisionOutcome(verdict=verdict, risk_level=level, flags=frozenset(flags))
