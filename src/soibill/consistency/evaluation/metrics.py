"""Chỉ số Consistency_Checker theo nhóm (yêu cầu 15.5, 15.6). Không có mốc so sánh."""

from __future__ import annotations

from typing import Any, Iterable

from soibill.consistency.rules import RULE_IDS

GROUPS = (
    "Group_F3_Perfect",
    "Group_F3_Template_Errors",
    "Group_F4_Raised_Amount",
    "Group_Genuine",
)

# Nhãn `kind` trong labels.csv -> nhóm đánh giá.
KIND_TO_GROUP = {
    "f3_perfect": "Group_F3_Perfect",
    "f3_error": "Group_F3_Template_Errors",
    "f4": "Group_F4_Raised_Amount",
    "genuine": "Group_Genuine",
}


def group_for_kind(kind: str) -> str | None:
    return KIND_TO_GROUP.get(kind)


def _pct(count: int, total: int) -> float | None:
    return round(100.0 * count / total, 1) if total else None


def _is_violation(rule: Any) -> bool:
    return bool(rule.get("applicable")) and rule.get("passed") is False


def compute_group(results: list[dict]) -> dict:
    """Chỉ số của một nhóm. Nhóm rỗng: các giá trị null, kèm `size` = 0."""
    size = len(results)
    counts = [int(r.get("violation_count") or 0) for r in results]
    with_violation = sum(1 for c in counts if c >= 1)

    per_rule: dict[str, dict] = {}
    for rule_id in RULE_IDS:
        n = 0
        for r in results:
            for rule in r.get("rules") or []:
                if rule.get("rule") == rule_id and _is_violation(rule):
                    n += 1
                    break
        per_rule[rule_id] = {"violations": n, "percent": _pct(n, size)}

    distances = [
        float(r["layout_distance"])
        for r in results
        if isinstance(r.get("layout_distance"), (int, float))
        and not isinstance(r.get("layout_distance"), bool)
    ]
    return {
        "size": size,
        "mean_violation_count": round(sum(counts) / size, 2) if size else None,
        "with_violation_count": with_violation,
        "with_violation_percent": _pct(with_violation, size),
        "per_rule": per_rule,
        "layout_distance_n": len(distances),
        "mean_layout_distance": round(sum(distances) / len(distances), 3) if distances else None,
    }


def compute_metrics(pairs: Iterable[tuple[str, dict]]) -> dict:
    """`pairs`: (nhóm, ConsistencyResult dict). Trả báo cáo {nhóm: chỉ số}."""
    buckets: dict[str, list[dict]] = {g: [] for g in GROUPS}
    for group, result in pairs:
        buckets.setdefault(group, []).append(result)
    return {"groups": {g: compute_group(rs) for g, rs in buckets.items()}}


def _fmt(value: Any, spec: str = "") -> str:
    return "n/a" if value is None else format(value, spec)


def to_markdown(report: dict) -> str:
    groups = report["groups"]
    names = list(groups)
    lines = [
        "# Consistency metrics",
        "",
        "| Group | Size | Mean violation_count | % with violation_count >= 1 | Mean layout_distance (n) |",
        "|---|---|---|---|---|",
    ]
    for g in names:
        m = groups[g]
        lines.append(
            f"| {g} | {m['size']} | {_fmt(m['mean_violation_count'], '.2f')} | "
            f"{_fmt(m['with_violation_percent'], '.1f')} | "
            f"{_fmt(m['mean_layout_distance'], '.3f')} ({m['layout_distance_n']}) |"
        )
    lines += ["", "## Violation % per Rule_Id (over all bills of the group)", ""]
    lines.append("| Rule_Id | " + " | ".join(names) + " |")
    lines.append("|---|" + "---|" * len(names))
    for rule_id in RULE_IDS:
        cells = [_fmt(groups[g]["per_rule"][rule_id]["percent"], ".1f") for g in names]
        lines.append(f"| {rule_id} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
