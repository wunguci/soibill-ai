"""Task 10.5: threshold locking and negative-result recording."""

import json

import pytest

from soibill.ledger.evaluation import calibration as cal
from soibill.ledger.evaluation.protocol import ProtocolError, SplitAccessError


def test_choose_value_prefers_default_then_smallest_then_lowest():
    assert cal.choose_value({60: 0.0, 300: 0.5, 900: 0.0}, 300)["value"] == 300
    assert cal.choose_value({60: 0.0, 300: 2.0, 900: 0.0}, 300)["value"] == 60
    low = cal.choose_value({60: 5.0, 300: 3.0, 900: 3.0}, 300)
    assert low == {"value": 300, "target_reached": False, "rule": "lowest_rate_ties_to_smallest"}


def test_lock_layout_limit_uses_k_plus_one_highest():
    d = [i / 1000 for i in range(200)]  # n=200 -> k=2, third highest is 0.197
    assert cal.lock_layout_limit(d, 200) == 0.1971
    assert cal.lock_layout_limit(d, 50) == round(max(d) + 0.0001, 4)  # k=0
    assert cal.lock_layout_limit([], 10) is None


def test_refuses_test_split():
    with pytest.raises(SplitAccessError):
        cal.calibrate("test")


@pytest.mark.requires_data(
    "data/soibill-vn/generated/labels.csv",
    "data/soibill-vn/ledger-mock/ledger.json",
    "data/splits/val.txt",
)
def test_calibrate_on_validation_ground_truth():
    lock = cal.calibrate("val")
    assert lock["input_source"] == "ground_truth_fields"
    assert lock["locked_on"] == "validation"
    assert lock["group_sizes"]["Group_Genuine"] > 0
    assert lock["false_alarm_at_locked_values"]["rate_percent"] <= 1.0
    assert lock["layout_distance_limit"]["violation_percent"] <= 1.0


def test_write_lock_preserves_keys_and_refuses_after_test_run(tmp_path):
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"bill_reader": {"x": 1}, "ledger_reconcile": {"keep": 2}}), encoding="utf-8")
    cal.write_validation_lock({"values": {"LAYOUT_DISTANCE_LIMIT": 0.1}}, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["bill_reader"] == {"x": 1}
    assert data["ledger_reconcile"]["keep"] == 2
    assert data["ledger_reconcile"]["validation_lock"]["values"]["LAYOUT_DISTANCE_LIMIT"] == 0.1

    run = cal.record_test_run({"Group_Genuine": 3}, results_path=path, run_date="2026-11-27")
    assert run["global_seed"] == "42" and run["group_sizes"] == {"Group_Genuine": 3}
    assert run["date"] == "2026-11-27" and run["figures"]["negative_results"] == []
    with pytest.raises(ProtocolError):
        cal.write_validation_lock({"values": {}}, path)


def test_negative_results_have_value_target_and_short_cause():
    figures = {
        "ledger": {
            "Group_F4_Raised_Amount": {"amount_catch_pct": 90.0, "baseline": {"amount_catch_pct": 0.0}},
            "Group_F3_Perfect": {"match_pct": 0.0, "baseline": {"match_pct": 0.0}},
        },
        "consistency": {"Group_Genuine": {"size": 100, "per_rule": {"font_anomaly": {"percent": 2.0}}}},
    }
    out = cal.negative_results_from_figures(figures, {"Group_F4_Raised_Amount:amount_catch_pct": "x" * 500})
    metrics = {r["metric"]: r for r in out}
    assert set(metrics) == {
        "amount_catch_pct", "match_pct_vs_baseline", "rule_violation_pct:font_anomaly"}
    assert metrics["amount_catch_pct"]["measured"] == 90.0 and metrics["amount_catch_pct"]["target"] == "100.0"
    assert all(len(r["cause"]) <= 300 for r in out)
