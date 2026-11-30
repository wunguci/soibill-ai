"""Unit tests: Feature_Builder (task 2.1)."""
from __future__ import annotations

import copy
import math

from hypothesis import given

from soibill.forensics import result as fr
from soibill.fusion.features import FEATURE_NAMES, build, feature_names_match, forensics_available
from soibill.fusion.types import EvidenceSet, LayerStatus

from . import helpers as h
from .strategies import evidence_sets

IDX = {name: i for i, name in enumerate(FEATURE_NAMES)}


def _v(evidence):
    return build(evidence)


def test_names_are_21_in_fixed_order():
    assert len(FEATURE_NAMES) == 21
    assert FEATURE_NAMES[0] == "ledger_is_match" and FEATURE_NAMES[-1] == "reader_read_count"
    assert feature_names_match(list(FEATURE_NAMES))
    assert not feature_names_match(FEATURE_NAMES[:-1])
    assert not feature_names_match(tuple(reversed(FEATURE_NAMES)))
    assert not feature_names_match(None)


def test_ledger_one_hot_and_counts():
    for status in ("match", "not_found", "mismatch", "no_ledger", "ambiguous", "unavailable"):
        vec = _v(h.evidence(ledger_=h.ledger(status))).values
        hot = [vec[i] for i in range(6)]
        assert sum(hot) == 1.0 and hot[IDX["ledger_is_" + status]] == 1.0
    vec = _v(h.evidence(ledger_=h.ledger("mismatch", matched_on=("txn_id",), mismatched=("amount_vnd", "datetime")))).values
    assert vec[IDX["ledger_matched_count"]] == 1.0
    assert vec[IDX["ledger_mismatched_count"]] == 2.0


def test_forensics_available_sets_scores():
    ev = h.evidence(forensics=h.forensics_ok(0.4, 0.2), layer_status=LayerStatus(forensics="OK"))
    assert forensics_available(ev.forensics)
    vec = _v(ev)
    assert vec.flags == ()
    for name in ("score_amount_vnd", "score_datetime", "score_txn_id", "score_receiver"):
        assert vec.values[IDX[name]] == 0.2
    assert vec.values[IDX["image_score"]] == 0.4
    assert vec.values[IDX["matches_phone_screen"]] == 1.0
    assert vec.values[IDX["exif_present"]] == 0.0 and vec.values[IDX["exif_software_present"]] == 0.0
    assert math.isnan(vec.values[IDX["jpeg_recompression_count"]])  # PNG: null stays NaN
    assert vec.values[IDX["reader_read_count"]] == 9.0


def test_receiver_group_score_is_the_larger_available_field():
    forensics = copy.deepcopy(h.forensics_ok())
    for f in forensics["fields"]:
        if f["name"] == "receiver_name":
            f["forensic_score"] = 0.7
        if f["name"] == "receiver_account_last4":
            f["forensic_score"] = None
    vec = _v(h.evidence(forensics=forensics)).values
    assert vec[IDX["score_receiver"]] == 0.7
    for f in forensics["fields"]:
        if f["name"] == "receiver_name":
            f["forensic_score"] = None
    assert math.isnan(_v(h.evidence(forensics=forensics)).values[IDX["score_receiver"]])


def test_forensics_unavailable_gives_nan_scores_and_no_replacement_by_zero():
    for forensics in (fr.build_skipped_result(), fr.build_unavailable_result("LOAD_ERROR"),
                      fr.build_invalid_result()):
        vec = _v(h.evidence(forensics=forensics)).values
        for name in ("score_amount_vnd", "score_datetime", "score_txn_id", "score_receiver",
                     "image_score"):
            assert math.isnan(vec[IDX[name]])


def test_unavailable_with_meta_keeps_image_meta_features():
    forensics = fr.build_unavailable_result("RUNTIME_ERROR", image_meta=h.META)
    vec = _v(h.evidence(forensics=forensics)).values
    assert math.isnan(vec[IDX["image_score"]])
    assert vec[IDX["matches_phone_screen"]] == 1.0 and vec[IDX["exif_present"]] == 0.0


def test_unavailable_even_when_scores_are_present_in_the_source():
    forensics = copy.deepcopy(h.forensics_ok(0.9, 0.9))
    forensics["forensics_status"] = "MODEL_UNAVAILABLE"
    vec = _v(h.evidence(forensics=forensics)).values
    assert math.isnan(vec[IDX["image_score"]]) and math.isnan(vec[IDX["score_txn_id"]])


def test_out_of_range_inputs_are_clipped_or_nan_with_flag():
    forensics = copy.deepcopy(h.forensics_ok(0.9, 0.3))
    forensics["forensics"]["image_score"] = 1.7  # injected past the builder, which would reject it
    ev = h.evidence(
        forensics=forensics,
        consistency_=h.consistency(violations=2, layout_distance=-0.5),
        layer_status=LayerStatus(forensics="OK"),
    )
    vec = _v(ev)
    assert vec.values[IDX["image_score"]] == 1.0
    assert vec.values[IDX["layout_distance"]] == 0.0
    assert vec.flags == ("EVIDENCE_OUT_OF_RANGE",)
    inf = h.consistency(violations=0, layout_distance=float("inf"))
    vec = _v(h.evidence(consistency_=inf))
    assert math.isnan(vec.values[IDX["layout_distance"]]) and vec.flags == ("EVIDENCE_OUT_OF_RANGE",)


def test_nan_input_stays_nan_without_flag():
    vec = _v(h.evidence(consistency_=h.consistency(layout_distance=float("nan"))))
    assert math.isnan(vec.values[IDX["layout_distance"]])
    assert vec.flags == ()


def test_null_layout_distance_is_nan():
    vec = _v(h.evidence(consistency_=h.consistency(layout_distance=None)))
    assert math.isnan(vec.values[IDX["layout_distance"]])


def test_free_text_does_not_change_the_vector():
    base = h.evidence()
    changed = copy.deepcopy(base.bill_reading)
    for key in ("message", "status_text", "app_name", "sender_name", "receiver_name"):
        changed["fields"][key]["value"] = "other text 12345"
    other = EvidenceSet(
        bill_reading=changed, ledger=base.ledger, consistency=base.consistency,
        forensics=base.forensics, request_time=base.request_time, layer_status=base.layer_status,
    )
    a, b = build(base).values, build(other).values
    assert all((x == y) or (math.isnan(x) and math.isnan(y)) for x, y in zip(a, b))


def test_unreadable_fields_lower_read_count():
    ev = h.evidence(reading_=h.reading(unreadable=("txn_id", "message")))
    assert build(ev).values[IDX["reader_read_count"]] == 7.0


def test_garbage_input_never_raises():
    bad = EvidenceSet(bill_reading=None, ledger="x", consistency=[], forensics=5, request_time="")  # type: ignore[arg-type]
    vec = build(bad)
    assert len(vec.values) == 21
    assert not any(math.isinf(v) for v in vec.values)


@given(evidence_sets())
def test_always_21_finite_or_nan(evidence):
    vec = build(evidence)
    assert len(vec.values) == 21
    assert not any(math.isinf(v) for v in vec.values)
    again = build(evidence)
    assert all((x == y) or (math.isnan(x) and math.isnan(y)) for x, y in zip(vec.values, again.values))
