import re

import pytest

from soibill.consistency.result import (
    BANNED_WORDS,
    build_internal_error_result,
    build_invalid_input_result,
    check_detail,
    deserialize_consistency_result,
    serialize_consistency_result,
)
from soibill.consistency.rules import RULE_IDS


@pytest.mark.parametrize(
    "builder,prefix",
    [(build_invalid_input_result, "INVALID_INPUT"), (build_internal_error_result, "INTERNAL_ERROR")],
)
def test_fixed_shape_and_round_trip(builder, prefix):
    r = builder(total_ms=4)
    assert list(r) == [
        "brand", "rules", "violations", "violation_count", "layout_distance", "timings_ms",
    ]
    assert r["brand"] == "UNKNOWN"
    assert [x["rule"] for x in r["rules"]] == list(RULE_IDS)
    for x in r["rules"]:
        assert x["applicable"] is False and x["passed"] is None
        assert x["detail"].startswith(prefix)
        assert 1 <= len(x["detail"]) <= 160
        assert not any(w in x["detail"].lower() for w in BANNED_WORDS)
    assert r["violations"] == [] and r["violation_count"] == 0
    assert r["layout_distance"] is None
    assert r["timings_ms"] == {"rules": 0, "total": 4}
    text = serialize_consistency_result(r)
    assert deserialize_consistency_result(text) == r
    assert not re.search(r"RECEIVED|NOT_FOUND|TAMPERED_SUSPECTED", text, re.I)


def test_round_trip_keeps_rule_order_types_and_float():
    r = build_invalid_input_result()
    r["layout_distance"] = 0.012
    r["rules"][0].update(passed=False, applicable=True)
    r["violations"] = [RULE_IDS[0]]
    r["violation_count"] = 1
    assert deserialize_consistency_result(serialize_consistency_result(r)) == r


@pytest.mark.parametrize("bad", ["", "y" * 161, "A forged stamp", "Account 123456 seen"])
def test_check_detail_rejects(bad):
    with pytest.raises(ValueError):
        check_detail(bad)


def test_validation_rejects_inconsistent_violation_count():
    r = build_invalid_input_result()
    r["violation_count"] = 1
    with pytest.raises(ValueError):
        serialize_consistency_result(r)
