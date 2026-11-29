"""Unit tests: templates and stop points (task 5.2; review 29/11, bugs 1 and 2)."""
from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given, settings

from soibill.forensics import result as fr
from soibill.fusion.result import build_timings, contains_forbidden_term
from soibill.fusion.templates import (
    CONDITIONS,
    CONDITIONS_BY_VERDICT,
    EXPLANATIONS,
    STOP_POINTS,
    explanation_template,
    stop_point,
    stop_point_for,
    template_condition,
)
from soibill.fusion.types import LayerStatus, ThresholdEntry, Verdict
from soibill.fusion.verdict import build_check_result

from . import helpers as h
from .strategies import evidence_sets

# Phrases that would contradict a verdict, from requirement 9.3, plus the sentences that review
# 29/11 found under a TAMPERED_SUSPECTED verdict.
CONTRADICT = {
    "RECEIVED": ("chưa thấy tiền", "đừng giao hàng", "chưa nhận được tiền", "chưa xác nhận",
                 "chưa đọc được", "khác với"),
    "NOT_FOUND": ("đã nhận tiền", "tiền đã về", "ảnh có dấu hiệu sửa", "ảnh đã bị sửa", "khớp.",
                  "khác với giao dịch", "bất thường"),
    "TAMPERED_SUSPECTED": ("đã nhận tiền", "tiền đã về", "chưa liên kết sổ", "chưa đọc được số tiền",
                           "chưa thấy khoản thanh toán khớp", "khớp."),
}
# Wording that would say or imply the image is fine, or that it was edited.
IMPLIES_CLEAN = ("nguyên bản", "chưa bị sửa", "không bị sửa", "hợp lệ", "đã xác minh",
                 "xác thực", "ảnh thật", "bill thật", "ảnh sạch", "genuine", "verified", "unedited")
CLAIMS_EDIT = ("bị sửa", "đã sửa", "chỉnh sửa", "giả")


def _all_pairs():
    for verdict, conditions in CONDITIONS_BY_VERDICT.items():
        for condition in conditions:
            yield verdict, condition


def _lower(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


# --- the text tables ----------------------------------------------------------------------------
def test_every_pair_has_a_neutral_vietnamese_explanation_and_stop_point():
    for verdict, condition in _all_pairs():
        for text in (explanation_template(verdict, condition), stop_point(verdict, condition)):
            assert text and text == unicodedata.normalize("NFC", text), (verdict, condition)
            assert not contains_forbidden_term(text), text
            assert not any(p in _lower(text) for p in IMPLIES_CLEAN), text
            assert text.endswith("."), text


def test_no_explanation_contradicts_its_verdict():
    for verdict, condition in _all_pairs():
        text = _lower(explanation_template(verdict, condition))
        assert not any(p in text for p in CONTRADICT[verdict.value]), (verdict, condition, text)


def test_tampered_texts_never_claim_the_image_was_edited():
    for condition in CONDITIONS_BY_VERDICT[Verdict.TAMPERED_SUSPECTED]:
        text = _lower(explanation_template(Verdict.TAMPERED_SUSPECTED, condition))
        assert not any(p in text for p in CLAIMS_EDIT), text


def test_tampered_stop_points_always_say_do_not_deliver():
    for condition in CONDITIONS_BY_VERDICT[Verdict.TAMPERED_SUSPECTED]:
        assert "đừng giao hàng" in _lower(stop_point(Verdict.TAMPERED_SUSPECTED, condition))
    assert "đừng giao hàng" in _lower(stop_point(Verdict.TAMPERED_SUSPECTED))


def test_received_stop_points_never_say_do_not_deliver():
    for condition in CONDITIONS_BY_VERDICT[Verdict.RECEIVED]:
        assert "đừng giao hàng" not in _lower(stop_point(Verdict.RECEIVED, condition))


def test_pairs_outside_the_verdict_are_rejected():
    with pytest.raises(ValueError):
        explanation_template(Verdict.TAMPERED_SUSPECTED, "no_ledger")
    with pytest.raises(ValueError):
        explanation_template(Verdict.RECEIVED, "retake")
    with pytest.raises(ValueError):
        stop_point(Verdict.NOT_FOUND, "ledger_mismatch")
    with pytest.raises(ValueError):
        explanation_template(Verdict.NOT_FOUND, "other")
    assert set(CONDITIONS) == {c for cs in CONDITIONS_BY_VERDICT.values() for c in cs}
    assert set(EXPLANATIONS) == set(STOP_POINTS) == set(Verdict)


def test_clean_image_variant_only_for_not_found():
    clean = explanation_template(Verdict.NOT_FOUND, "clean_image")
    assert clean != explanation_template(Verdict.NOT_FOUND)
    assert "ảnh" in clean  # says an image alone is not enough, nothing more


# --- template_condition -------------------------------------------------------------------------
def test_not_found_conditions_keep_their_precedence():
    nf = h.evidence(ledger_=h.ledger("not_found", matched_on=()),
                    forensics=h.forensics_ok(), layer_status=LayerStatus(forensics="OK"))
    assert template_condition(nf, Verdict.NOT_FOUND) == "default"
    assert template_condition(nf, Verdict.NOT_FOUND, clean_image=True) == "clean_image"
    no_ledger = h.evidence(ledger_=h.ledger("no_ledger", matched_on=()))
    assert template_condition(no_ledger, Verdict.NOT_FOUND, clean_image=True) == "no_ledger"
    retake = h.evidence(reading_=h.reading(reader_status="OCR_FAILED"), ledger_=h.ledger("unavailable", matched_on=()))
    assert template_condition(retake, Verdict.NOT_FOUND) == "retake"
    unavailable = h.evidence(ledger_=h.ledger("unavailable", matched_on=()))
    assert template_condition(unavailable, Verdict.NOT_FOUND) == "ledger_unavailable"
    assert stop_point_for(retake, Verdict.NOT_FOUND) == stop_point(Verdict.NOT_FOUND, "retake")


def test_received_and_tampered_conditions():
    assert template_condition(h.evidence(), Verdict.RECEIVED) == "default"
    no_txn = h.evidence(reading_=h.reading(unreadable=("txn_id",)))
    assert template_condition(no_txn, Verdict.RECEIVED) == "no_txn"
    mismatch = h.evidence(ledger_=h.ledger("mismatch", mismatched=("amount_vnd",), matched_on=()))
    assert template_condition(mismatch, Verdict.TAMPERED_SUSPECTED) == "ledger_mismatch"
    for status in ("not_found", "no_ledger", "unavailable", "ambiguous"):
        ev = h.evidence(ledger_=h.ledger(status, matched_on=()))
        assert template_condition(ev, Verdict.TAMPERED_SUSPECTED, clean_image=True) == "signals"


# --- the three cases of review 29/11 through build_check_result --------------------------------
class HighRisk:
    """Stub model: high risk from layout or content signals."""

    model_version = "stub"

    def score(self, vector):
        return 0.95

    def entry(self, regime, forensics_available):
        return ThresholdEntry(0.6, 0.4)


def _result(evidence, model=None):
    return build_check_result(
        evidence, check_id="chk_20261129_0001", created_at="a", expires_at="b",
        forensics_state="SKIPPED", demo=False, timings_ms=build_timings(), model=model,
    )


SIGNALS = EXPLANATIONS[Verdict.TAMPERED_SUSPECTED]["signals"]
MISMATCH = EXPLANATIONS[Verdict.TAMPERED_SUSPECTED]["ledger_mismatch"]


def test_case_a_no_ledger_with_layout_signal():
    ev = h.evidence(ledger_=h.ledger("no_ledger", matched_on=()),
                    consistency_=h.consistency(violations=0, layout_distance=0.12),
                    layer_status=LayerStatus(ledger="SKIPPED_NO_SELLER", forensics="SKIPPED_NOT_DEPLOYED"))
    r = _result(ev)
    assert r["verdict"] == "TAMPERED_SUSPECTED"
    assert r["explanation_vi"] == SIGNALS
    assert "chưa liên kết sổ" not in _lower(r["explanation_vi"])
    assert "đừng giao hàng" in _lower(r["stop_point"])


def test_case_b_ledger_without_any_row_and_many_violations():
    ev = h.evidence(ledger_=h.ledger("not_found", matched_on=()),
                    consistency_=h.consistency(violations=6),
                    layer_status=LayerStatus(forensics="SKIPPED_NOT_DEPLOYED"))
    r = _result(ev)
    assert r["verdict"] == "TAMPERED_SUSPECTED"
    assert r["explanation_vi"] == SIGNALS
    assert "khác với" not in _lower(r["explanation_vi"])  # there is no ledger row to differ from
    assert "đừng giao hàng" in _lower(r["stop_point"])


def test_case_c_reader_failure_with_ledger_mismatch():
    ev = h.evidence(reading_=h.reading(reader_status="OCR_FAILED"),
                    ledger_=h.ledger("mismatch", mismatched=("amount_vnd",), matched_on=("txn_id",)),
                    layer_status=LayerStatus(forensics="SKIPPED_NOT_DEPLOYED"))
    r = _result(ev)
    assert r["verdict"] == "TAMPERED_SUSPECTED"
    assert r["explanation_vi"] == MISMATCH
    assert "chưa đọc được" not in _lower(r["explanation_vi"])
    assert "đừng giao hàng" in _lower(r["stop_point"])


def test_model_high_risk_on_not_found_ledger_uses_the_signals_text():
    ev = h.evidence(ledger_=h.ledger("not_found", matched_on=()), forensics=h.forensics_ok(),
                    layer_status=LayerStatus(forensics="OK"))
    r = _result(ev, model=HighRisk())
    assert r["verdict"] == "TAMPERED_SUSPECTED" and r["explanation_vi"] == SIGNALS


# --- property: verdict and texts never contradict ---------------------------------------------
# Feature: fusion-and-ui, review 29/11: no contradicting (verdict, explanation_vi) pair
@settings(max_examples=300)
@given(evidence_sets())
def test_property_no_contradicting_verdict_and_explanation(evidence):
    r = _result(evidence)
    verdict = Verdict(r["verdict"])
    allowed = {explanation_template(verdict, c) for c in CONDITIONS_BY_VERDICT[verdict]}
    assert r["explanation_vi"] in allowed
    text = _lower(r["explanation_vi"])
    assert not any(p in text for p in CONTRADICT[verdict.value]), (verdict, text)
    stop = _lower(r["stop_point"])
    if verdict is Verdict.TAMPERED_SUSPECTED:
        assert "đừng giao hàng" in stop
    if verdict is Verdict.RECEIVED:
        assert "đừng giao hàng" not in stop
    assert r["stop_point"] in {stop_point(verdict, c) for c in CONDITIONS_BY_VERDICT[verdict]}


def test_skipped_not_deployed_text_stays_neutral():
    ev = h.evidence(ledger_=h.ledger("not_found", matched_on=()), forensics=fr.build_skipped_result(),
                    layer_status=LayerStatus(forensics="SKIPPED_NOT_DEPLOYED"))
    text = explanation_template(Verdict.NOT_FOUND, template_condition(ev, Verdict.NOT_FOUND))
    assert not contains_forbidden_term(text)


def test_txn_reuse_warning_text():
    from soibill.fusion.templates import txn_reuse_warning

    same_day = txn_reuse_warning("2026-11-28T09:05:00+07:00", "2026-11-28T15:00:00+07:00")
    assert same_day == "Mã giao dịch này đã được soi lúc 09:05. Nếu đây là đơn khác, đừng giao hàng."
    utc = txn_reuse_warning("2026-11-28T02:05:00+00:00", "2026-11-28T15:00:00+07:00")
    assert "lúc 09:05." in utc
    other_day = txn_reuse_warning("2026-11-27T23:10:00+07:00", "2026-11-28T08:00:00+07:00")
    assert "lúc 23:10 ngày 27/11." in other_day
    unknown = txn_reuse_warning(None, "2026-11-28T08:00:00+07:00")
    assert unknown == "Mã giao dịch này đã được soi trước đó. Nếu đây là đơn khác, đừng giao hàng."
    for text in (same_day, other_day, unknown):
        assert not contains_forbidden_term(text)
