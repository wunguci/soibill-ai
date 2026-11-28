"""Threshold locking and negative-result recording (requirements 5.9, 11.4, 15.4, 15.7, 15.8, 15.14).

Everything that locks a value runs on the validation split only (``data/splits/val.txt``)
and is written to ``data/metrics/evaluation-results.json`` under
``ledger_reconcile.validation_lock`` before the test split runs.

Input source. No Bill_Reader output exists yet, so the validation BillReadings are built
from the ground truth of ``data/soibill-vn/generated/labels.csv`` (``gt``, ``fields``,
``width``/``height``). The record says so (``input_source: "ground_truth_fields"``); the
calibration must be re-run once real Bill_Reader outputs exist.

Choice rule (the requirement only asks for a false-alarm rate of at most 1.0%):
  1. the spec default (Time_Tolerance 300 s, Fuzzy_Window 1800 s) if it reaches the target;
  2. otherwise the smallest candidate that reaches the target (smaller windows admit fewer
     foreign candidates);
  3. otherwise the candidate with the lowest rate, ties to the smallest value, and the
     negative result is recorded.

Scenarios. Time_Tolerance acts only after an Exact_Lookup hit, so it is measured with every
field READ. Fuzzy_Window acts only when no Exact_Lookup hit exists, so it is measured with the
``txn_id`` field set UNREADABLE (Fuzzy_Lookup path). Each parameter is varied with the other
held at its default.

``LAYOUT_DISTANCE_LIMIT``: with k = floor(1% of Group_Genuine size), the (k+1)-th highest genuine
``layout_distance`` + 0.0001, rounded to 4 decimals.

Reader-run source (task 12.1). With ``readings_dir`` (``data/reader-runs/<run_name>``, written by the
bill-reader batch run) each validation bill uses its saved BillReading. A bill with no saved file
(``missing``) or whose saved response is an error (``reader_error``) is kept and goes through the
Matcher and the Rule_Engine as an all-UNREADABLE reading; both counts are reported. If no candidate
value reaches the false-alarm target with real readings, the default is kept and a negative result is
recorded (the target is not loosened). The lock keeps the previous ground-truth lock and the change.
Locked defaults in ``config.py`` / ``aws/template.yaml`` are never edited here.

Pure Matcher and Rule_Engine only; no AWS call.
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

from soibill.bill_reader.models import (
    FIELD_KEYS,
    Bbox,
    BillReading,
    ImageSize,
    VerifiedField,
    unreadable_field,
)
from soibill.bill_reader.evaluation.run_report import failed_reading, load_record
from soibill.consistency.rules import RULE_IDS, evaluate
from soibill.ledger import matcher
from soibill.ledger.evaluation.protocol import (
    RESULTS_KEY,
    RESULTS_PATH,
    LedgerTestRunGuard,
    ProtocolError,
    SplitAccessError,
    read_validation_ids,
)
from soibill.ledger.ledger_client import LedgerEntry
from soibill.utils.json_utils import reading_from_dict

REPO_ROOT = Path(__file__).resolve().parents[4]
LABELS_PATH = REPO_ROOT / "data" / "soibill-vn" / "generated" / "labels.csv"
LEDGER_PATH = REPO_ROOT / "data" / "soibill-vn" / "ledger-mock" / "ledger.json"
VAL_SPLIT_FILE = "data/splits/val.txt"

LOCK_KEY = "validation_lock"
INPUT_SOURCE = "ground_truth_fields"
SOURCE_GROUND_TRUTH = "ground_truth"
SOURCE_READER_RUN_PREFIX = "reader_run:"
RUN_META_KEYS = ("date", "model_id", "prompts_sha256", "GLOBAL_SEED")
PREVIOUS_LOCK_KEYS = ("values", "input_source", "lock_date", "group_sizes", "false_alarm_at_locked_values")
SAM_PARAMETERS = {
    "LEDGER_TXN_TIME_TOLERANCE_S": "LedgerTxnTimeToleranceS",
    "LEDGER_FUZZY_WINDOW_S": "LedgerFuzzyWindowS",
    "LAYOUT_DISTANCE_LIMIT": "LayoutDistanceLimit",
}
GLOBAL_SEED = 42

TIME_TOLERANCE_GRID = (60, 120, 300, 600, 900)
FUZZY_WINDOW_GRID = (600, 1200, 1800, 3600)
DEFAULT_TIME_TOLERANCE_S = 300
DEFAULT_FUZZY_WINDOW_S = 1800
FALSE_ALARM_TARGET_PCT = 1.0
LAYOUT_VIOLATION_SHARE = 0.01
LAYOUT_MARGIN = 0.0001
REQUEST_DELAY_S = 120
CAUSE_MAX_CHARS = 300
FAR_FUTURE_EXPIRY = 4_102_444_800  # 2100-01-01; the mock ledger carries no expiry

GROUPS = ("Group_F3_Perfect", "Group_F3_Template_Errors", "Group_F4_Raised_Amount", "Group_Genuine")


# --------------------------------------------------------------------------- inputs


class ValBill:
    """One validation bill: id, seller, request time and the ground-truth reading."""

    __slots__ = ("bill_id", "seller_id", "request_time", "reading", "values", "outcome")

    def __init__(self, bill_id: str, seller_id: str, request_time: _dt.datetime,
                 reading: BillReading, values: dict[str, str], outcome: str = "ground_truth") -> None:
        self.outcome = outcome  # ground_truth | ok | missing | reader_error
        self.bill_id = bill_id
        self.seller_id = seller_id
        self.request_time = request_time
        self.reading = reading
        self.values = values


def _reading_from_gt(gt: dict, bboxes: dict, width: int, height: int) -> BillReading:
    fields: dict[str, VerifiedField] = {}
    for key in FIELD_KEYS:
        value = gt.get(key)
        if value is None or str(value) == "":
            fields[key] = unreadable_field()
            continue
        box = bboxes.get(key)
        bbox = Bbox.from_list([round(v) for v in box]) if box and len(box) == 4 else None
        fields[key] = VerifiedField(value=str(value), line_id=None, bbox=bbox, status="READ")
    return BillReading(fields=fields, ocr_lines=[], image_size=ImageSize(width, height), reader_status="OK")


class ReaderRun:
    """A saved reader run directory, checked against the validation ids."""

    def __init__(self, path: Path, meta: dict[str, Any]) -> None:
        self.path = path
        self.meta = meta
        self.name = str(meta.get("run_name") or path.name)

    @property
    def source(self) -> str:
        return SOURCE_READER_RUN_PREFIX + self.name

    def describe(self) -> dict[str, Any]:
        return {"run_name": self.name, "date": self.meta["date"], "model_id": self.meta["model_id"],
                "prompts_sha256": self.meta["prompts_sha256"], "GLOBAL_SEED": self.meta["GLOBAL_SEED"]}

    def reading_for(self, bill_id: str) -> tuple[BillReading, str]:
        """(reading, outcome); outcome is ``ok``, ``missing`` or ``reader_error``."""
        rec = load_record(self.path, bill_id)
        if rec is None:
            return failed_reading(), ("reader_error" if (self.path / f"{bill_id}.json").exists() else "missing")
        resp = rec.get("response")
        if rec.get("status") != "ok" or not isinstance(resp, dict) or "error_code" in resp:
            return failed_reading(), "reader_error"
        try:
            return reading_from_dict(resp), "ok"
        except (KeyError, TypeError, ValueError):
            return failed_reading(), "reader_error"


def load_reader_run(readings_dir: Path | str, val_ids: Iterable[str]) -> ReaderRun:
    """Open a run directory. Refused when ``run.json`` or one of its required keys is missing, or when
    any saved id is outside the validation split."""
    path = Path(readings_dir)
    if not path.is_dir():
        raise ProtocolError(f"Không thấy thư mục chạy {path}.")
    try:
        meta = json.loads((path / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProtocolError(f"Thiếu hoặc hỏng run.json trong {path}.") from exc
    if not isinstance(meta, dict):
        raise ProtocolError(f"run.json trong {path} phải là một đối tượng JSON.")
    absent = [k for k in RUN_META_KEYS if meta.get(k) in (None, "")]
    if absent:
        raise ProtocolError(f"run.json thiếu khóa: {', '.join(absent)}.")
    val = set(val_ids)
    outside = sorted(p.stem for p in path.glob("*.json") if p.name != "run.json" and p.stem not in val)
    if outside:
        raise SplitAccessError(
            f"{len(outside)} mã trong thư mục chạy không thuộc tập kiểm định (val), ví dụ {outside[0]}.")
    return ReaderRun(path, meta)


def load_validation_genuine(
    labels_path: Path | str = LABELS_PATH,
    val_ids: Iterable[str] | None = None,
    kind: str = "genuine",
    reader_run: ReaderRun | None = None,
) -> list[ValBill]:
    """BillReadings of validation bills of one ``kind`` (default Group_Genuine).

    Ground-truth readings by default; with ``reader_run`` the saved reading of each bill (an all-UNREADABLE
    reading when it is missing or an error). Request time and Seller_Id always come from the labels.
    Refuses any row whose ``split`` column is not ``val``.
    """
    ids = set(read_validation_ids() if val_ids is None else val_ids)
    out: list[ValBill] = []
    with open(labels_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["id"] not in ids:
                continue
            if row["split"] != "val":
                raise SplitAccessError(f"{row['id']} không thuộc tập kiểm định (split={row['split']}).")
            if row["kind"] != kind:
                continue
            gt = json.loads(row["gt"])
            outcome = "ground_truth"
            if reader_run is None:
                reading = _reading_from_gt(gt, json.loads(row["fields"]), int(row["width"]), int(row["height"]))
            else:
                reading, outcome = reader_run.reading_for(row["id"])
            when = _dt.datetime.fromisoformat(gt["datetime"]) + _dt.timedelta(seconds=REQUEST_DELAY_S)
            out.append(ValBill(row["id"], row["seller_id"], when, reading, {k: str(v) for k, v in gt.items()}, outcome))
    return out


def load_ledger(path: Path | str = LEDGER_PATH) -> dict[str, list[LedgerEntry]]:
    """In-memory fake ledger grouped by seller (no expiry in the mock file -> far future)."""
    by_seller: dict[str, list[LedgerEntry]] = {}
    for rec in json.loads(Path(path).read_text(encoding="utf-8")):
        entry = LedgerEntry(
            seller_id=rec["seller_id"],
            txn_id=rec["txn_id"],
            amount_vnd=int(rec["amount_vnd"]),
            datetime=rec["datetime"],
            sender_name=rec["sender_name"],
            receiver_account_last4=rec["receiver_account_last4"],
            brand=rec["brand"],
            expires_at=int(rec.get("expires_at", FAR_FUTURE_EXPIRY)),
        )
        by_seller.setdefault(entry.seller_id, []).append(entry)
    return by_seller


# --------------------------------------------------------------------------- ledger scenarios


def _without_txn_id(fields: dict[str, VerifiedField]) -> dict[str, VerifiedField]:
    out = dict(fields)
    out["txn_id"] = unreadable_field()
    return out


def _status(bill: ValBill, ledger: dict[str, list[LedgerEntry]], *, tolerance_s: int, window_s: int,
            txn_id_readable: bool) -> str:
    entries = ledger.get(bill.seller_id, [])
    fields = bill.reading.fields if txn_id_readable else _without_txn_id(bill.reading.fields)
    exact = None
    txn = fields["txn_id"]
    if txn.status == "READ":
        wanted = matcher.normalize_txn_id(txn.value or "")
        exact = next((e for e in entries if matcher.normalize_txn_id(e.txn_id) == wanted), None)
    decision = matcher.decide_status(
        fields,
        reader_status=bill.reading.reader_status,
        exact_hit=exact,
        entries=[] if exact is not None else entries,
        tolerance_s=tolerance_s,
        window_s=window_s,
    )
    return decision.status


def false_alarm_rate(bills: list[ValBill], ledger: dict[str, list[LedgerEntry]], *, tolerance_s: int,
                     window_s: int, txn_id_readable: bool) -> dict[str, Any]:
    """False-alarm rate: Group_Genuine bills whose Ledger_Status is not ``match`` (15.4)."""
    alarms = [b.bill_id for b in bills
              if _status(b, ledger, tolerance_s=tolerance_s, window_s=window_s,
                         txn_id_readable=txn_id_readable) != "match"]
    n = len(bills)
    return {
        "false_alarms": len(alarms),
        "size": n,
        "rate_percent": round(100.0 * len(alarms) / n, 1) if n else None,
        "_raw_rate": (100.0 * len(alarms) / n) if n else 0.0,
    }


def choose_value(candidates: dict[int, float], default: int, target: float = FALSE_ALARM_TARGET_PCT,
                 *, keep_default_if_unmet: bool = False) -> dict[str, Any]:
    """Apply the choice rule to ``{value: rate_percent}``.

    ``keep_default_if_unmet`` (reader-run lock): when no candidate reaches the target the default is kept.
    """
    passing = sorted(v for v, r in candidates.items() if r <= target)
    if default in passing:
        return {"value": default, "target_reached": True, "rule": "spec_default_reaches_target"}
    if passing:
        return {"value": passing[0], "target_reached": True, "rule": "smallest_value_reaching_target"}
    if keep_default_if_unmet:
        return {"value": default, "target_reached": False, "rule": "default_kept_target_not_met"}
    lowest = min(candidates.values())
    value = min(v for v, r in candidates.items() if r == lowest)
    return {"value": value, "target_reached": False, "rule": "lowest_rate_ties_to_smallest"}


def _sweep(bills, ledger, grid, default, *, vary: str, readable: bool,
           keep_default_if_unmet: bool = False) -> dict[str, Any]:
    rates: dict[int, float] = {}
    detail: dict[str, Any] = {}
    for value in grid:
        tol = value if vary == "tolerance" else DEFAULT_TIME_TOLERANCE_S
        win = value if vary == "window" else DEFAULT_FUZZY_WINDOW_S
        r = false_alarm_rate(bills, ledger, tolerance_s=tol, window_s=win, txn_id_readable=readable)
        rates[value] = r.pop("_raw_rate")
        detail[str(value)] = r
    chosen = choose_value(rates, default, keep_default_if_unmet=keep_default_if_unmet)
    chosen["candidates"] = detail
    chosen["chosen_rate_percent"] = detail[str(chosen["value"])]["rate_percent"]
    return chosen


# --------------------------------------------------------------------------- layout limit


def lock_layout_limit(distances: list[float], group_size: int) -> float | None:
    """(k+1)-th highest genuine distance + 0.0001, 4 decimals, k = floor(1% of group size)."""
    if not distances:
        return None
    k = math.floor(LAYOUT_VIOLATION_SHARE * group_size + 1e-9)
    ordered = sorted(distances, reverse=True)
    pivot = ordered[min(k, len(ordered) - 1)]
    return round(pivot + LAYOUT_MARGIN, 4)


def _genuine_consistency(bills: list[ValBill], limit: Any) -> list[dict]:
    return [evaluate(b.reading, request_time=b.request_time, layout_limit=limit) for b in bills]


def _rule_violation_rates(results: list[dict]) -> dict[str, dict[str, Any]]:
    n = len(results)
    out: dict[str, dict[str, Any]] = {}
    for rule_id in RULE_IDS:
        count = 0
        for r in results:
            for rule in r.get("rules") or []:
                if rule.get("rule") == rule_id and rule.get("applicable") and rule.get("passed") is False:
                    count += 1
                    break
        out[rule_id] = {"violations": count, "percent": round(100.0 * count / n, 1) if n else None}
    return out


# --------------------------------------------------------------------------- negative results


def _negative(scope: str, metric: str, measured: Any, target: str, cause: str, **extra: Any) -> dict[str, Any]:
    record = {"scope": scope, "metric": metric, "measured": measured, "target": target,
              "cause": cause[:CAUSE_MAX_CHARS]}
    record.update(extra)
    return record


def negative_results_from_figures(figures: dict[str, Any], causes: dict[str, str] | None = None) -> list[dict]:
    """Negative results of a measured report (15.7).

    ``figures`` shape::

        {"ledger": {group: {"amount_catch_pct", "match_pct", "false_alarm_pct",
                            "baseline": {same three keys}}},
         "consistency": {"Group_Genuine": {"size": n, "per_rule": {rule: {"percent": p}}}}}

    A missing figure is skipped. ``causes`` maps ``"<group>:<metric>"`` or ``"<rule>"`` to a
    cause text (cut to 300 characters); otherwise a neutral default is stored.
    """
    causes = causes or {}
    out: list[dict] = []

    def cause_for(key: str, default: str) -> str:
        return causes.get(key, default)

    for group, fig in (figures.get("ledger") or {}).items():
        base = fig.get("baseline") or {}
        catch, match, alarm = fig.get("amount_catch_pct"), fig.get("match_pct"), fig.get("false_alarm_pct")
        b_catch, b_match, b_alarm = base.get("amount_catch_pct"), base.get("match_pct"), base.get("false_alarm_pct")
        if group == "Group_F4_Raised_Amount" and catch is not None:
            if catch < 100.0:
                out.append(_negative(group, "amount_catch_pct", catch, "100.0",
                                     cause_for(f"{group}:amount_catch_pct", "Target missed; cause not analysed yet.")))
            if b_catch is not None and not catch > b_catch:
                out.append(_negative(group, "amount_catch_pct_vs_baseline", catch, f"> {b_catch}",
                                     cause_for(f"{group}:baseline", "Not better than Baseline_TxnId_Only."),
                                     baseline=b_catch))
        if group in ("Group_F3_Perfect", "Group_F3_Template_Errors") and match is not None:
            if match > 0.0:
                out.append(_negative(group, "match_pct", match, "0.0",
                                     cause_for(f"{group}:match_pct", "Target missed; cause not analysed yet.")))
            if b_match is not None and not match < b_match:
                out.append(_negative(group, "match_pct_vs_baseline", match, f"< {b_match}",
                                     cause_for(f"{group}:baseline", "Not better than Baseline_TxnId_Only."),
                                     baseline=b_match))
        if group == "Group_Genuine" and alarm is not None:
            if alarm > FALSE_ALARM_TARGET_PCT:
                out.append(_negative(group, "false_alarm_pct", alarm, f"<= {FALSE_ALARM_TARGET_PCT}",
                                     cause_for(f"{group}:false_alarm_pct", "Target missed; cause not analysed yet.")))
            if b_alarm is not None and not alarm < b_alarm:
                out.append(_negative(group, "false_alarm_pct_vs_baseline", alarm, f"< {b_alarm}",
                                     cause_for(f"{group}:baseline", "Not better than Baseline_TxnId_Only."),
                                     baseline=b_alarm))

    genuine = (figures.get("consistency") or {}).get("Group_Genuine") or {}
    for rule_id, item in (genuine.get("per_rule") or {}).items():
        pct = item.get("percent")
        if pct is not None and pct > 1.0:
            out.append(_negative("Group_Genuine", f"rule_violation_pct:{rule_id}", pct, "<= 1.0",
                                 cause_for(rule_id, "Rule violation rate above 1.0% on Group_Genuine."),
                                 group_size=genuine.get("size")))
    return out


# --------------------------------------------------------------------------- calibration


def calibrate(split: str = "val", *, labels_path: Path | str = LABELS_PATH,
              ledger_path: Path | str = LEDGER_PATH, val_ids: Iterable[str] | None = None,
              readings_dir: Path | str | None = None) -> dict[str, Any]:
    """Compute the locked values and validation results. Refuses any split but ``val``.

    ``readings_dir``: a saved reader run (``data/reader-runs/<run_name>``); its readings replace the
    ground-truth ones.
    """
    if split != "val":
        raise SplitAccessError("Chỉ được khóa ngưỡng trên tập kiểm định (val); tập kiểm tra không được dùng.")
    ids = list(read_validation_ids() if val_ids is None else val_ids)
    run = load_reader_run(readings_dir, ids) if readings_dir is not None else None
    real = run is not None
    bills = load_validation_genuine(labels_path, ids, reader_run=run)
    if not bills:
        raise ProtocolError("Không có bill Group_Genuine trong tập kiểm định.")
    ledger = load_ledger(ledger_path)

    tolerance = _sweep(bills, ledger, TIME_TOLERANCE_GRID, DEFAULT_TIME_TOLERANCE_S, vary="tolerance", readable=True,
                       keep_default_if_unmet=real)
    window = _sweep(bills, ledger, FUZZY_WINDOW_GRID, DEFAULT_FUZZY_WINDOW_S, vary="window", readable=False,
                    keep_default_if_unmet=real)

    # Combined rate at the locked values, txn_id READ (the primary path of 15.4).
    combined = false_alarm_rate(bills, ledger, tolerance_s=tolerance["value"], window_s=window["value"],
                                txn_id_readable=True)
    combined.pop("_raw_rate")

    unlimited = _genuine_consistency(bills, None)
    distances = [r["layout_distance"] for r in unlimited if isinstance(r.get("layout_distance"), (int, float))]
    limit = lock_layout_limit(distances, len(bills))
    limited = _genuine_consistency(bills, limit)
    layout_violations = sum(
        1 for r in limited for rule in r["rules"]
        if rule["rule"] == "layout_distance_within_limit" and rule["applicable"] and rule["passed"] is False
    )
    layout_pct = round(100.0 * layout_violations / len(bills), 1)
    per_rule = _rule_violation_rates(limited)

    negatives: list[dict] = []
    for name, sweep, target_desc in (
        ("Time_Tolerance", tolerance, "txn_id READ, Exact_Lookup path"),
        ("Fuzzy_Window", window, "txn_id UNREADABLE, Fuzzy_Lookup path"),
    ):
        if not sweep["target_reached"]:
            negatives.append(_negative(
                "Group_Genuine", f"false_alarm_pct:{name}", sweep["chosen_rate_percent"],
                f"<= {FALSE_ALARM_TARGET_PCT}",
                f"No candidate in the grid reaches the target ({target_desc}); "
                + ("default kept, target not loosened." if real else "lowest-rate value kept.")))
    if real and limit is None:
        negatives.append(_negative(
            "Group_Genuine", "layout_distance_limit", None, "a value from genuine layout distances",
            "No genuine bill has a layout distance in the saved run (all missing, error or unreadable); "
            "no limit locked."))
    if layout_pct > LAYOUT_VIOLATION_SHARE * 100:
        negatives.append(_negative(
            "Group_Genuine", "layout_distance_within_limit_violation_pct", layout_pct, "<= 1.0",
            "Ties in the genuine layout distances put more than 1% of bills above the locked limit."))
    for rule_id, item in per_rule.items():
        if item["percent"] is not None and item["percent"] > 1.0:
            negatives.append(_negative(
                "Group_Genuine", f"rule_violation_pct:{rule_id}", item["percent"], "<= 1.0",
                ("Violation rate on validation Group_Genuine above 1.0% with saved Bill_Reader readings."
                 if real else
                 "Violation rate on validation Group_Genuine above 1.0% with ground-truth fields; "
                 "re-check with real Bill_Reader outputs."), group_size=len(bills)))

    counts = {o: sum(1 for b in bills if b.outcome == o) for o in ("ok", "missing", "reader_error")}
    if real:
        provenance: dict[str, Any] = {
            "input_source": "reader_run",
            "source": run.source,
            "reader_run": {**run.describe(), "genuine_bills": len(bills), "read_ok": counts["ok"],
                           "missing": counts["missing"], "reader_error": counts["reader_error"]},
            "note": ("Calibrated on saved Bill_Reader readings; a missing or error reading is kept as an "
                     "all-UNREADABLE reading. Request time, Seller_Id and ledger as in the ground-truth lock."),
        }
    else:
        provenance = {
            "input_source": INPUT_SOURCE,
            "source": SOURCE_GROUND_TRUTH,
            "note": ("Calibrated on ground-truth field values from labels.csv, not on Bill_Reader output. "
                     "Re-run once real Bill_Reader outputs exist."),
        }

    return {
        **provenance,
        "locked_on": "validation",
        "val_split_file": VAL_SPLIT_FILE,
        "global_seed": GLOBAL_SEED,
        "lock_date": _dt.date.today().isoformat(),
        "request_time_rule": f"bill datetime + {REQUEST_DELAY_S} s",
        "group_sizes": {"Group_Genuine": len(bills)},
        "choice_rule": (("Spec default if it reaches the target; else the smallest value that reaches it; "
                         "else the default is kept and a negative result is recorded.") if real else
                        ("Spec default if it reaches the target; else the smallest value that reaches it; "
                         "else the lowest rate, ties to the smallest value.")),
        "values": {
            "LEDGER_TXN_TIME_TOLERANCE_S": tolerance["value"],
            "LEDGER_FUZZY_WINDOW_S": window["value"],
            "LAYOUT_DISTANCE_LIMIT": limit,
        },
        "false_alarm_target_percent": FALSE_ALARM_TARGET_PCT,
        "time_tolerance": tolerance,
        "fuzzy_window": window,
        "false_alarm_at_locked_values": combined,
        "layout_distance_limit": {
            "value": limit,
            "k": math.floor(LAYOUT_VIOLATION_SHARE * len(bills) + 1e-9),
            "distances_n": len(distances),
            "violations": layout_violations,
            "violation_percent": layout_pct,
        },
        "genuine_rule_violations_at_locked_limit": per_rule,
        "negative_results": negatives,
    }


# --------------------------------------------------------------------------- writing


def _read_results(path: Path) -> dict[str, Any]:
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ProtocolError(f"{path} phải chứa một đối tượng JSON.")
    return data


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_validation_lock(lock: dict[str, Any], results_path: Path | str | None = None) -> None:
    """Write ``ledger_reconcile.validation_lock``, keeping every other key. Refused once the
    test run is recorded (values are locked before the test split runs)."""
    path = Path(results_path) if results_path is not None else RESULTS_PATH
    if LedgerTestRunGuard(path).is_used():
        raise ProtocolError("Tập kiểm tra đã chạy; không được đổi giá trị đã khóa.")
    data = _read_results(path)
    section = data.get(RESULTS_KEY)
    if not isinstance(section, dict):
        section = {}
    section[LOCK_KEY] = lock
    data[RESULTS_KEY] = section
    _atomic_write(path, data)


def _is_ground_truth_lock(lock: dict[str, Any]) -> bool:
    return lock.get("source") == SOURCE_GROUND_TRUTH or lock.get("input_source") == INPUT_SOURCE


def attach_previous_lock(lock: dict[str, Any], results_path: Path | str | None = None) -> dict[str, Any]:
    """Add ``previous_ground_truth_lock`` and ``change`` (old and new value of each locked parameter)."""
    path = Path(results_path) if results_path is not None else RESULTS_PATH
    section = _read_results(path).get(RESULTS_KEY)
    old = section.get(LOCK_KEY) if isinstance(section, dict) else None
    previous = None
    if isinstance(old, dict):
        if _is_ground_truth_lock(old):
            previous = {k: old[k] for k in PREVIOUS_LOCK_KEYS if k in old}
        else:
            previous = old.get("previous_ground_truth_lock")
    old_values = (previous or {}).get("values") or {}
    lock["previous_ground_truth_lock"] = previous
    lock["change"] = {
        key: {"old": old_values.get(key), "new": new, "changed": old_values.get(key) != new}
        for key, new in lock["values"].items()
    }
    return lock


def lock_on_validation(results_path: Path | str | None = None, *, readings_dir: Path | str | None = None,
                       **kwargs: Any) -> dict[str, Any]:
    lock = calibrate("val", readings_dir=readings_dir, **kwargs)
    if readings_dir is not None:
        attach_previous_lock(lock, results_path)
    write_validation_lock(lock, results_path)
    return lock


def record_test_run(group_sizes: dict[str, int], figures: dict[str, Any] | None = None,
                    negative_results: list[dict] | None = None, *, global_seed: int | str = GLOBAL_SEED,
                    run_date: str | _dt.date | None = None,
                    results_path: Path | str | None = None) -> dict[str, Any]:
    """After the single test run: write GLOBAL_SEED, run date, group sizes, figures and every
    negative result. Does not run any evaluation. Refuses a second completed run."""
    payload = dict(figures or {})
    payload["negative_results"] = list(negative_results or [])
    return LedgerTestRunGuard(results_path).record_completed(
        global_seed, group_sizes, payload, run_date=run_date)


def render_summary(lock: dict[str, Any]) -> str:
    """Old and new values, the counts and how to apply the new values (nothing is applied here)."""
    lines = [f"Source: {lock.get('source')}"]
    run = lock.get("reader_run")
    if run:
        lines.append(f"Run: {run['run_name']} ({run['date']}), model {run['model_id']}, "
                     f"prompts sha256 {run['prompts_sha256']}")
        lines.append(f"Group_Genuine bills: {run['genuine_bills']}, read ok: {run['read_ok']}, "
                     f"missing: {run['missing']}, reader_error: {run['reader_error']}")
    change = lock.get("change") or {k: {"old": None, "new": v} for k, v in lock["values"].items()}
    lines.append("Parameter | old (ground truth) | new")
    for key, item in change.items():
        lines.append(f"{key} | {item['old']} | {item['new']}")
    far = lock["false_alarm_at_locked_values"]
    lines.append(f"False alarm at the new values: {far['false_alarms']} of {far['size']} ({far['rate_percent']}%)")
    for neg in lock.get("negative_results", []):
        lines.append(f"Negative result: {neg['metric']} measured {neg['measured']}, target {neg['target']}")
    if run:
        vals = lock["values"]
        params = " ".join(f"{SAM_PARAMETERS[k]}={vals[k]}" for k in SAM_PARAMETERS if vals.get(k) is not None)
        lines += [
            "Not applied. To apply after review: set the same values as the defaults of "
            "LedgerTxnTimeToleranceS, LedgerFuzzyWindowS and LayoutDistanceLimit in aws/template.yaml "
            "(and *_DEFAULT in src/soibill/config.py), or deploy with:",
            f"  sam deploy --parameter-overrides {params}",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Lock ledger and layout parameters on the validation split.")
    ap.add_argument("--readings-dir", type=Path, default=None,
                    help="saved reader run data/reader-runs/<run_name>; default: ground-truth readings")
    ap.add_argument("--results", type=Path, default=None, help="default: data/metrics/evaluation-results.json")
    args = ap.parse_args(argv)
    try:
        lock = lock_on_validation(args.results, readings_dir=args.readings_dir)
    except (ProtocolError, SplitAccessError, OSError, ValueError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(render_summary(lock))
    return 0


if __name__ == "__main__":  # lock on the validation split only
    sys.exit(main())
