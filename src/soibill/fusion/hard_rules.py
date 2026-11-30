"""Hard_Rules: the product rules that run last; no model may override them (requirement 5).

Same code path for `risk_source` `model` and `rules_only`. Only keeps or raises Severity, and
is idempotent. Python 3.11 compatible.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from soibill.fusion.rules import confirmed_match
from soibill.fusion.types import (
    VERDICT_SEVERITY,
    DecisionOutcome,
    EvidenceSet,
    ThresholdEntry,
    Verdict,
)

SEVERITY = VERDICT_SEVERITY


@dataclass(frozen=True)
class HardRulesOutcome:
    verdict: Verdict
    risk: float
    risk_raw: float
    risk_level: str
    hard_rules_applied: tuple[str, ...] = ()


def _ledger(evidence: EvidenceSet) -> dict:
    ledger = evidence.ledger.get("ledger") if isinstance(evidence.ledger, dict) else None
    return ledger if isinstance(ledger, dict) else {}


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _ceil4(value: float) -> float:
    """Round up to 4 decimals, so the floored risk is never below `risk_threshold` while the risk
    keeps the 4-decimal format. A threshold that already has at most 4 decimals is unchanged."""
    scaled = value * 10_000
    nearest = round(scaled)
    if abs(scaled - nearest) < 1e-9 and (nearest > 0 or value == 0):
        return nearest / 10_000
    return math.ceil(scaled) / 10_000


def apply(
    candidate: DecisionOutcome,
    evidence: EvidenceSet,
    risk: float,
    risk_raw: float,
    entry: ThresholdEntry,
) -> HardRulesOutcome:
    """Apply HR1 and HR2 to the candidate verdict.

    HR1: RECEIVED only for a Confirmed_Match, otherwise NOT_FOUND.
    HR2: `mismatch` with `amount_vnd` in `mismatched_fields` gives at least TAMPERED_SUSPECTED.
    On a TAMPERED_SUSPECTED verdict caused by a ledger mismatch (Row 1 or HR2), `risk` is raised
    to `risk_threshold`, `risk_raw` is kept, and `risk_level` is `high`.
    """
    verdict = candidate.verdict
    applied: list[str] = []
    ledger = _ledger(evidence)

    if verdict is Verdict.RECEIVED and not confirmed_match(evidence):
        verdict = Verdict.NOT_FOUND
        applied.append("HR1")

    if (
        ledger.get("status") == "mismatch"
        and "amount_vnd" in _as_list(ledger.get("mismatched_fields"))
        and SEVERITY[verdict.value] < SEVERITY[Verdict.TAMPERED_SUSPECTED.value]
    ):
        verdict = Verdict.TAMPERED_SUSPECTED
        applied.append("HR2")

    final_risk, level = risk, candidate.risk_level
    if ledger.get("status") == "mismatch" and verdict is Verdict.TAMPERED_SUSPECTED:
        final_risk = max(risk, _ceil4(entry.risk_threshold))
        level = "high"

    return HardRulesOutcome(
        verdict=verdict,
        risk=final_risk,
        risk_raw=risk_raw,
        risk_level=level,
        hard_rules_applied=tuple(applied),
    )
