"""Chỉ số Ledger_Reconciler theo nhóm, đặt cạnh Baseline_TxnId_Only (yêu cầu 15.1-15.4, 15.6).

Bản ghi đầu vào: dict ``{"group", "status", "mismatched_fields", "baseline_status"}``.
Giá trị thực được báo cáo kể cả khi không đạt mục tiêu.
"""

from __future__ import annotations

from typing import Any, Iterable

from soibill.consistency.evaluation.metrics import GROUPS, KIND_TO_GROUP, group_for_kind

__all__ = [
    "GROUPS",
    "KIND_TO_GROUP",
    "group_for_kind",
    "LEDGER_STATUSES",
    "BASELINE_STATUSES",
    "AMOUNT_CATCH_TARGET",
    "F3_MATCH_TARGET",
    "compute_metrics",
    "to_markdown",
]

LEDGER_STATUSES = ("match", "not_found", "mismatch", "no_ledger", "ambiguous", "unavailable")
BASELINE_STATUSES = ("match", "not_found")

F3_GROUPS = ("Group_F3_Perfect", "Group_F3_Template_Errors")
AMOUNT_CATCH_TARGET = 100.0
F3_MATCH_TARGET = 0.0


def _pct(count: int, total: int) -> float | None:
    return round(100.0 * count / total, 1) if total else None


def _distribution(statuses: list[str], order: tuple[str, ...]) -> dict:
    total = len(statuses)
    out: dict[str, dict] = {}
    for s in order:
        n = sum(1 for x in statuses if x == s)
        out[s] = {"count": n, "percent": _pct(n, total)}
    # Giá trị lạ vẫn được đếm, không bị bỏ sót.
    for s in sorted({x for x in statuses if x not in order}, key=str):
        n = sum(1 for x in statuses if x == s)
        out[str(s)] = {"count": n, "percent": _pct(n, total)}
    return out


def _count(statuses: list[str], value: str) -> int:
    return sum(1 for s in statuses if s == value)


def _group_figures(statuses: list[str], baseline: list[str], group: str) -> dict:
    """Số liệu then chốt của một nhóm cho một danh sách trạng thái."""
    size = len(statuses)
    match_pct = _pct(_count(statuses, "match"), size)
    mismatch_pct = _pct(_count(statuses, "mismatch"), size)
    return {
        "match_percent": match_pct,
        "amount_catch_rate": mismatch_pct if group == "Group_F4_Raised_Amount" else None,
        "false_alarm_rate": (
            _pct(sum(1 for s in statuses if s != "match"), size)
            if group == "Group_Genuine"
            else None
        ),
    }


def _better(group: str, rec: dict, base: dict) -> bool | None:
    """True/False khi so sánh được, None khi nhóm rỗng. Bằng nhau -> không tốt hơn."""
    if group == "Group_F4_Raised_Amount":
        r, b = rec["amount_catch_rate"], base["amount_catch_rate"]
        return None if r is None or b is None else r > b
    if group in F3_GROUPS:
        r, b = rec["match_percent"], base["match_percent"]
        return None if r is None or b is None else r < b
    if group == "Group_Genuine":
        r, b = rec["false_alarm_rate"], base["false_alarm_rate"]
        return None if r is None or b is None else r < b
    return None


def _group_report(group: str, records: list[dict]) -> dict:
    statuses = [r.get("status") for r in records]
    base_statuses = [r.get("baseline_status") for r in records]
    size = len(records)

    reconciler = _group_figures(statuses, base_statuses, group)
    baseline = _group_figures(base_statuses, base_statuses, group)
    # Baseline: amount-catch = tỉ lệ `mismatch` (baseline không bao giờ trả mismatch).
    better = _better(group, reconciler, baseline)

    targets: dict[str, Any] = {}
    if group == "Group_F4_Raised_Amount":
        rate = reconciler["amount_catch_rate"]
        targets["amount_catch_rate"] = {
            "target": AMOUNT_CATCH_TARGET,
            "value": rate,
            "met": None if rate is None else rate >= AMOUNT_CATCH_TARGET,
        }
    if group in F3_GROUPS:
        pct = reconciler["match_percent"]
        targets["match_percent"] = {
            "target": F3_MATCH_TARGET,
            "value": pct,
            "met": None if pct is None else pct <= F3_MATCH_TARGET,
        }

    return {
        "size": size,
        "reconciler": {
            "distribution": _distribution(statuses, LEDGER_STATUSES),
            **reconciler,
        },
        "baseline": {
            "distribution": _distribution(base_statuses, BASELINE_STATUSES),
            **baseline,
        },
        "targets": targets,
        "reconciler_better_than_baseline": better,
    }


def compute_metrics(records: Iterable[dict]) -> dict:
    """Báo cáo {"groups": {nhóm: ...}, "not_better_than_baseline": [nhóm, ...]}."""
    buckets: dict[str, list[dict]] = {g: [] for g in GROUPS}
    for r in records:
        buckets.setdefault(r.get("group"), []).append(r)
    groups = {g: _group_report(g, rs) for g, rs in buckets.items()}
    not_better = [g for g, m in groups.items() if m["reconciler_better_than_baseline"] is False]
    return {"groups": groups, "not_better_than_baseline": not_better}


def _fmt(value: Any) -> str:
    return "n/a" if value is None else f"{value:.1f}"


def _key_figure(group: str) -> tuple[str, str] | None:
    if group == "Group_F4_Raised_Amount":
        return "amount_catch_rate", "amount-catch rate (target 100.0%)"
    if group in F3_GROUPS:
        return "match_percent", "`match` % (target 0.0%)"
    if group == "Group_Genuine":
        return "false_alarm_rate", "false-alarm rate (status != match)"
    return None


def to_markdown(report: dict) -> str:
    groups = report["groups"]
    lines = ["# Ledger metrics", ""]
    for g, m in groups.items():
        lines += [f"## {g} (n = {m['size']})", ""]
        lines.append("| Ledger_Status | Reconciler count | Reconciler % | Baseline count | Baseline % |")
        lines.append("|---|---|---|---|---|")
        rd = m["reconciler"]["distribution"]
        bd = m["baseline"]["distribution"]
        for s in rd:
            b = bd.get(s, {"count": 0, "percent": None if not m["size"] else 0.0})
            lines.append(
                f"| {s} | {rd[s]['count']} | {_fmt(rd[s]['percent'])} | "
                f"{b['count']} | {_fmt(b['percent'])} |"
            )
        kf = _key_figure(g)
        if kf:
            key, label = kf
            lines += [
                "",
                f"- {label}: Ledger_Reconciler {_fmt(m['reconciler'][key])}% "
                f"vs Baseline_TxnId_Only {_fmt(m['baseline'][key])}%",
            ]
            for name, t in m["targets"].items():
                met = {True: "met", False: "NOT met", None: "n/a"}[t["met"]]
                lines.append(f"- target {name} = {t['target']:.1f}%: actual {_fmt(t['value'])}% ({met})")
        lines.append("")
    lines.append("## Ledger_Reconciler vs Baseline_TxnId_Only")
    lines.append("")
    nb = report["not_better_than_baseline"]
    if nb:
        for g in nb:
            lines.append(f"- {g}: Ledger_Reconciler is NOT better than Baseline_TxnId_Only.")
    else:
        lines.append("- No group where Ledger_Reconciler is not better than Baseline_TxnId_Only.")
    undefined = [g for g, m in groups.items() if m["reconciler_better_than_baseline"] is None]
    if undefined:
        lines.append("- Not comparable (empty group): " + ", ".join(undefined))
    return "\n".join(lines) + "\n"
