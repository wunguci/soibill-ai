"""Layer 5 composition root: Evidence_Set -> CheckResult (task 7.1).

Order: Feature_Builder -> Risk_Model or Rules_Only_Scorer -> Decision_Table -> Hard_Rules ->
template explanation and stop point -> CheckResult. Hard_Rules are called from this one place,
and nothing after them changes `verdict`, `risk` or `risk_level`.

There is no Explainer: the explanation is always a fixed template (`explanation_source` =
`template`), see docs/DECISIONS.md. Without a usable risk model the rules-only path is used with
the flag FUSION_MODEL_UNAVAILABLE (requirement 6.8). Pure aside from the optional injected model.
Python 3.11 compatible.
"""
from __future__ import annotations

import math
from typing import Any, Protocol

from soibill.fusion import hard_rules
from soibill.fusion.features import FeatureVector, build, forensics_available
from soibill.fusion.result import assemble_check_result
from soibill.fusion.rules import (
    evaluate,
    reduced_confidence,
    regime,
    rules_only_entry,
    rules_only_score,
)
from soibill.fusion.templates import (
    explanation_template,
    stop_point_for,
    template_condition,
    txn_reuse_warning,
)
from soibill.fusion.types import (
    FLAG_FUSION_MODEL_UNAVAILABLE,
    FLAG_RISK_INVALID,
    FLAG_TXN_ALREADY_CHECKED,
    EvidenceSet,
    ThresholdEntry,
)


class RiskModel(Protocol):
    """What `build_check_result` needs from a loaded Fusion_Artifact (task 4.1, not built yet)."""

    model_version: str

    def score(self, vector: FeatureVector) -> float: ...

    def entry(self, regime: str, forensics_available: bool) -> ThresholdEntry: ...


def _valid_risk(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and not math.isnan(value)
        and not math.isinf(value)
        and 0.0 <= value <= 1.0
    )


def _score(evidence: EvidenceSet, vector: FeatureVector, model: RiskModel | None):
    """Return (risk, entry, risk_source, model_version, flags)."""
    if model is not None:
        try:
            raw = model.score(vector)
            entry = model.entry(regime(evidence).value, forensics_available(evidence.forensics))
            version = model.model_version
        except Exception:  # noqa: BLE001 - any model failure takes the rules-only path (6.8)
            pass
        else:
            if _valid_risk(raw):
                return round(float(raw), 4), entry, "model", version, set()
            return (
                rules_only_score(evidence),
                rules_only_entry(evidence),
                "rules_only",
                None,
                {FLAG_RISK_INVALID},
            )
    return (
        rules_only_score(evidence),
        rules_only_entry(evidence),
        "rules_only",
        None,
        {FLAG_FUSION_MODEL_UNAVAILABLE},
    )


def _clean_image(evidence: EvidenceSet) -> bool:
    """Forensics available and the image score below the forensics `image_threshold`."""
    if not forensics_available(evidence.forensics):
        return False
    summary = evidence.forensics.get("forensics") or {}
    score, threshold = summary.get("image_score"), summary.get("image_threshold")
    return _valid_risk(score) and _valid_risk(threshold) and score < threshold


def build_check_result(
    evidence: EvidenceSet,
    *,
    check_id: str,
    created_at: str,
    expires_at: str,
    forensics_state: str,
    demo: bool,
    timings_ms: dict,
    model: RiskModel | None = None,
    txn_already_checked: bool = False,
    txn_first_checked_at: str | None = None,
    heatmap_url: str | None = None,
    image_url: str | None = None,
) -> dict:
    """Build the CheckResult of one Evidence_Set. Raises only on a malformed layer result, which
    the caller turns into the safe default of requirement 2.9.

    `txn_already_checked` is set by the Orchestrator when the matched transaction code was
    already matched in an earlier check (`txn_first_checked_at`, ISO time, when known). It adds the
    flag TXN_ALREADY_CHECKED and a warning in front of the stop point; the verdict is unchanged."""
    vector = build(evidence)
    risk, entry, risk_source, model_version, flags = _score(evidence, vector, model)
    flags |= set(vector.flags)
    if txn_already_checked:
        flags.add(FLAG_TXN_ALREADY_CHECKED)

    candidate = evaluate(evidence, risk, entry)
    flags |= set(candidate.flags)
    outcome = hard_rules.apply(candidate, evidence, risk, risk, entry)
    # Nothing below changes verdict, risk or risk_level.

    stop_point = stop_point_for(evidence, outcome.verdict)
    if txn_already_checked:
        stop_point = f"{txn_reuse_warning(txn_first_checked_at, evidence.request_time)} {stop_point}"
    condition = template_condition(
        evidence, outcome.verdict, clean_image=_clean_image(evidence)
    )
    return assemble_check_result(
        check_id=check_id,
        created_at=created_at,
        expires_at=expires_at,
        verdict=outcome.verdict.value,
        risk=outcome.risk,
        risk_raw=outcome.risk_raw,
        risk_level=outcome.risk_level,
        risk_source=risk_source,
        risk_calibrated=risk_source == "model",
        reduced_confidence=reduced_confidence(evidence, risk_source),
        flags=flags,
        bill_reading=evidence.bill_reading,
        ledger_result=evidence.ledger,
        consistency_result=evidence.consistency,
        forensics_result=evidence.forensics,
        layer_status=evidence.layer_status,
        hard_rules_applied=list(outcome.hard_rules_applied),
        explanation_vi=explanation_template(outcome.verdict, condition),
        explanation_source="template",
        stop_point=stop_point,
        model_version=model_version,
        demo=demo,
        forensics_state=forensics_state,
        timings_ms=timings_ms,
        heatmap_url=heatmap_url,
        image_url=image_url,
    )
