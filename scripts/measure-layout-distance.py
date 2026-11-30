"""Measure layout_distance, violation_count, rules-only risk and verdict (review 29/11, bug 3).

MEASURES ONLY. No weight or threshold is changed: RULES_VIOLATION_WEIGHT, RULES_LAYOUT_WEIGHT and the
rules-only threshold table are read from src/soibill/config.py as they are.

Inputs:
  - the three demo bills of frontend/public/demo/ (labels.csv rows with split=demo);
  - the val and train splits of data/soibill-vn/generated/labels.csv.
The test split is never read (evaluation rule: the test set runs once, in notebook 07).

Readings are the GROUND-TRUTH fields and boxes of labels.csv, not reader output: OCR (RapidOCR) and
Bedrock are not run. layout_distance is computed from the LABELLED boxes, not from real OCR boxes, and
consistency rules that need OCR lines are not applicable. The ledger is the mock ledger of
data/soibill-vn/ledger-mock/ledger.json; forensics is SKIPPED_NOT_DEPLOYED. LAYOUT_DISTANCE_LIMIT
(consistency rule layout_distance_within_limit) is the deployed template default unless the
environment sets it.

Every bill is decided under three ledger regimes:
  linked     the real mock-ledger decision for the bill's seller
  no_ledger  no seller given (ledger.status = no_ledger)
  not_found  a linked ledger without any matching row (ledger.status = not_found)

Usage (repo root):
  .venv\\Scripts\\python scripts\\measure-layout-distance.py
  .venv\\Scripts\\python scripts\\measure-layout-distance.py --csv out.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "aws" / "lambda")]

LABELS = ROOT / "data" / "soibill-vn" / "generated" / "labels.csv"
LEDGER = ROOT / "data" / "soibill-vn" / "ledger-mock" / "ledger.json"
DEMO_JSON = ROOT / "frontend" / "public" / "demo" / "demo.json"
TEMPLATE = ROOT / "aws" / "template.yaml"
ALLOWED_SPLITS = ("demo", "val", "train")
REGIMES = ("linked", "no_ledger", "not_found")
ALTERED_KINDS = ("f1", "f2", "f3_error", "f3_perfect", "f4")


def nearest_rank(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..1) of a non-empty list."""
    s = sorted(values)
    return s[max(1, math.ceil(q * len(s))) - 1]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval (95% by default) for k successes out of n, as fractions."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def _template_layout_limit() -> str | None:
    text = TEMPLATE.read_text(encoding="utf-8") if TEMPLATE.is_file() else ""
    m = re.search(r"LayoutDistanceLimit:\s*\n(?:\s+\w+:.*\n)*?\s+Default:\s*\"?([0-9.]*)\"?", text)
    return m.group(1) if m and m.group(1) else None


def _missing_inputs() -> list[str]:
    missing = []
    if not LABELS.is_file():
        missing.append(f"{LABELS.relative_to(ROOT)} (từ soibill-handoff-data.zip)")
    if not LEDGER.is_file():
        missing.append(str(LEDGER.relative_to(ROOT)))
    if not DEMO_JSON.is_file():
        missing.append(str(DEMO_JSON.relative_to(ROOT)))
    return missing


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", help="write one row per bill and regime to this CSV file")
    args = ap.parse_args(argv)
    missing = _missing_inputs()
    if missing:
        print("Cannot measure, missing input: " + "; ".join(missing))
        return 1

    limit_source = "environment"
    if not os.environ.get("LAYOUT_DISTANCE_LIMIT"):
        value = _template_layout_limit()
        if value:
            os.environ["LAYOUT_DISTANCE_LIMIT"] = value
            limit_source = "aws/template.yaml default"
        else:
            limit_source = "not set (rule not applicable)"

    from soibill import config
    from soibill.consistency import rules
    from soibill.forensics import result as fr
    from soibill.fusion import orchestrator_logic as ol
    from soibill.fusion.result import build_timings
    from soibill.fusion.rules import rules_only_score
    from soibill.fusion.types import EvidenceSet, LayerStatus
    from soibill.fusion.verdict import build_check_result
    from soibill.ledger import matcher
    from soibill.ledger.evaluation.calibration import REQUEST_DELAY_S, _reading_from_gt, load_ledger
    from soibill.ledger.result import validate_reconcile_result
    from soibill.utils.json_utils import reading_to_dict
    import handler_ledger

    ledger = load_ledger(LEDGER)
    demo_ids = {s["id"] for s in json.loads(DEMO_JSON.read_text(encoding="utf-8"))["scenarios"] if s.get("id")}

    def regime_ledger(regime: str, linked: dict) -> tuple[dict, str]:
        if regime == "linked":
            return linked, "OK"
        out = ol.no_seller_ledger()
        if regime == "no_ledger":
            return out, "SKIPPED_NO_SELLER"
        out = json.loads(json.dumps(out))
        out["ledger"].update(status="not_found", reason="TXN_ID_ABSENT_FROM_LEDGER",
                             detail="No ledger entry has this transaction.")
        return validate_reconcile_result(out), "OK"

    rows_out: list[dict] = []
    skipped: dict[tuple[str, str], int] = defaultdict(int)
    with open(LABELS, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            split = row["split"]
            if split == "test" or split not in ALLOWED_SPLITS:
                continue  # the test split is never read
            if split == "demo" and row["id"] not in demo_ids:
                continue
            gt = json.loads(row["gt"])
            if not isinstance(gt.get("datetime"), str):
                skipped[(split, row["kind"])] += 1  # no request time can be derived; not guessed
                continue
            reading = _reading_from_gt(gt, json.loads(row["fields"]), int(row["width"]), int(row["height"]))
            when = dt.datetime.fromisoformat(gt["datetime"]) + dt.timedelta(seconds=REQUEST_DELAY_S)
            entries = ledger.get(row["seller_id"], [])
            txn = reading.fields["txn_id"]
            exact = None
            if txn.status == "READ":
                want = matcher.normalize_txn_id(txn.value)
                exact = next((e for e in entries if matcher.normalize_txn_id(e.txn_id) == want), None)
            decision = matcher.decide_status(
                reading.fields, reader_status=reading.reader_status, exact_hit=exact,
                entries=[] if exact else entries,
                tolerance_s=config.ledger_txn_time_tolerance_s(), window_s=config.ledger_fuzzy_window_s())
            linked = handler_ledger._assemble(decision, lookup_ms=0, match_ms=0, total_ms=0)
            cons = rules.evaluate(reading, request_time=when, expected_receiver=None, font_features=None)
            cons["timings_ms"] = {"rules": 0, "total": 0}
            for regime in REGIMES:
                led, led_layer = regime_ledger(regime, linked)
                ev = EvidenceSet(
                    bill_reading=reading_to_dict(reading), ledger=led, consistency=cons,
                    forensics=fr.build_skipped_result(), request_time=when.isoformat(),
                    layer_status=LayerStatus(ledger=led_layer, forensics="SKIPPED_NOT_DEPLOYED"),
                    ledger_linked=led["ledger"]["status"] != "no_ledger",
                )
                res = build_check_result(ev, check_id="chk_20261129_0001", created_at=when.isoformat(),
                                         expires_at=when.isoformat(), forensics_state="SKIPPED", demo=True,
                                         timings_ms=build_timings())
                rows_out.append({
                    "id": row["id"], "split": split, "kind": row["kind"], "regime": regime,
                    "layout_distance": cons["layout_distance"], "violation_count": cons["violation_count"],
                    "violations": ";".join(cons["violations"]), "ledger_status": led["ledger"]["status"],
                    "risk_rules_only": rules_only_score(ev), "risk_level": res["risk_level"],
                    "verdict": res["verdict"],
                })

    if not rows_out:
        print("No bill matched.")
        return 1

    print("MEASUREMENT ONLY. No weight or threshold was changed.")
    print("layout_distance is computed from the LABELLED boxes of labels.csv, not from real OCR output;")
    print("no OCR and no Bedrock call ran. Mock ledger; forensics SKIPPED_NOT_DEPLOYED. Test split not read.")
    print(f"Weights as configured: RULES_LAYOUT_WEIGHT={config.RULES_LAYOUT_WEIGHT}, "
          f"RULES_VIOLATION_WEIGHT={config.RULES_VIOLATION_WEIGHT} (not calibrated on val); "
          f"rules-only risk_threshold={sorted({t for t, _ in config.RULES_ONLY_THRESHOLDS.values()})}")
    print(f"LAYOUT_DISTANCE_LIMIT={config.layout_distance_limit()} ({limit_source})")
    if skipped:
        print("Skipped (no datetime in the labels, so no request time): "
              + ", ".join(f"{s}/{k}: {n}" for (s, k), n in sorted(skipped.items())))

    linked_rows = [r for r in rows_out if r["regime"] == "linked"]

    # 1. Demo bills
    print("\n## Demo bills (regime linked)\n")
    print("| id | kind | layout_distance | violation_count | ledger | risk rules-only | verdict |")
    print("|---|---|---|---|---|---|---|")
    for r in (r for r in linked_rows if r["split"] == "demo"):
        ld = "null" if r["layout_distance"] is None else f"{r['layout_distance']:.4f}"
        print(f"| {r['id']} | {r['kind']} | {ld} | {r['violation_count']} | {r['ledger_status']} | "
              f"{r['risk_rules_only']:.4f} | {r['verdict']} |")

    # 2. Percentiles of layout_distance on genuine bills
    print("\n## layout_distance on genuine bills (nearest-rank percentiles)\n")
    print("| set | n | n with layout | p50 | p90 | p95 | p99 | max |")
    print("|---|---|---|---|---|---|---|---|")
    sets = {"val": ("val",), "train": ("train",), "val+train": ("val", "train")}
    for name, splits in sets.items():
        rs = [r for r in linked_rows if r["kind"] == "genuine" and r["split"] in splits]
        lds = [r["layout_distance"] for r in rs if r["layout_distance"] is not None]
        if lds:
            q = [nearest_rank(lds, x) for x in (0.5, 0.9, 0.95, 0.99)]
            print(f"| {name} | {len(rs)} | {len(lds)} | " + " | ".join(f"{v:.4f}" for v in q)
                  + f" | {max(lds):.4f} |")
        else:
            print(f"| {name} | {len(rs)} | 0 | - | - | - | - | - |")

    # 3. Genuine bills that end as TAMPERED_SUSPECTED, per regime
    print("\n## Genuine bills decided TAMPERED_SUSPECTED, per ledger regime (Wilson 95% interval)\n")
    print("| set | regime | n | TAMPERED_SUSPECTED | share | Wilson 95% |")
    print("|---|---|---|---|---|---|")
    for name, splits in sets.items():
        for regime in REGIMES:
            rs = [r for r in rows_out if r["kind"] == "genuine" and r["split"] in splits and r["regime"] == regime]
            k, n = sum(1 for r in rs if r["verdict"] == "TAMPERED_SUSPECTED"), len(rs)
            lo, hi = wilson(k, n)
            share = _pct(k / n) if n else "-"
            print(f"| {name} | {regime} | {n} | {k} | {share} | {_pct(lo)} to {_pct(hi)} |")

    # 4. Every altered bill of val
    print("\n## Altered bills of val (F1 to F4): layout_distance and verdict per regime\n")
    print("| id | kind | layout_distance | violation_count | ledger (linked) | verdict linked | "
          "verdict no_ledger | verdict not_found |")
    print("|---|---|---|---|---|---|---|---|")
    by_id: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in rows_out:
        if r["split"] == "val" and r["kind"] in ALTERED_KINDS:
            by_id[r["id"]][r["regime"]] = r
    for bill_id, regimes in sorted(by_id.items(), key=lambda kv: (kv[1]["linked"]["kind"], kv[0])):
        r = regimes["linked"]
        ld = "null" if r["layout_distance"] is None else f"{r['layout_distance']:.4f}"
        print(f"| {bill_id} | {r['kind']} | {ld} | {r['violation_count']} | {r['ledger_status']} | "
              f"{r['verdict']} | {regimes['no_ledger']['verdict']} | {regimes['not_found']['verdict']} |")
    print("\n| kind | n | TAMPERED linked | TAMPERED no_ledger | TAMPERED not_found |")
    print("|---|---|---|---|---|")
    for kind in ALTERED_KINDS:
        ids = [i for i, rg in by_id.items() if rg["linked"]["kind"] == kind]
        if not ids:
            continue
        counts = [sum(1 for i in ids if by_id[i][rg]["verdict"] == "TAMPERED_SUSPECTED") for rg in REGIMES]
        print(f"| {kind} | {len(ids)} | " + " | ".join(f"{c} ({_pct(c / len(ids))})" for c in counts) + " |")

    if args.csv:
        with open(args.csv, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows_out[0]))
            w.writeheader()
            w.writerows(rows_out)
        print(f"\nWrote {len(rows_out)} rows to {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
