from soibill.ledger.evaluation.metrics import compute_metrics, to_markdown


def _r(group, status, base):
    return {"group": group, "status": status, "mismatched_fields": [], "baseline_status": base}


def test_metrics_and_baseline_comparison():
    recs = (
        [_r("Group_F4_Raised_Amount", "mismatch", "match")] * 3
        + [_r("Group_F4_Raised_Amount", "match", "match")]
        + [_r("Group_F3_Perfect", "not_found", "not_found")] * 2
        + [_r("Group_F3_Template_Errors", "mismatch", "not_found"),
           _r("Group_F3_Template_Errors", "match", "not_found")]
        + [_r("Group_Genuine", "match", "match")] * 3
        + [_r("Group_Genuine", "ambiguous", "match")]
    )
    rep = compute_metrics(recs)
    g = rep["groups"]
    f4 = g["Group_F4_Raised_Amount"]
    assert f4["reconciler"]["amount_catch_rate"] == 75.0
    assert f4["baseline"]["amount_catch_rate"] == 0.0
    assert f4["targets"]["amount_catch_rate"]["met"] is False
    assert g["Group_F3_Perfect"]["reconciler"]["distribution"]["not_found"]["count"] == 2
    assert g["Group_F3_Template_Errors"]["reconciler"]["match_percent"] == 50.0
    assert g["Group_F3_Template_Errors"]["targets"]["match_percent"]["met"] is False
    assert g["Group_Genuine"]["reconciler"]["false_alarm_rate"] == 25.0
    assert g["Group_Genuine"]["baseline"]["false_alarm_rate"] == 0.0
    # Perfect: 0.0 vs 0.0 (hòa); Template_Errors: 50.0 vs 0.0; Genuine: 25.0 vs 0.0.
    assert set(rep["not_better_than_baseline"]) == {
        "Group_F3_Perfect", "Group_F3_Template_Errors", "Group_Genuine"}
    assert g["Group_F4_Raised_Amount"]["reconciler_better_than_baseline"] is True
    md = to_markdown(rep)
    assert "NOT better" in md and "Group_Genuine" in md


def test_empty_groups_report_null():
    rep = compute_metrics([])
    g = rep["groups"]["Group_Genuine"]
    assert g["size"] == 0 and g["reconciler"]["false_alarm_rate"] is None
    assert rep["not_better_than_baseline"] == []
    assert "n/a" in to_markdown(rep)
