"""Unit tests: templates and stop points (task 5.2)."""
from __future__ import annotations

import unicodedata

import pytest

from soibill.forensics import result as fr
from soibill.fusion.result import contains_forbidden_term
from soibill.fusion.templates import (
    CONDITIONS,
    explanation_template,
    stop_point,
    stop_point_for,
    template_condition,
)
from soibill.fusion.types import LayerStatus, Verdict

from . import helpers as h

# Phrases that would contradict a verdict, from requirement 9.3 (the verifier will own the single
# list in `verifier.py` later; this copy is only for the test).
CONTRADICT = {
    "RECEIVED": ("chưa thấy tiền", "đừng giao hàng", "chưa nhận được tiền"),
    "NOT_FOUND": ("đã nhận tiền", "tiền đã về", "ảnh có dấu hiệu sửa", "ảnh đã bị sửa"),
    "TAMPERED_SUSPECTED": ("đã nhận tiền", "tiền đã về"),
}
# Wording that would say or imply the image is fine.
IMPLIES_CLEAN = ("nguyên bản", "chưa bị sửa", "không bị sửa", "hợp lệ", "đã xác minh",
                 "xác thực", "ảnh thật", "bill thật", "ảnh sạch", "genuine", "verified", "unedited")


def _all_texts():
    for verdict in Verdict:
        for condition in CONDITIONS:
            yield verdict, condition, explanation_template(verdict, condition)
    for verdict in Verdict:
        for combo in ({}, {"retake": True}, {"ledger_unavailable": True}, {"no_ledger": True}):
            yield verdict, "stop", stop_point(verdict, **combo)


def test_every_text_is_present_vietnamese_and_neutral():
    for verdict, condition, text in _all_texts():
        assert text and text == unicodedata.normalize("NFC", text), (verdict, condition)
        assert not contains_forbidden_term(text), text
        lowered = text.lower()
        assert not any(p in lowered for p in IMPLIES_CLEAN), text
        assert text.endswith("."), text


def test_verdict_defaults_do_not_contradict_the_verdict():
    for verdict in Verdict:
        for text in (explanation_template(verdict), stop_point(verdict)):
            lowered = text.lower()
            assert not any(p in lowered for p in CONTRADICT[verdict.value]), text


def test_condition_texts_do_not_contradict_not_found_or_tampered():
    for condition in ("no_ledger", "retake", "ledger_unavailable", "clean_image"):
        for verdict in (Verdict.NOT_FOUND, Verdict.TAMPERED_SUSPECTED):
            lowered = explanation_template(verdict, condition).lower()
            assert not any(p in lowered for p in CONTRADICT[verdict.value]), lowered
    for kw in ({"retake": True}, {"ledger_unavailable": True}, {"no_ledger": True}):
        lowered = stop_point(Verdict.NOT_FOUND, **kw).lower()
        assert not any(p in lowered for p in CONTRADICT["NOT_FOUND"])


def test_clean_image_variant_only_for_not_found():
    clean = explanation_template(Verdict.NOT_FOUND, "clean_image")
    assert clean != explanation_template(Verdict.NOT_FOUND)
    assert explanation_template(Verdict.TAMPERED_SUSPECTED, "clean_image") == \
        explanation_template(Verdict.TAMPERED_SUSPECTED)
    assert "ảnh" in clean  # says an image alone is not enough, nothing more


def test_unknown_condition_is_rejected():
    with pytest.raises(ValueError):
        explanation_template(Verdict.NOT_FOUND, "other")


def test_stop_point_precedence():
    both = stop_point(Verdict.NOT_FOUND, retake=True, ledger_unavailable=True, no_ledger=True)
    assert both == stop_point(Verdict.NOT_FOUND, retake=True)
    assert stop_point(Verdict.NOT_FOUND, ledger_unavailable=True, no_ledger=True) == \
        stop_point(Verdict.NOT_FOUND, ledger_unavailable=True)
    assert stop_point(Verdict.NOT_FOUND, no_ledger=True) != stop_point(Verdict.NOT_FOUND)


def test_stop_point_for_evidence():
    retake = h.evidence(reading_=h.reading(reader_status="OCR_EMPTY"),
                        ledger_=h.ledger("no_ledger", matched_on=()))
    assert stop_point_for(retake, Verdict.NOT_FOUND) == stop_point(Verdict.NOT_FOUND, retake=True)
    no_ledger = h.evidence(ledger_=h.ledger("no_ledger", matched_on=()))
    assert stop_point_for(no_ledger, Verdict.NOT_FOUND) == stop_point(Verdict.NOT_FOUND, no_ledger=True)
    unavailable = h.evidence(ledger_=h.ledger("unavailable", matched_on=()))
    assert stop_point_for(unavailable, Verdict.TAMPERED_SUSPECTED) == \
        stop_point(Verdict.NOT_FOUND, ledger_unavailable=True)
    assert stop_point_for(h.evidence(), Verdict.RECEIVED) == stop_point(Verdict.RECEIVED)


def test_template_condition():
    nf = h.evidence(ledger_=h.ledger("not_found", matched_on=()),
                    forensics=h.forensics_ok(), layer_status=LayerStatus(forensics="OK"))
    assert template_condition(nf, Verdict.NOT_FOUND) == "default"
    assert template_condition(nf, Verdict.NOT_FOUND, clean_image=True) == "clean_image"
    assert template_condition(nf, Verdict.TAMPERED_SUSPECTED, clean_image=True) == "default"
    assert template_condition(h.evidence(ledger_=h.ledger("no_ledger", matched_on=())),
                              Verdict.NOT_FOUND, clean_image=True) == "no_ledger"
    assert template_condition(h.evidence(reading_=h.reading(reader_status="OCR_FAILED")),
                              Verdict.NOT_FOUND) == "retake"
    assert template_condition(h.evidence(ledger_=h.ledger("unavailable", matched_on=())),
                              Verdict.NOT_FOUND) == "ledger_unavailable"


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
