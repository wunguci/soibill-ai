import json

import pytest

from soibill.ledger.matcher import COMPARED_FIELDS
from soibill.ledger.result import (
    BANNED_WORDS,
    build_internal_error_result,
    build_invalid_input_result,
    build_unavailable_result,
    check_detail,
    deserialize_reconcile_result,
    serialize_reconcile_result,
)

BUILDERS = [
    (build_invalid_input_result, "not_found", "INVALID_INPUT"),
    (build_unavailable_result, "unavailable", "LEDGER_ERROR"),
    (build_internal_error_result, "unavailable", "LEDGER_ERROR"),
]


@pytest.mark.parametrize("builder,status,reason", BUILDERS)
def test_fixed_shape(builder, status, reason):
    r = builder(total_ms=7)
    assert list(r) == ["ledger", "fields", "timings_ms"]
    assert r["ledger"]["status"] == status
    assert r["ledger"]["reason"] == reason
    assert r["ledger"]["txn_id"] is None
    assert r["ledger"]["matched_on"] == [] and r["ledger"]["mismatched_fields"] == []
    assert r["ledger"]["candidates_count"] == 0
    assert [f["name"] for f in r["fields"]] == list(COMPARED_FIELDS)
    for f in r["fields"]:
        assert f["ledger_check"] == "not_compared"
        assert f["ledger_value"] is None and f["value"] is None
    assert r["timings_ms"] == {"lookup": 0, "match": 0, "total": 7}


@pytest.mark.parametrize("builder,status,reason", BUILDERS)
def test_round_trip_and_wording(builder, status, reason):
    r = builder(total_ms=3)
    text = serialize_reconcile_result(r)
    assert deserialize_reconcile_result(text) == r
    assert list(json.loads(text)["fields"][0]) == list(r["fields"][0])
    detail = r["ledger"]["detail"]
    assert 1 <= len(detail) <= 160
    assert not any(w in detail.lower() for w in BANNED_WORDS)
    keys_and_checks = text.upper().replace("NOT_FOUND", "", 1) if status == "not_found" else text.upper()
    assert "RECEIVED" not in keys_and_checks and "TAMPERED_SUSPECTED" not in keys_and_checks


def test_unavailable_keeps_lookup_time_and_total_covers_it():
    r = build_unavailable_result(lookup_ms=120, total_ms=50)
    assert r["timings_ms"] == {"lookup": 120, "match": 0, "total": 120}


@pytest.mark.parametrize("bad", ["", "x" * 161, "This is a fake bill", "NOT_FOUND here"])
def test_check_detail_rejects(bad):
    with pytest.raises(ValueError):
        check_detail(bad)


def test_deserialize_rejects_wrong_field_order():
    r = build_invalid_input_result()
    r["fields"].reverse()
    with pytest.raises(ValueError):
        serialize_reconcile_result(r)
