"""Performance and cost report for the bill reader (Req 11.1, 11.3, 11.4).

Pure functions over a list of run records. Each record is a dict:
    {"timings_ms": {"total": int, ...}, "cold_start": bool,
     "input_tokens": int, "output_tokens": int, "warmup": bool (optional)}

Targets are fixed. A miss is reported as a negative result, never by changing a target.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

# Haiku 4.5 on-demand Bedrock price, USD per 1M tokens: 1.00 input, 5.00 output.
# Source: usage.ai/ai/claude-haiku-4-5 and metatext.io Bedrock listing, which
# match Anthropic's published rate; checked by web search on 2026-08.
PRICE_INPUT_PER_MTOK = 1.00
PRICE_OUTPUT_PER_MTOK = 5.00

P95_TARGET_MS = 2500
MIN_WARM_RUNS = 20
MIN_WARMUP_EXCLUDED = 1
INPUT_TOKENS_RANGE = (2700, 3300)
OUTPUT_TOKENS_RANGE = (360, 440)
MAX_COST_USD = 0.0055


def p95_nearest_rank(values: Iterable[float]) -> float | None:
    """p95 by nearest rank: the value at 1-based rank ceil(0.95 * n)."""
    xs = sorted(values)
    if not xs:
        return None
    return xs[max(math.ceil(0.95 * len(xs)), 1) - 1]


def cost_usd(
    input_tokens: float,
    output_tokens: float,
    price_in_per_mtok: float = PRICE_INPUT_PER_MTOK,
    price_out_per_mtok: float = PRICE_OUTPUT_PER_MTOK,
) -> float:
    return (input_tokens * price_in_per_mtok + output_tokens * price_out_per_mtok) / 1_000_000


def _group_stats(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    totals = [r["timings_ms"]["total"] for r in records]
    return {
        "runs": len(totals),
        "p95_total_ms": p95_nearest_rank(totals),
        "max_total_ms": max(totals) if totals else None,
    }


def build_report(
    records: list[Mapping[str, Any]],
    price_in_per_mtok: float = PRICE_INPUT_PER_MTOK,
    price_out_per_mtok: float = PRICE_OUTPUT_PER_MTOK,
) -> dict[str, Any]:
    """Build the report. Records flagged ``warmup`` are excluded from all statistics."""
    warmup = [r for r in records if r.get("warmup")]
    measured = [r for r in records if not r.get("warmup")]
    warm = [r for r in measured if not r.get("cold_start")]
    cold = [r for r in measured if r.get("cold_start")]

    warm_stats = _group_stats(warm)
    cold_stats = _group_stats(cold)

    tokened = [r for r in measured if r.get("input_tokens") is not None and r.get("output_tokens") is not None]
    n = len(tokened)
    avg_in = sum(r["input_tokens"] for r in tokened) / n if n else None
    avg_out = sum(r["output_tokens"] for r in tokened) / n if n else None
    avg_cost = (
        sum(cost_usd(r["input_tokens"], r["output_tokens"], price_in_per_mtok, price_out_per_mtok) for r in tokened) / n
        if n
        else None
    )

    protocol_ok = len(warm) >= MIN_WARM_RUNS and len(warmup) >= MIN_WARMUP_EXCLUDED
    p95 = warm_stats["p95_total_ms"]
    checks = {
        "protocol": {
            "target": f">= {MIN_WARM_RUNS} warm runs and >= {MIN_WARMUP_EXCLUDED} excluded warm-up",
            "warm_runs": len(warm),
            "warmup_excluded": len(warmup),
            "pass": protocol_ok,
        },
        "p95_total_warm_ms": {
            "target": f"<= {P95_TARGET_MS}",
            "value": p95,
            "pass": protocol_ok and p95 is not None and p95 <= P95_TARGET_MS,
        },
        "avg_input_tokens": {
            "target": f"{INPUT_TOKENS_RANGE[0]} to {INPUT_TOKENS_RANGE[1]}",
            "value": avg_in,
            "pass": avg_in is not None and INPUT_TOKENS_RANGE[0] <= avg_in <= INPUT_TOKENS_RANGE[1],
        },
        "avg_output_tokens": {
            "target": f"{OUTPUT_TOKENS_RANGE[0]} to {OUTPUT_TOKENS_RANGE[1]}",
            "value": avg_out,
            "pass": avg_out is not None and OUTPUT_TOKENS_RANGE[0] <= avg_out <= OUTPUT_TOKENS_RANGE[1],
        },
        "avg_cost_usd": {
            "target": f"<= {MAX_COST_USD}",
            "value": avg_cost,
            "pass": avg_cost is not None and avg_cost <= MAX_COST_USD,
        },
    }
    return {
        "prices_usd_per_mtok": {"input": price_in_per_mtok, "output": price_out_per_mtok},
        "warm": warm_stats,
        "cold": cold_stats,
        "tokens_runs": n,
        "checks": checks,
        "negative_results": [k for k, v in checks.items() if not v["pass"]],
        "all_pass": all(v["pass"] for v in checks.values()),
    }


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def to_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# Performance and cost report",
        "",
        "| Group | Runs | p95 total (ms) | Max total (ms) |",
        "|---|---|---|---|",
    ]
    for name in ("warm", "cold"):
        g = report[name]
        lines.append(f"| {name} | {g['runs']} | {_fmt(g['p95_total_ms'])} | {_fmt(g['max_total_ms'])} |")
    p = report["prices_usd_per_mtok"]
    lines += [
        "",
        f"Prices: {p['input']} USD per 1M input tokens, {p['output']} USD per 1M output tokens.",
        "",
        "| Check | Target | Value | Result |",
        "|---|---|---|---|",
    ]
    for name, c in report["checks"].items():
        value = c.get("value", f"{c.get('warm_runs')} warm, {c.get('warmup_excluded')} warm-up")
        lines.append(f"| {name} | {c['target']} | {_fmt(value)} | {'PASS' if c['pass'] else 'FAIL'} |")
    lines.append("")
    if report["negative_results"]:
        lines.append("Negative results (targets unchanged): " + ", ".join(report["negative_results"]) + ".")
    else:
        lines.append("All targets met.")
    return "\n".join(lines) + "\n"
