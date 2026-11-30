"""Unit tests: CheckResult building and serialization (task 1.2)."""
from __future__ import annotations

import copy

import pytest
from hypothesis import find, given
from hypothesis import strategies as st

from soibill.forensics import result as fr
from soibill.fusion.result import (
    FIELD_NAMES,
    SAFE_DEFAULT_EXPLANATION_VI,
    SAFE_DEFAULT_STOP_POINT_VI,
    TOP_KEYS,
    assemble_check_result,
    build_safe_default_check_result,
    build_timings,
    contains_forbidden_term,
    deserialize_check_result,
    serialize_check_result,
    validate_check_result,
)
from soibill.fusion.types import (
    FORENSICS_STATES,
    LayerStatus,
    Verdict,
)

from .strategies import evidence_sets, forensics_results

_EVIDENCE = find(evidence_sets(), lambda e: True)
_OK_FORENSICS = find(forensics_results(), lambda f: f["forensics_status"] == "OK")


def _assemble(evidence, *, verdict="NOT_FOUND", state="DONE", demo=False, risk=0.1234,
              flags=("B_FLAG", "A_FLAG", "A_FLAG")):
    return assemble_check_result(
        check_id="chk_20261128_0001",
        created_at="2026-11-28T10:00:00+07:00",
        expires_at="2026-12-05T10:00:00+07:00",
        verdict=verdict,
        risk=risk,
        risk_raw=risk,
        risk_level=None if risk is None else "low",
        risk_source="rules_only",
        risk_calibrated=False,
        reduced_confidence=True,
        flags=flags,
        bill_reading=evidence.bill_reading,
        ledger_result=evidence.ledger,
        consistency_result=evidence.consistency,
        forensics_result=evidence.forensics,
        layer_status=evidence.layer_status,
        hard_rules_applied=[],
        explanation_vi=SAFE_DEFAULT_EXPLANATION_VI,
        explanation_source="template",
        stop_point=SAFE_DEFAULT_STOP_POINT_VI,
        model_version=None,
        demo=demo,
        forensics_state=state,
        timings_ms=build_timings(reader=5, total=9),
    )


@given(evidence_sets(), st.sampled_from(FORENSICS_STATES), st.sampled_from([v.value for v in Verdict]),
       st.booleans())
def test_assembled_result_has_fixed_shape_and_round_trips(evidence, state, verdict, demo):
    result = _assemble(evidence, verdict=verdict, state=state, demo=demo)
    # 24 keys of requirement 11.1 plus `cached` (docs/DECISIONS.md).
    assert tuple(result) == TOP_KEYS and len(TOP_KEYS) == 25 and TOP_KEYS[-1] == "cached"
    assert result["cached"] is False
    assert [f["name"] for f in result["fields"]] == list(FIELD_NAMES)
    assert len(result["consistency"]) == 11
    assert result["flags"] == ["A_FLAG", "B_FLAG"]
    assert result["demo"] is demo
    assert result["ledger"]["matched_count"] == len(result["ledger"]["matched_on"])
    assert deserialize_check_result(serialize_check_result(result)) == result
    if state == "PENDING":
        f = result["forensics"]
        assert f["image_score"] is None and f["heatmap_key"] is None
        assert f["heatmap_url"] is None and f["highlight"] is None


@given(evidence_sets())
def test_ledger_and_field_rules(evidence):
    result = _assemble(evidence)
    receiver = result["fields"][4]
    assert receiver["name"] == "receiver_name"
    assert receiver["ledger_value"] is None and receiver["ledger_check"] == "not_compared"
    assert result["fields"][3]["forensic_score"] is None
    compared = sum(1 for f in evidence.ledger["fields"] if f["ledger_check"] != "not_compared")
    assert result["ledger"]["compared_count"] == compared


def test_null_risk_and_demo_values():
    evidence = _EVIDENCE
    result = _assemble(evidence, risk=None)
    assert result["risk"] is None and result["risk_level"] is None
    assert _assemble(evidence, demo=True)["demo"] is True
    assert _assemble(evidence, demo=False)["demo"] is False


def test_highlight_picks_largest_forensic_score_or_null():
    evidence = _EVIDENCE
    ok = _OK_FORENSICS
    evidence = type(evidence)(
        bill_reading=evidence.bill_reading, ledger=evidence.ledger,
        consistency=evidence.consistency, forensics=ok, request_time=evidence.request_time,
    )
    result = _assemble(evidence, state="DONE")
    scores = {f["name"]: f["forensic_score"] for f in ok["fields"] if f["name"] != "sender_name"}
    expected = max(scores.values())
    assert result["forensics"]["highlight"]["score"] == expected
    skipped = type(evidence)(
        bill_reading=evidence.bill_reading, ledger=evidence.ledger,
        consistency=evidence.consistency, forensics=fr.build_skipped_result(),
        request_time=evidence.request_time,
        layer_status=LayerStatus(forensics="SKIPPED_NOT_DEPLOYED"),
    )
    res = _assemble(skipped, state="SKIPPED")
    assert res["forensics"]["highlight"] is None
    assert res["forensics"]["status"] == "SKIPPED_NOT_DEPLOYED"
    assert res["pipeline"]["fusion"]["layer_status"]["forensics"] == "SKIPPED_NOT_DEPLOYED"
    assert res["pipeline"]["forensics"]["forensics_status"] == "SKIPPED_NOT_DEPLOYED"


def test_safe_default_result():
    result = build_safe_default_check_result(
        check_id="chk_20261128_0002", created_at="2026-11-28T10:00:00+07:00",
        expires_at="2026-12-05T10:00:00+07:00", demo=True,
    )
    assert tuple(result) == TOP_KEYS
    assert result["verdict"] == "NOT_FOUND" and result["verdict"] != "RECEIVED"
    assert result["risk"] is None and result["risk_level"] is None
    assert result["reduced_confidence"] is True
    assert "FUSION_ERROR" in result["flags"]
    assert result["explanation_source"] == "template"
    assert result["explanation_vi"] == SAFE_DEFAULT_EXPLANATION_VI
    assert result["stop_point"] == SAFE_DEFAULT_STOP_POINT_VI
    assert len(result["fields"]) == 6 and len(result["consistency"]) == 11
    assert deserialize_check_result(serialize_check_result(result)) == result
    pending = build_safe_default_check_result(
        check_id="c", created_at="a", expires_at="b", demo=False, forensics_state="PENDING",
    )
    assert pending["flags"] == ["FUSION_ERROR"]


def test_safe_texts_use_no_accusing_words():
    for text in (SAFE_DEFAULT_EXPLANATION_VI, SAFE_DEFAULT_STOP_POINT_VI):
        assert not contains_forbidden_term(text)
        assert "giả" not in text


def _default():
    return build_safe_default_check_result(
        check_id="c", created_at="a", expires_at="b", demo=False
    )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(extra=1),
        lambda r: r.update(verdict="RECEIVED"),  # label no longer matches
        lambda r: r.update(risk=0.5),  # risk set, risk_level null
        lambda r: r.update(flags=["b", "A"]),
        lambda r: r.update(flags=["B", "A"]),
        lambda r: r.update(forensics_state="WAITING"),
        lambda r: r.update(explanation_vi="Đây là bill giả"),
        lambda r: r.update(stop_point="Có dấu hiệu lừa đảo"),
        lambda r: r.update(explanation_vi="Kết quả RECEIVED"),
        lambda r: r["fields"].reverse(),
        lambda r: r["consistency"].pop(),
        lambda r: r["fields"][4].update(ledger_check="match"),
        lambda r: r["fields"][3].update(forensic_score=0.5),
        lambda r: r["ledger"].update(matched_count=3),
        lambda r: r["forensics"].pop("status"),
        lambda r: r["timings_ms"].update(total=-1),
        lambda r: r["fields"][0].update(seller_id="x"),
    ],
)
def test_validation_rejects_bad_results(mutate):
    bad = copy.deepcopy(_default())
    mutate(bad)
    with pytest.raises(ValueError):
        validate_check_result(bad)


def test_pending_state_requires_null_forensics_values():
    bad = copy.deepcopy(_default())
    bad["forensics_state"] = "PENDING"
    bad["forensics"]["image_score"] = 0.3
    with pytest.raises(ValueError):
        validate_check_result(bad)


def test_build_timings():
    t = build_timings(reader=1, parallel=2, fusion=3, explain=4, store=5, total=1)
    assert list(t) == ["reader", "parallel", "ledger", "consistency", "fusion", "explain", "store", "total"]
    assert t["total"] == 5
    with pytest.raises(ValueError):
        build_timings(reader=-1)
