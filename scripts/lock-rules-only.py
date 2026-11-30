"""Lock the rules-only scorer constants on the validation split (fusion requirement 7.2).

Reads the saved Bill_Reader run of the validation split (real readings), runs the Rule_Engine and the
fusion rules-only scorer on the Group_Genuine bills, and picks for each Threshold_Table entry
  risk_threshold   = (k_risk + 1)-th highest genuine Risk + 0.0001, k_risk = floor(1% of bills)
  medium_threshold = (k_med  + 1)-th highest genuine Risk + 0.0001, k_med  = floor(5% of bills)
so at most 1% (5%) of the genuine bills reach the threshold. The weights are not changed here.
Uses validation bills only. Writes ``fusion.rules_only_lock`` in the results file (other keys kept).

    python scripts/lock-rules-only.py --readings-dir data/reader-runs/<run>            # print only
    python scripts/lock-rules-only.py --readings-dir data/reader-runs/<run> --write    # also record
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from soibill import config  # noqa: E402
from soibill.consistency.rules import evaluate  # noqa: E402
from soibill.fusion.rules import rules_only_score  # noqa: E402
from soibill.fusion.types import EvidenceSet  # noqa: E402
from soibill.ledger.evaluation import calibration as C  # noqa: E402
from soibill.ledger.evaluation.protocol import read_validation_ids  # noqa: E402

KINDS = ("genuine", "f1", "f3_perfect", "f3_error", "f4")
RESULTS_PATH = ROOT / "data" / "metrics" / "evaluation-results.json"


def _risk(consistency: dict, ledger_status: str) -> float:
    ev = EvidenceSet(
        bill_reading={}, ledger={"ledger": {"status": ledger_status}}, consistency=consistency,
        forensics={}, request_time="", ledger_linked=ledger_status != "no_ledger",
    )
    return rules_only_score(ev)


def collect(readings_dir: Path, layout_limit: float) -> dict[str, list[dict]]:
    ids = list(read_validation_ids())
    run = C.load_reader_run(readings_dir, ids)
    wanted = set(ids)
    out: dict[str, list[dict]] = {k: [] for k in KINDS}
    with open(C.LABELS_PATH, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["id"] not in wanted or row["kind"] not in out:
                continue
            if row["split"] != "val":
                raise C.SplitAccessError(f"{row['id']} is not a validation bill")
            reading, outcome = run.reading_for(row["id"])
            d = json.loads(row["gt"]).get("datetime")
            when = (dt.datetime.fromisoformat(d) + dt.timedelta(seconds=C.REQUEST_DELAY_S)) if d \
                else dt.datetime.now(dt.timezone.utc)
            res = evaluate(reading, request_time=when, layout_limit=layout_limit)
            out[row["kind"]].append({"id": row["id"], "consistency": res, "outcome": outcome})
    return out


def pick_threshold(risks: list[float], percent: float) -> tuple[float, int]:
    """(threshold, k): the (k+1)-th highest risk + 0.0001 with k = floor(percent% of n), at most 1.0."""
    n = len(risks)
    k = math.floor(n * percent / 100.0)
    ordered = sorted(risks, reverse=True)
    base = ordered[k] if k < n else 0.0
    return min(1.0, round(base + 0.0001, 4)), k


def rate_at(risks: list[float], threshold: float) -> tuple[int, float]:
    hit = sum(1 for r in risks if r >= threshold)
    return hit, round(100.0 * hit / len(risks), 1) if risks else 0.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--readings-dir", type=Path, required=True)
    ap.add_argument("--write", action="store_true", help="record fusion.rules_only_lock in the results file")
    ap.add_argument("--results", type=Path, default=RESULTS_PATH)
    args = ap.parse_args(argv)

    layout_limit = config.layout_distance_limit()
    data = collect(args.readings_dir, layout_limit)
    genuine = [_risk(r["consistency"], "match") for r in data["genuine"]]
    n = len(genuine)
    risk_t, k_risk = pick_threshold(genuine, 1.0)
    med_t, k_med = pick_threshold(genuine, 5.0)
    med_t = min(med_t, risk_t)
    print(f"Group_Genuine bills: {n}; layout limit {layout_limit}; weights "
          f"violation {config.RULES_VIOLATION_WEIGHT}, layout {config.RULES_LAYOUT_WEIGHT}")
    print(f"risk_threshold {risk_t} (k={k_risk}), medium_threshold {med_t} (k={k_med})")
    print("genuine risk values (top 8):", sorted(genuine, reverse=True)[:8])
    report: dict = {"genuine": {"n": n, "risk_ge_risk_threshold": rate_at(genuine, risk_t),
                                "risk_ge_medium_threshold": rate_at(genuine, med_t)}}
    for kind in KINDS[1:]:
        # Consistency-only Risk (no ledger term): what the rules-only scorer sees without a ledger mismatch.
        risks = [_risk(r["consistency"], "no_ledger") for r in data[kind]]
        report[kind] = {"n": len(risks), "risk_ge_risk_threshold": rate_at(risks, risk_t),
                        "risk_ge_medium_threshold": rate_at(risks, med_t)}
    for key, v in report.items():
        print(f"  {key}: {v}")
    lock = {
        "locked_on": "validation",
        "lock_date": dt.date.today().isoformat(),
        "global_seed": int(config._env("GLOBAL_SEED") or 42) if hasattr(config, "_env") else 42,
        "input_source": f"reader_run:{args.readings_dir.name}",
        "weights": {"RULES_VIOLATION_WEIGHT": config.RULES_VIOLATION_WEIGHT,
                    "RULES_LAYOUT_WEIGHT": config.RULES_LAYOUT_WEIGHT},
        "layout_distance_limit": layout_limit,
        "thresholds": {"risk_threshold": risk_t, "medium_threshold": med_t},
        "group_genuine": n,
        "false_alarm_targets_percent": {"risk": 1.0, "medium": 5.0},
        "false_alarms_at_locked": {"risk": rate_at(genuine, risk_t), "medium": rate_at(genuine, med_t)},
        "other_kinds_informational": report,
        "note": "Forensics is not deployed, so only the forensics_available=false entries are used.",
    }
    if args.write:
        data_all = C._read_results(args.results)
        section = data_all.get("fusion")
        if not isinstance(section, dict):
            section = {}
        section["rules_only_lock"] = lock
        data_all["fusion"] = section
        C._atomic_write(args.results, data_all)
        print(f"recorded fusion.rules_only_lock in {args.results}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
