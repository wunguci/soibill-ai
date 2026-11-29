"""Stricter Confirmed_Match (milestone 1.5): examples and properties for each condition."""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from soibill.fusion.hard_rules import apply
from soibill.fusion.result import build_timings
from soibill.fusion.rules import bill_has_txn_id, confirmed_match, evaluate
from soibill.fusion.types import DecisionOutcome, LayerStatus, ThresholdEntry, Verdict
from soibill.fusion.verdict import build_check_result

from . import helpers as h
from .strategies import evidence_sets, light_evidence_sets

ENTRY = ThresholdEntry(0.5, 0.3)
NO_TXN = h.reading(unreadable=("txn_id",))
THREE = ("amount_vnd", "datetime", "sender_name")


def _final(evidence, risk=0.0, candidate=None, entry=ENTRY):
    """Verdict after Decision_Table (or a forced candidate) and Hard_Rules."""
    cand = candidate if candidate is not None else evaluate(evidence, risk, entry)
    return apply(cand, evidence, risk, risk, entry).verdict


def _check(evidence, **kw):
    return build_check_result(
        evidence, check_id="chk_20261128_0001", created_at="a", expires_at="b",
        forensics_state="SKIPPED", demo=False, timings_ms=build_timings(), **kw,
    )


# --- condition 1: bill with a readable txn_id -------------------------------------------------
def test_txn_read_requires_txn_and_amount_matched():
    ok = h.evidence(ledger_=h.ledger("match", matched_on=("txn_id", "amount_vnd")))
    assert bill_has_txn_id(ok) and confirmed_match(ok)
    assert _final(ok) is Verdict.RECEIVED


@pytest.mark.parametrize(
    "matched",
    [
        ("amount_vnd", "datetime", "sender_name", "receiver_account_last4"),  # txn_id missing
        ("txn_id", "datetime", "sender_name"),  # amount missing
        ("txn_id",),
    ],
)
def test_txn_read_without_both_is_not_received(matched):
    ev = h.evidence(ledger_=h.ledger("match", matched_on=matched, candidates=1))
    assert not confirmed_match(ev)
    assert _final(ev) is not Verdict.RECEIVED
    # A forced RECEIVED candidate is downgraded by hard rule 1.
    forced = DecisionOutcome(verdict=Verdict.RECEIVED, risk_level="low")
    assert _final(ev, candidate=forced) is Verdict.NOT_FOUND


def test_txn_value_that_normalizes_to_empty_counts_as_unreadable():
    reading = h.reading()
    reading["fields"]["txn_id"]["value"] = " \t "  # only white space, as the ledger normalizes
    ev = h.evidence(reading_=reading, ledger_=h.ledger("match", matched_on=THREE, candidates=1))
    assert not bill_has_txn_id(ev) and confirmed_match(ev)


# --- condition 2: bill without a readable txn_id ----------------------------------------------
def test_no_txn_requires_three_fields_and_single_candidate():
    ev = h.evidence(reading_=NO_TXN, ledger_=h.ledger("match", matched_on=THREE, candidates=1))
    assert confirmed_match(ev) and _final(ev) is Verdict.RECEIVED


@pytest.mark.parametrize(
    "matched, candidates",
    [
        (THREE, 0),
        (THREE, 2),
        (("amount_vnd", "datetime"), 1),
        (("amount_vnd", "sender_name"), 1),
        (("datetime", "sender_name", "receiver_account_last4"), 1),
        (("amount_vnd", "datetime", "receiver_account_last4"), 1),
    ],
)
def test_no_txn_without_all_conditions_is_not_received(matched, candidates):
    ev = h.evidence(reading_=NO_TXN, ledger_=h.ledger("match", matched_on=matched, candidates=candidates))
    assert not confirmed_match(ev)
    assert _final(ev) is not Verdict.RECEIVED


# --- condition 3: ambiguous -------------------------------------------------------------------
@pytest.mark.parametrize("reading", [h.reading(), NO_TXN])
def test_ambiguous_is_never_received(reading):
    ev = h.evidence(reading_=reading,
                    ledger_=h.ledger("ambiguous", matched_on=("txn_id", *THREE), candidates=1))
    assert not confirmed_match(ev)
    forced = DecisionOutcome(verdict=Verdict.RECEIVED, risk_level="low")
    for risk in (0.0, 0.99):
        assert _final(ev, risk) is not Verdict.RECEIVED
        assert _final(ev, risk, candidate=forced) is not Verdict.RECEIVED


# --- TXN_ALREADY_CHECKED ----------------------------------------------------------------------
def test_txn_already_checked_keeps_the_verdict_and_warns_in_the_stop_point():
    ev = h.evidence(forensics=None, layer_status=LayerStatus(forensics="SKIPPED_CONFIRMED_MATCH"))
    first = _check(ev)
    again = _check(ev, txn_already_checked=True)
    assert "TXN_ALREADY_CHECKED" not in first["flags"]
    assert "TXN_ALREADY_CHECKED" in again["flags"]
    for key in ("verdict", "risk", "risk_level", "explanation_vi"):
        assert first[key] == again[key]
    assert again["stop_point"].endswith(first["stop_point"])
    assert again["stop_point"].startswith("Mã giao dịch này đã được soi")


# --- properties -------------------------------------------------------------------------------
def _assert_rules(evidence, verdict):
    if verdict is not Verdict.RECEIVED:
        return
    ledger = evidence.ledger["ledger"]
    assert ledger["status"] == "match"  # so never ambiguous
    matched = set(ledger["matched_on"])
    if bill_has_txn_id(evidence):
        assert {"txn_id", "amount_vnd"} <= matched
    else:
        assert set(THREE) <= matched and ledger["candidates_count"] == 1


_verdicts = st.sampled_from(list(Verdict))
_risks = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


# Feature: fusion-and-ui, Property 1b: RECEIVED needs the stricter Confirmed_Match
@pytest.mark.slow
@settings(max_examples=10_000)
@given(light_evidence_sets(), _verdicts, _risks)
def test_property_stricter_confirmed_match(evidence, candidate, risk):
    forced = DecisionOutcome(verdict=candidate, risk_level="low")
    _assert_rules(evidence, _final(evidence, risk, candidate=forced))
    _assert_rules(evidence, _final(evidence, risk))
    if evidence.ledger["ledger"]["status"] == "ambiguous":
        assert _final(evidence, risk, candidate=forced) is not Verdict.RECEIVED


@given(evidence_sets())
def test_property_stricter_confirmed_match_end_to_end(evidence):
    result = _check(evidence)
    _assert_rules(evidence, Verdict(result["verdict"]))
