from soibill.ledger.evaluation import performance as perf


def _records(handler, total, warm_per_bill=5, cold=5, bills=20):
    recs = [{"handler": handler, "bill_id": "w", "timings_ms": {"total": 999}, "cold_start": False, "warmup": True}]
    for b in range(bills):
        for _ in range(warm_per_bill):
            recs.append({"handler": handler, "bill_id": f"b{b}", "timings_ms": {"total": total}, "cold_start": False})
    for _ in range(cold):
        recs.append({"handler": handler, "bill_id": "b0", "timings_ms": {"total": 2000}, "cold_start": True})
    return recs


def test_nearest_rank_percentiles():
    assert perf.p50_nearest_rank(range(1, 101)) == 50
    assert perf.p95_nearest_rank(range(1, 101)) == 95
    assert perf.p95_nearest_rank([]) is None


def test_groups_separate_and_warmup_excluded():
    rep = perf.build_report(_records("ledger", 50) + _records("consistency", 20))
    led = rep["handlers"]["ledger"]
    assert led["warm"]["runs"] == 100 and led["cold"]["runs"] == 5
    assert led["warm"]["p95_total_ms"] == 50 and led["cold"]["p50_total_ms"] == 2000
    assert led["protocol"]["pass"] and led["p95_warm_within_limit"]


def test_miss_is_negative_result_with_limit_unchanged():
    rep = perf.build_report(_records("ledger", 350) + _records("consistency", 20))
    assert rep["handlers"]["ledger"]["limit_ms"] == 300
    assert any(n["check"] == "ledger_p95_warm_ms" and n["value"] == 350 for n in rep["negative_results"])


def test_short_protocol_fails():
    rep = perf.build_report(_records("ledger", 10, warm_per_bill=4, cold=3) + _records("consistency", 10))
    assert not rep["handlers"]["ledger"]["protocol"]["pass"]
    assert any(n["check"] == "ledger_protocol" for n in rep["negative_results"])


def test_cost_from_measured_usage():
    usage = {"invocations": 1_000_000, "billed_duration_ms": 1_000_000 * 100, "memory_mb": 512}
    cost = perf.build_cost_report(
        {"ledger": usage, "consistency": usage},
        {"read_units": 2_000_000, "write_units": 1_000_000, "storage_gb_months": 0.0},
    )
    # per function: 0.20 + 0.5 GB * 100000 s * 0.0000166667 = 1.033335; table: 0.25 + 0.625
    assert abs(cost["total_usd"] - (2 * 1.033335 + 0.875)) < 1e-4
    assert not cost["pass"] and cost["total_usd_2dp"] == 2.94
    rep = perf.build_report(
        _records("ledger", 10) + _records("consistency", 10),
        {"ledger": usage, "consistency": usage},
        {"read_units": 0, "write_units": 0},
    )
    assert any(n["check"] == "cost_usd" for n in rep["negative_results"])
    assert "Negative results" in perf.to_markdown(rep)
