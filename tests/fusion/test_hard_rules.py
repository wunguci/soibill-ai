"""Hard_Rules: example tests (task 3.2) and the two product-rule properties (tasks 3.3, 3.4)."""
from __future__ import annotations

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from soibill.fusion.hard_rules import SEVERITY, apply
from soibill.fusion.rules import confirmed_match, evaluate
from soibill.fusion.types import DecisionOutcome, ThresholdEntry, Verdict

from . import helpers as h
from .strategies import light_evidence_sets

ENTRY = ThresholdEntry(0.5, 0.3)
_verdicts = st.sampled_from(list(Verdict))
_risks = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
_entries = st.tuples(_risks, _risks).map(lambda p: ThresholdEntry(max(p), min(p)))


def _candidate(verdict: Verdict, level: str = "low") -> DecisionOutcome:
    return DecisionOutcome(verdict=verdict, risk_level=level)


# --- examples ---------------------------------------------------------------------------------
def test_hr1_downgrades_received_without_confirmed_match():
    ev = h.evidence(ledger_=h.ledger("not_found", matched_on=()))
    out = apply(_candidate(Verdict.RECEIVED), ev, 0.1, 0.1, ENTRY)
    assert out.verdict is Verdict.NOT_FOUND and out.hard_rules_applied == ("HR1",)


def test_received_kept_for_confirmed_match():
    out = apply(_candidate(Verdict.RECEIVED), h.evidence(), 0.1, 0.1, ENTRY)
    assert out.verdict is Verdict.RECEIVED and out.hard_rules_applied == ()
    assert out.risk == 0.1 and out.risk_level == "low"


def test_hr2_escalates_and_floors_risk_keeping_raw():
    ev = h.evidence(ledger_=h.ledger("mismatch", mismatched=("amount_vnd",), matched_on=()))
    out = apply(_candidate(Verdict.NOT_FOUND), ev, 0.1, 0.1, ENTRY)
    assert out.verdict is Verdict.TAMPERED_SUSPECTED and out.hard_rules_applied == ("HR2",)
    assert out.risk == 0.5 and out.risk_raw == 0.1 and out.risk_level == "high"


def test_row1_mismatch_on_other_field_floors_risk_without_naming_a_rule():
    ev = h.evidence(ledger_=h.ledger("mismatch", mismatched=("txn_id",), matched_on=()))
    cand = evaluate(ev, 0.1, ENTRY)
    out = apply(cand, ev, 0.1, 0.1, ENTRY)
    assert out.verdict is Verdict.TAMPERED_SUSPECTED and out.hard_rules_applied == ()
    assert out.risk == 0.5 and out.risk_level == "high"


def test_model_risk_above_threshold_is_kept():
    ev = h.evidence(ledger_=h.ledger("mismatch", mismatched=("amount_vnd",), matched_on=()))
    out = apply(_candidate(Verdict.TAMPERED_SUSPECTED), ev, 0.9, 0.9, ENTRY)
    assert out.risk == 0.9 and out.hard_rules_applied == ()


def test_no_floor_without_ledger_mismatch():
    ev = h.evidence(ledger_=h.ledger("not_found", matched_on=()))
    out = apply(_candidate(Verdict.TAMPERED_SUSPECTED, "high"), ev, 0.7, 0.7, ENTRY)
    assert out.risk == 0.7 and out.risk_level == "high"


# --- Property 1: hard rule 1 ------------------------------------------------------------------
# Feature: fusion-and-ui, Property 1: Hard rule 1, RECEIVED requires Confirmed_Match
@pytest.mark.slow
@settings(max_examples=10_000)
@given(light_evidence_sets(), _verdicts, _risks, _entries)
@example(h.evidence(), Verdict.RECEIVED, 0.0, ENTRY)
@example(h.evidence(ledger_=h.ledger("match", matched_on=("amount_vnd",))), Verdict.RECEIVED, 0.0, ENTRY)
def test_property_received_requires_confirmed_match(evidence, candidate, risk, entry):
    # Directly on any candidate verdict.
    out = apply(_candidate(candidate), evidence, risk, risk, entry)
    if out.verdict is Verdict.RECEIVED:
        ledger = evidence.ledger["ledger"]
        assert ledger["status"] == "match"
        assert "amount_vnd" in ledger["matched_on"]
        assert len(ledger["matched_on"]) >= 2
        assert confirmed_match(evidence)
    # Through the Decision_Table, for any risk and any entry.
    decided = evaluate(evidence, risk, entry)
    final = apply(decided, evidence, risk, risk, entry)
    if final.verdict is Verdict.RECEIVED:
        assert confirmed_match(evidence)


# --- Property 2: hard rule 2 ------------------------------------------------------------------
# Feature: fusion-and-ui, Property 2: Hard rule 2, mismatched amount always escalates
@pytest.mark.slow
@settings(max_examples=10_000)
@given(light_evidence_sets(), _verdicts, _risks, _entries)
@example(h.evidence(ledger_=h.ledger("mismatch", mismatched=("amount_vnd",), matched_on=())),
         Verdict.RECEIVED, 0.0, ENTRY)
def test_property_mismatched_amount_always_escalates(evidence, candidate, risk, entry):
    ledger = evidence.ledger["ledger"]
    applies = ledger["status"] == "mismatch" and "amount_vnd" in ledger["mismatched_fields"]
    out = apply(_candidate(candidate), evidence, risk, risk, entry)
    decided = apply(evaluate(evidence, risk, entry), evidence, risk, risk, entry)
    if applies:
        assert out.verdict is Verdict.TAMPERED_SUSPECTED
        assert decided.verdict is Verdict.TAMPERED_SUSPECTED
        assert out.risk >= entry.risk_threshold and out.risk_level == "high"
        assert out.risk_raw == risk
    # Hard rules never lower Severity.
    assert SEVERITY[out.verdict.value] >= SEVERITY[candidate.value]
