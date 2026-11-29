"""Measure layout_distance, violation_count, rules-only risk and verdict (review 29/11, bug 3).

Measures only; changes no weight or threshold. Inputs:
  - the three demo bills of frontend/public/demo/ (labels.csv rows with split=demo);
  - optionally the val and train splits of data/soibill-vn/generated/labels.csv (--splits).
The test split is never read (evaluation rule: the test set runs once, in notebook 07).

Readings are the GROUND-TRUTH fields and boxes of labels.csv, not reader output: OCR (RapidOCR) and
Bedrock are not run here. Consistency rules that need OCR lines (for example footer_odd_lines) are
therefore not applicable, and layout_distance comes from the labelled boxes. The ledger is the mock
ledger of data/soibill-vn/ledger-mock/ledger.json; forensics is SKIPPED_NOT_DEPLOYED.

Usage (repo root):
  .venv\\Scripts\\python scripts\\measure-layout-distance.py
  .venv\\Scripts\\python scripts\\measure-layout-distance.py --splits demo,val,train --csv out.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "aws" / "lambda")]

LABELS = ROOT / "data" / "soibill-vn" / "generated" / "labels.csv"
LEDGER = ROOT / "data" / "soibill-vn" / "ledger-mock" / "ledger.json"
DEMO_JSON = ROOT / "frontend" / "public" / "demo" / "demo.json"
ALLOWED_SPLITS = ("demo", "val", "train")


def _missing_inputs(splits: list[str]) -> list[str]:
    missing = []
    if not LABELS.is_file():
        missing.append(f"{LABELS.relative_to(ROOT)} (từ soibill-handoff-data.zip)")
    if not LEDGER.is_file():
        missing.append(str(LEDGER.relative_to(ROOT)))
    if "demo" in splits and not DEMO_JSON.is_file():
        missing.append(str(DEMO_JSON.relative_to(ROOT)))
    return missing


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--splits", default="demo,val", help="comma list from demo, val, train (never test)")
    ap.add_argument("--csv", help="write one row per bill to this CSV file")
    args = ap.parse_args(argv)
    splits = [s.strip() for s in args.splits.split(",") if s.strip()]
    if "test" in splits or any(s not in ALLOWED_SPLITS for s in splits):
        print("Refused: only demo, val and train can be measured; the test split is never read.")
        return 2
    missing = _missing_inputs(splits)
    if missing:
        print("Cannot measure, missing input: " + "; ".join(missing))
        return 1

    from soibill import config
    from soibill.consistency import rules
    from soibill.forensics import result as fr
    from soibill.fusion.features import build
    from soibill.fusion.result import build_timings
    from soibill.fusion.rules import rules_only_entry, rules_only_score
    from soibill.fusion.types import EvidenceSet, LayerStatus
    from soibill.fusion.verdict import build_check_result
    from soibill.ledger import matcher
    from soibill.ledger.evaluation.calibration import REQUEST_DELAY_S, _reading_from_gt, load_ledger
    from soibill.utils.json_utils import reading_to_dict
    import handler_ledger

    ledger = load_ledger(LEDGER)
    demo_ids = set()
    if "demo" in splits:
        demo_ids = {s["id"] for s in json.loads(DEMO_JSON.read_text(encoding="utf-8"))["scenarios"] if s.get("id")}

    rows_out = []
    skipped: dict[tuple[str, str], int] = defaultdict(int)
    with open(LABELS, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            split = row["split"]
            if split == "test" or split not in splits:
                continue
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
            led = handler_ledger._assemble(decision, lookup_ms=0, match_ms=0, total_ms=0)
            cons = rules.evaluate(reading, request_time=when, expected_receiver=None, font_features=None)
            cons["timings_ms"] = {"rules": 0, "total": 0}
            ev = EvidenceSet(
                bill_reading=reading_to_dict(reading), ledger=led, consistency=cons,
                forensics=fr.build_skipped_result(), request_time=when.isoformat(),
                layer_status=LayerStatus(forensics="SKIPPED_NOT_DEPLOYED"),
                ledger_linked=led["ledger"]["status"] != "no_ledger",
            )
            res = build_check_result(ev, check_id="chk_20261129_0001", created_at=when.isoformat(),
                                     expires_at=when.isoformat(), forensics_state="SKIPPED", demo=True,
                                     timings_ms=build_timings())
            entry = rules_only_entry(ev)
            build(ev)  # same path as fusion; never raises
            rows_out.append({
                "id": row["id"], "split": split, "kind": row["kind"], "brand": row["brand"],
                "layout_distance": cons["layout_distance"], "violation_count": cons["violation_count"],
                "violations": ";".join(cons["violations"]), "ledger_status": led["ledger"]["status"],
                "risk_rules_only": rules_only_score(ev), "risk_threshold": entry.risk_threshold,
                "risk_level": res["risk_level"], "verdict": res["verdict"],
            })

    if not rows_out:
        print("No bill matched the requested splits.")
        return 1

    print("Inputs: ground-truth readings from labels.csv (no OCR, no Bedrock); mock ledger; forensics "
          "SKIPPED_NOT_DEPLOYED.")
    print(f"Weights: RULES_LAYOUT_WEIGHT={config.RULES_LAYOUT_WEIGHT}, RULES_VIOLATION_WEIGHT="
          f"{config.RULES_VIOLATION_WEIGHT}, LAYOUT_DISTANCE_LIMIT={config.layout_distance_limit()} "
          f"(rules-only values not calibrated on val)\n")

    demo = [r for r in rows_out if r["split"] == "demo"]
    if demo:
        print("| id | kind | layout_distance | violation_count | violations | ledger | risk rules-only | risk_level | verdict |")
        print("|---|---|---|---|---|---|---|---|---|")
        for r in demo:
            ld = "null" if r["layout_distance"] is None else f"{r['layout_distance']:.4f}"
            print(f"| {r['id']} | {r['kind']} | {ld} | {r['violation_count']} | {r['violations'] or '-'} | "
                  f"{r['ledger_status']} | {r['risk_rules_only']:.4f} | {r['risk_level']} | {r['verdict']} |")
        print()

    groups = defaultdict(list)
    for r in rows_out:
        if r["split"] != "demo":
            groups[(r["split"], r["kind"])].append(r)
    if groups:
        print("| split | kind | n | layout median | layout p90 | layout >= 0.1 | violations mean | "
              "TAMPERED_SUSPECTED | NOT_FOUND | RECEIVED |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for (split, kind), rs in sorted(groups.items()):
            lds = sorted(r["layout_distance"] for r in rs if r["layout_distance"] is not None)
            med = f"{statistics.median(lds):.4f}" if lds else "null"
            p90 = f"{lds[min(len(lds) - 1, int(0.9 * len(lds)))]:.4f}" if lds else "null"
            over = sum(1 for v in lds if v >= 0.1)
            viol = statistics.mean(r["violation_count"] for r in rs)
            n = len(rs)
            share = {v: sum(1 for r in rs if r["verdict"] == v) for v in ("TAMPERED_SUSPECTED", "NOT_FOUND", "RECEIVED")}
            print(f"| {split} | {kind} | {n} | {med} | {p90} | {over}/{len(lds)} | {viol:.2f} | "
                  f"{share['TAMPERED_SUSPECTED']} ({100 * share['TAMPERED_SUSPECTED'] / n:.0f}%) | "
                  f"{share['NOT_FOUND']} ({100 * share['NOT_FOUND'] / n:.0f}%) | "
                  f"{share['RECEIVED']} ({100 * share['RECEIVED'] / n:.0f}%) |")

    if skipped:
        print("\nSkipped (no datetime in the labels, so no request time): "
              + ", ".join(f"{s}/{k}: {n}" for (s, k), n in sorted(skipped.items())))

    if args.csv:
        with open(args.csv, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows_out[0]))
            w.writeheader()
            w.writerows(rows_out)
        print(f"\nWrote {len(rows_out)} rows to {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
