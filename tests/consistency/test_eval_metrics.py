from soibill.consistency.evaluation.metrics import compute_metrics, group_for_kind, to_markdown
from soibill.consistency.rules import RULE_IDS


def _result(failed=(), inapplicable=(), distance=None):
    rules = []
    for rid in RULE_IDS:
        if rid in inapplicable:
            rules.append({"rule": rid, "passed": None, "applicable": False, "detail": "x"})
        else:
            rules.append({"rule": rid, "passed": rid not in failed, "applicable": True, "detail": "x"})
    return {
        "rules": rules,
        "violations": list(failed),
        "violation_count": len(failed),
        "layout_distance": distance,
    }


def test_metrics_per_group():
    pairs = [
        ("Group_Genuine", _result()),
        ("Group_Genuine", _result(failed=("txn_id_format", "amount_format"), distance=0.2)),
        ("Group_Genuine", _result(inapplicable=("txn_id_format",), distance=0.1)),
        ("Group_Genuine", _result(failed=("txn_id_format",))),
    ]
    g = compute_metrics(pairs)["groups"]["Group_Genuine"]
    assert g["size"] == 4
    assert g["mean_violation_count"] == 0.75
    assert g["with_violation_percent"] == 50.0
    assert g["per_rule"]["txn_id_format"]["percent"] == 50.0
    assert g["per_rule"]["amount_format"]["percent"] == 25.0
    assert g["mean_layout_distance"] == 0.15
    assert g["layout_distance_n"] == 2


def test_empty_group_is_null_with_size():
    g = compute_metrics([])["groups"]["Group_F3_Perfect"]
    assert g["size"] == 0
    assert g["mean_layout_distance"] is None
    assert g["mean_violation_count"] is None
    assert "n/a" in to_markdown(compute_metrics([]))


def test_kind_mapping():
    assert group_for_kind("f4") == "Group_F4_Raised_Amount"
    assert group_for_kind("other") is None
