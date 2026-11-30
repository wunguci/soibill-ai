"""Unit tests: rules-only scorer and Decision_Table (task 3.1)."""
from __future__ import annotations

import pytest

from soibill import config
from soibill.forensics import result as fr
from soibill.fusion.rules import (
    confirmed_match,
    evaluate,
    reduced_confidence,
    regime,
    retake_condition,
    risk_level,
    rules_only_entry,
    rules_only_score,
    rules_only_thresholds,
)
from soibill.fusion.types import LayerStatus, ThresholdEntry, Verdict

from . import helpers as h

ENTRY = ThresholdEntry(0.5, 0.3)


def _ev(**kw):
    return h.evidence(**kw)


# --- rules-only score -------------------------------------------------------------------------
def test_rules_only_zero_when_all_terms_omitted_or_zero():
    assert rules_only_score(_ev(consistency_=h.consistency(violations=0, layout_distance=None))) == 0.0
    assert rules_only_score(_ev()) == 0.0


def test_rules_only_terms(monkeypatch):
    monkeypatch.setattr(config, "RULES_VIOLATION_WEIGHT", 0.2)
    monkeypatch.setattr(config, "RULES_LAYOUT_WEIGHT", 5.0)
    assert rules_only_score(_ev(consistency_=h.consistency(violations=2, layout_distance=None))) == 0.4
    assert rules_only_score(_ev(consistency_=h.consistency(violations=0, layout_distance=0.06))) == 0.3
    assert rules_only_score(_ev(consistency_=h.consistency(violations=9, layout_distance=0.0))) == 1.0
    ev = _ev(ledger_=h.ledger("mismatch", mismatched=("amount_vnd",)))
    assert rules_only_score(ev) == 1.0
    ev = _ev(forensics=h.forensics_ok(0.77), layer_status=LayerStatus(forensics="OK"))
    assert rules_only_score(ev) == 0.77


def test_rules_only_ignores_image_score_when_forensics_unavailable():
    forensics = fr.build_unavailable_result("LOAD_ERROR")
    assert rules_only_score(_ev(forensics=forensics)) == 0.0


def test_rules_only_clips_and_omits_bad_inputs():
    forensics = h.forensics_ok(0.9)
    forensics["forensics"]["image_score"] = 1.8  # injected past the builder, which would reject it
    ev = _ev(
        forensics=forensics, layer_status=LayerStatus(forensics="OK"),
        consistency_=h.consistency(violations=0, layout_distance=float("nan")),
    )
    assert rules_only_score(ev) == 1.0
    ev = _ev(consistency_=h.consistency(violations=0, layout_distance=float("inf")))
    assert rules_only_score(ev) == 0.0


def test_rules_only_non_decreasing_in_image_score_and_violations():
    prev = -1.0
    for score in (0.0, 0.2, 0.5, 0.9, 1.0):
        s = rules_only_score(_ev(forensics=h.forensics_ok(score), layer_status=LayerStatus(forensics="OK")))
        assert s >= prev
        prev = s
    prev = -1.0
    for n in range(0, 12):
        s = rules_only_score(_ev(consistency_=h.consistency(violations=n)))
        assert s >= prev
        prev = s


def test_thresholds_come_from_config_and_are_locked_on_val():
    table = rules_only_thresholds()
    assert set(table) == {("linked", True), ("linked", False), ("no_ledger", True), ("no_ledger", False)}
    assert config.RULES_ONLY_LOCK_DATE == "2026-11-30"
    assert rules_only_entry(_ev()) == table[("linked", False)]
    assert rules_only_entry(_ev(ledger_=h.ledger("no_ledger", matched_on=()))) == table[("no_ledger", False)]
    assert regime(_ev(ledger_=h.ledger("no_ledger", matched_on=()))).value == "no_ledger"


def test_risk_level_boundaries():
    assert risk_level(0.2999, ENTRY) == "low"
    assert risk_level(0.3, ENTRY) == "medium"
    assert risk_level(0.4999, ENTRY) == "medium"
    assert risk_level(0.5, ENTRY) == "high"


# --- conditions -------------------------------------------------------------------------------
def test_confirmed_match():
    assert confirmed_match(_ev())
    assert not confirmed_match(_ev(ledger_=h.ledger("match", matched_on=("amount_vnd",))))
    assert not confirmed_match(_ev(ledger_=h.ledger("match", matched_on=("txn_id", "datetime"))))
    assert not confirmed_match(_ev(ledger_=h.ledger("not_found", matched_on=("amount_vnd", "txn_id"))))


def test_retake_condition():
    assert not retake_condition(_ev())
    assert retake_condition(_ev(reading_=h.reading(reader_status="OCR_EMPTY")))
    assert retake_condition(_ev(reading_=h.reading(unreadable=("txn_id", "amount_vnd"))))
    assert not retake_condition(_ev(reading_=h.reading(unreadable=("txn_id",))))


# --- decision rows ----------------------------------------------------------------------------
def test_row1_mismatch_gives_tampered_for_any_field():
    for field in ("amount_vnd", "txn_id", "datetime", "sender_name", "receiver_account_last4"):
        out = evaluate(_ev(ledger_=h.ledger("mismatch", mismatched=(field,), matched_on=())), 0.0, ENTRY)
        assert out.verdict is Verdict.TAMPERED_SUSPECTED


def test_row2_retake():
    out = evaluate(_ev(reading_=h.reading(reader_status="SCHEMA_INVALID")), 0.9, ENTRY)
    assert out.verdict is Verdict.NOT_FOUND and "RETAKE_PHOTO" in out.flags


def test_row3_confirmed_match_is_received_whatever_the_risk():
    for risk in (0.0, 0.4, 0.99):
        assert evaluate(_ev(), risk, ENTRY).verdict is Verdict.RECEIVED


def test_row3_flags_for_high_risk_and_violations():
    out = evaluate(_ev(consistency_=h.consistency(violations=2)), 0.9, ENTRY)
    assert out.verdict is Verdict.RECEIVED
    assert {"IMAGE_SIGNALS_DISAGREE", "CONSISTENCY_VIOLATIONS_PRESENT"} <= out.flags
    clean = evaluate(_ev(), 0.0, ENTRY)
    assert not clean.flags


@pytest.mark.parametrize("status", ["not_found", "ambiguous", "unavailable", "no_ledger"])
def test_row4_other_statuses(status):
    ev = _ev(ledger_=h.ledger(status, matched_on=()))
    assert evaluate(ev, 0.1, ENTRY).verdict is Verdict.NOT_FOUND
    assert evaluate(ev, 0.9, ENTRY).verdict is Verdict.TAMPERED_SUSPECTED


def test_status_flags():
    flags = lambda st, **kw: evaluate(_ev(ledger_=h.ledger(st, matched_on=(), **kw)), 0.0, ENTRY).flags  # noqa: E731
    assert "NO_LEDGER_REDUCED_CONFIDENCE" in flags("no_ledger")
    assert "LEDGER_AMBIGUOUS" in flags("ambiguous")
    assert "LEDGER_UNAVAILABLE" in flags("unavailable")
    assert "LEDGER_NOT_CONSULTED" in flags("not_found", reason="INVALID_INPUT")
    assert "LEDGER_NOT_CONSULTED" not in flags("not_found")


def test_match_without_amount_follows_row4_with_incomplete_flag():
    ev = _ev(ledger_=h.ledger("match", matched_on=("txn_id", "datetime")))
    out = evaluate(ev, 0.1, ENTRY)
    assert out.verdict is Verdict.NOT_FOUND and "LEDGER_MATCH_INCOMPLETE" in out.flags


def test_txn_id_not_compared_flag_with_received():
    # Bill without a readable txn_id, single fuzzy candidate, three fields matched.
    ev = _ev(
        reading_=h.reading(unreadable=("txn_id",)),
        ledger_=h.ledger("match", matched_on=("amount_vnd", "datetime", "sender_name"), candidates=1),
    )
    out = evaluate(ev, 0.0, ENTRY)
    assert out.verdict is Verdict.RECEIVED and "TXN_ID_NOT_COMPARED" in out.flags


def test_txn_id_read_but_not_matched_is_not_received():
    ev = _ev(ledger_=h.ledger("match", matched_on=("amount_vnd", "datetime")))
    out = evaluate(ev, 0.0, ENTRY)
    assert out.verdict is Verdict.NOT_FOUND
    assert {"TXN_ID_NOT_COMPARED", "LEDGER_MATCH_INCOMPLETE"} <= out.flags


def test_no_ledger_never_received():
    ev = _ev(ledger_=h.ledger("no_ledger", matched_on=("amount_vnd", "txn_id")))
    assert evaluate(ev, 0.0, ENTRY).verdict is not Verdict.RECEIVED


# --- forensics flags and reduced confidence ---------------------------------------------------
def _not_found(layer: str, forensics=None):
    return _ev(
        ledger_=h.ledger("not_found", matched_on=()),
        forensics=forensics or fr.build_unavailable_result("LOAD_ERROR"),
        layer_status=LayerStatus(forensics=layer),
    )


def test_forensics_pending_flag():
    out = evaluate(_not_found("PENDING"), 0.0, ENTRY)
    assert "FORENSICS_PENDING" in out.flags and "FORENSICS_UNAVAILABLE" not in out.flags


def test_forensics_unavailable_flag_for_timeout_and_error():
    for layer in ("TIMEOUT", "ERROR"):
        assert "FORENSICS_UNAVAILABLE" in evaluate(_not_found(layer), 0.0, ENTRY).flags


def test_skipped_confirmed_match_adds_no_forensics_flag():
    out = evaluate(_not_found("SKIPPED_CONFIRMED_MATCH"), 0.0, ENTRY)
    assert not ({"FORENSICS_PENDING", "FORENSICS_UNAVAILABLE"} & out.flags)


def test_skipped_not_deployed_adds_no_flag_but_reduces_confidence():
    ev = _not_found("SKIPPED_NOT_DEPLOYED", fr.build_skipped_result())
    out = evaluate(ev, 0.0, ENTRY)
    assert not ({"FORENSICS_PENDING", "FORENSICS_UNAVAILABLE"} & out.flags)
    assert reduced_confidence(ev, "model") is True
    # A confirmed match with an undeployed layer 4 is still RECEIVED, with reduced confidence.
    matched = _ev(forensics=fr.build_skipped_result(), layer_status=LayerStatus(forensics="SKIPPED_NOT_DEPLOYED"))
    assert evaluate(matched, 0.0, ENTRY).verdict is Verdict.RECEIVED
    assert reduced_confidence(matched, "model") is True


def test_reduced_confidence_conditions():
    full = _ev(forensics=h.forensics_ok(), layer_status=LayerStatus(forensics="OK"))
    assert reduced_confidence(full, "model") is False
    assert reduced_confidence(full, "rules_only") is True
    assert reduced_confidence(_ev(), "model") is False  # confirmed match, forensics skipped for it
    for status in ("no_ledger", "ambiguous", "unavailable"):
        ev = _ev(ledger_=h.ledger(status, matched_on=()), forensics=h.forensics_ok(),
                 layer_status=LayerStatus(forensics="OK", ledger="OK"))
        assert reduced_confidence(ev, "model") is True
    bad_reader = _ev(reading_=h.reading(reader_status="OCR_FAILED"), forensics=h.forensics_ok(),
                     layer_status=LayerStatus(forensics="OK"))
    assert reduced_confidence(bad_reader, "model") is True
    timed_out = _ev(forensics=h.forensics_ok(), layer_status=LayerStatus(forensics="OK", consistency="TIMEOUT"))
    assert reduced_confidence(timed_out, "model") is True
    no_seller = _ev(forensics=h.forensics_ok(), layer_status=LayerStatus(forensics="OK", ledger="SKIPPED_NO_SELLER"))
    assert reduced_confidence(no_seller, "model") is False


def test_config_thresholds_match_the_recorded_val_lock():
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "data" / "metrics" / "evaluation-results.json"
    if not path.exists():
        import pytest

        pytest.skip("data/metrics/evaluation-results.json is not in this checkout")
    lock = json.loads(path.read_text(encoding="utf-8"))["fusion"]["rules_only_lock"]
    assert lock["locked_on"] == "validation"
    assert lock["lock_date"] == config.RULES_ONLY_LOCK_DATE
    assert lock["weights"] == {
        "RULES_VIOLATION_WEIGHT": config.RULES_VIOLATION_WEIGHT,
        "RULES_LAYOUT_WEIGHT": config.RULES_LAYOUT_WEIGHT,
    }
    want = (lock["thresholds"]["risk_threshold"], lock["thresholds"]["medium_threshold"])
    assert config.RULES_ONLY_THRESHOLDS[("linked", False)] == want
    assert config.RULES_ONLY_THRESHOLDS[("no_ledger", False)] == want
