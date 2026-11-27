"""Latency and cost report for the ledger and consistency handlers (Req 14.1, 14.2, 14.4, 14.5, 14.7, 14.8, 15.13).

Pure functions over run records. Each record is a dict:
    {"handler": "ledger" | "consistency", "bill_id": str,
     "timings_ms": {"total": int, ...}, "cold_start": bool, "warmup": bool (optional)}

Warm and cold groups are disjoint and reported separately with p50 and p95 of
``timings_ms.total``. Limits are fixed. A miss is reported as a negative result,
never by changing a limit or the request set.

Cost is computed only from measured usage passed in by the caller (invocations,
billed duration, DynamoDB request units, stored bytes). Nothing is estimated here.
The free tier is not applied, so the figure is an upper bound.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

HANDLERS = ("ledger", "consistency")

# Limits on timings_ms.total (ms), Req 14.1 and 14.2.
LIMITS_MS = {"ledger": 300, "consistency": 100}

# Protocol minimums, Req 14.1 and 15.13.
MIN_WARM_RUNS = 100
MIN_RUNS_PER_BILL = 5
REGRESSION_SET_SIZE = 20
MIN_WARMUP_EXCLUDED = 1
MIN_COLD_STARTS = 5

# Cost cap for Ledger_Table + both functions, Req 14.7.
MAX_COST_USD = 1.00

# Default prices, US East (N. Virginia), on-demand, USD. Checked by web search on 2026-08:
#  - Lambda x86: 0.20 per 1M requests, 0.0000166667 per GB-second.
#    Source: https://aws.amazon.com/lambda/pricing (also cloudzero.com/blog/lambda-pricing, usage.ai/blogs/aws/lambda-pricing).
#  - DynamoDB Standard on-demand: 0.625 per 1M write request units, 0.125 per 1M read
#    request units, 0.25 per GB-month storage.
#    Source: https://aws.amazon.com/dynamodb/pricing/on-demand/ (also dynobase.dev/dynamodb-pricing-calculator).
PRICE_LAMBDA_PER_GB_SECOND = 0.0000166667
PRICE_LAMBDA_PER_REQUEST = 0.20 / 1_000_000
PRICE_DDB_PER_WRITE_UNIT = 0.625 / 1_000_000
PRICE_DDB_PER_READ_UNIT = 0.125 / 1_000_000
PRICE_DDB_PER_GB_MONTH = 0.25


def percentile_nearest_rank(values: Iterable[float], q: float) -> float | None:
    """Value at 1-based rank ceil(q * n) of the sorted values; None when empty."""
    xs = sorted(values)
    if not xs:
        return None
    return xs[max(math.ceil(q * len(xs)), 1) - 1]


def p50_nearest_rank(values: Iterable[float]) -> float | None:
    return percentile_nearest_rank(values, 0.50)


def p95_nearest_rank(values: Iterable[float]) -> float | None:
    return percentile_nearest_rank(values, 0.95)


def lambda_cost_usd(
    invocations: int,
    billed_duration_ms: float,
    memory_mb: int,
    price_per_gb_second: float = PRICE_LAMBDA_PER_GB_SECOND,
    price_per_request: float = PRICE_LAMBDA_PER_REQUEST,
) -> float:
    """Cost of one function: requests plus GB-seconds (memory_mb / 1024 * billed seconds)."""
    gb_seconds = (memory_mb / 1024.0) * (billed_duration_ms / 1000.0)
    return invocations * price_per_request + gb_seconds * price_per_gb_second


def dynamodb_cost_usd(
    read_units: float,
    write_units: float,
    storage_gb_months: float = 0.0,
    price_per_read_unit: float = PRICE_DDB_PER_READ_UNIT,
    price_per_write_unit: float = PRICE_DDB_PER_WRITE_UNIT,
    price_per_gb_month: float = PRICE_DDB_PER_GB_MONTH,
) -> float:
    return read_units * price_per_read_unit + write_units * price_per_write_unit + storage_gb_months * price_per_gb_month


def build_cost_report(
    functions: Mapping[str, Mapping[str, float]],
    dynamodb: Mapping[str, float],
    prices: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Cost of the Ledger_Table plus both functions against MAX_COST_USD (Req 14.7).

    ``functions``: {"ledger": {"invocations", "billed_duration_ms", "memory_mb"}, "consistency": {...}}
    ``dynamodb``: {"read_units", "write_units", "storage_gb_months"} measured over the project period.
    ``prices``: optional overrides for the PRICE_* defaults (keys: lambda_per_gb_second,
    lambda_per_request, ddb_per_read_unit, ddb_per_write_unit, ddb_per_gb_month).
    """
    p = {
        "lambda_per_gb_second": PRICE_LAMBDA_PER_GB_SECOND,
        "lambda_per_request": PRICE_LAMBDA_PER_REQUEST,
        "ddb_per_read_unit": PRICE_DDB_PER_READ_UNIT,
        "ddb_per_write_unit": PRICE_DDB_PER_WRITE_UNIT,
        "ddb_per_gb_month": PRICE_DDB_PER_GB_MONTH,
        **(prices or {}),
    }
    per_function = {
        name: lambda_cost_usd(
            int(u["invocations"]),
            u["billed_duration_ms"],
            int(u["memory_mb"]),
            p["lambda_per_gb_second"],
            p["lambda_per_request"],
        )
        for name, u in functions.items()
    }
    table = dynamodb_cost_usd(
        dynamodb.get("read_units", 0.0),
        dynamodb.get("write_units", 0.0),
        dynamodb.get("storage_gb_months", 0.0),
        p["ddb_per_read_unit"],
        p["ddb_per_write_unit"],
        p["ddb_per_gb_month"],
    )
    total = sum(per_function.values()) + table
    return {
        "prices_usd": p,
        "functions_usd": per_function,
        "table_usd": table,
        "total_usd": total,
        "total_usd_2dp": round(total, 2),
        "limit_usd": MAX_COST_USD,
        "pass": total <= MAX_COST_USD,
    }


def _group_stats(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    totals = [r["timings_ms"]["total"] for r in records]
    return {
        "runs": len(totals),
        "p50_total_ms": p50_nearest_rank(totals),
        "p95_total_ms": p95_nearest_rank(totals),
        "max_total_ms": max(totals) if totals else None,
    }


def _handler_report(handler: str, records: list[Mapping[str, Any]]) -> dict[str, Any]:
    warmup = [r for r in records if r.get("warmup")]
    measured = [r for r in records if not r.get("warmup")]
    cold = [r for r in measured if r.get("cold_start")]
    warm = [r for r in measured if not r.get("cold_start")]  # disjoint from cold by construction

    per_bill: dict[Any, int] = {}
    for r in warm:
        per_bill[r.get("bill_id")] = per_bill.get(r.get("bill_id"), 0) + 1
    min_per_bill = min(per_bill.values()) if per_bill else 0

    warm_protocol = (
        len(warm) >= MIN_WARM_RUNS
        and len(warmup) >= MIN_WARMUP_EXCLUDED
        and len(per_bill) >= REGRESSION_SET_SIZE
        and min_per_bill >= MIN_RUNS_PER_BILL
    )
    cold_protocol = len(cold) >= MIN_COLD_STARTS

    warm_stats = _group_stats(warm)
    cold_stats = _group_stats(cold)
    limit = LIMITS_MS[handler]
    p95 = warm_stats["p95_total_ms"]
    return {
        "limit_ms": limit,
        "warm": warm_stats,
        "cold": cold_stats,
        "protocol": {
            "target": (
                f">= {MIN_WARM_RUNS} warm runs over {REGRESSION_SET_SIZE} bills, each >= {MIN_RUNS_PER_BILL} times, "
                f">= {MIN_WARMUP_EXCLUDED} excluded warm-up, and >= {MIN_COLD_STARTS} cold starts"
            ),
            "warm_runs": len(warm),
            "bills": len(per_bill),
            "min_runs_per_bill": min_per_bill,
            "warmup_excluded": len(warmup),
            "cold_starts": len(cold),
            "warm_pass": warm_protocol,
            "cold_pass": cold_protocol,
            "pass": warm_protocol and cold_protocol,
        },
        # The limit applies to the warm group (Req 14.1, 14.2). The cold group is reported next to it.
        "p95_warm_within_limit": warm_protocol and p95 is not None and p95 <= limit,
    }


def build_report(
    records: list[Mapping[str, Any]],
    functions: Mapping[str, Mapping[str, float]] | None = None,
    dynamodb: Mapping[str, float] | None = None,
    prices: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Build the report. Records flagged ``warmup`` are excluded from all statistics.

    Cost is included only when both ``functions`` and ``dynamodb`` usage are supplied.
    """
    handlers = {h: _handler_report(h, [r for r in records if r.get("handler") == h]) for h in HANDLERS}
    cost = build_cost_report(functions, dynamodb, prices) if functions is not None and dynamodb is not None else None

    negative: list[dict[str, Any]] = []
    for h, rep in handlers.items():
        if not rep["protocol"]["pass"]:
            negative.append({"check": f"{h}_protocol", "value": rep["protocol"], "target": rep["protocol"]["target"]})
        elif not rep["p95_warm_within_limit"]:
            negative.append(
                {"check": f"{h}_p95_warm_ms", "value": rep["warm"]["p95_total_ms"], "target": f"<= {rep['limit_ms']}"}
            )
    if cost is None:
        negative.append({"check": "cost_usd", "value": None, "target": f"<= {MAX_COST_USD:.2f}", "note": "no usage supplied"})
    elif not cost["pass"]:
        negative.append({"check": "cost_usd", "value": cost["total_usd_2dp"], "target": f"<= {MAX_COST_USD:.2f}"})

    return {
        "handlers": handlers,
        "cost": cost,
        "negative_results": negative,
        "all_pass": not negative,
    }


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def to_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Latency and cost report (ledger-reconcile)",
        "",
        "| Handler | Group | Runs | p50 total (ms) | p95 total (ms) | Limit (ms) |",
        "|---|---|---|---|---|---|",
    ]
    for h, rep in report["handlers"].items():
        for g in ("warm", "cold"):
            s = rep[g]
            limit = rep["limit_ms"] if g == "warm" else "n/a"
            lines.append(f"| {h} | {g} | {s['runs']} | {_fmt(s['p50_total_ms'])} | {_fmt(s['p95_total_ms'])} | {limit} |")
    lines += ["", "| Handler | Protocol | Result |", "|---|---|---|"]
    for h, rep in report["handlers"].items():
        pr = rep["protocol"]
        detail = (
            f"{pr['warm_runs']} warm over {pr['bills']} bills (min {pr['min_runs_per_bill']} each), "
            f"{pr['warmup_excluded']} warm-up, {pr['cold_starts']} cold"
        )
        lines.append(f"| {h} | {detail} | {'PASS' if pr['pass'] else 'FAIL'} |")
    lines.append("")
    c = report["cost"]
    if c is None:
        lines.append("Cost: no usage supplied.")
    else:
        lines.append(
            f"Cost (table + both functions): {c['total_usd_2dp']:.2f} USD against {c['limit_usd']:.2f} USD, "
            f"{'PASS' if c['pass'] else 'FAIL'}. Free tier not applied."
        )
    lines.append("")
    if report["negative_results"]:
        names = ", ".join(n["check"] for n in report["negative_results"])
        lines.append(f"Negative results (limits and request set unchanged): {names}.")
    else:
        lines.append("All targets met.")
    return "\n".join(lines) + "\n"
