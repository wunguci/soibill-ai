"""Reports from a saved reader run (bill-reader task 13.2).

    python -m soibill.bill_reader.evaluation.run_report data/reader-runs/<run_name>

Reads ``<id>.json`` files written by ``batch_run run`` (no AWS calls), prints a short Markdown summary and
writes the aggregate figures under ``bill_reader.val_runs.<run_name>`` of
``data/metrics/evaluation-results.json``. Other keys of that file are kept as they are.

Accuracy comes from the validation split only and is not the reported test figure. The written
section holds aggregate numbers and per-key accuracies: no OCR text, names or account numbers.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

from soibill.bill_reader.evaluation import metrics, performance
from soibill.bill_reader.evaluation.protocol import SplitAccessError, read_validation_ids
from soibill.bill_reader.models import (
    READER_STATUS_EXTRACTOR_UNAVAILABLE,
    BillReading,
    all_unreadable_fields,
)
from soibill.utils.json_utils import reading_from_dict

REPO_ROOT = Path(__file__).resolve().parents[4]
LABELS_REL = Path("data") / "soibill-vn" / "generated" / "labels.csv"
SPLITS_REL = Path("data") / "splits"
RESULTS_REL = Path("data") / "metrics" / "evaluation-results.json"
VAL_LABEL = "validation (not the reported test figure)"


class RunReportError(Exception):
    """Bad input; the message is safe to print."""


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def failed_reading() -> BillReading:
    """Stand-in for a bill the reader did not return: every field UNREADABLE."""
    return BillReading(all_unreadable_fields(), [], reader_status=READER_STATUS_EXTRACTOR_UNAVAILABLE)


def load_record(run_dir: Path | str, bill_id: str) -> dict[str, Any] | None:
    path = Path(run_dir) / f"{bill_id}.json"
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def reading_from_record(rec: dict[str, Any] | None) -> BillReading:
    """BillReading of a saved record; missing, error or malformed records give ``failed_reading()``."""
    if not rec or rec.get("status") != "ok" or not isinstance(rec.get("response"), dict):
        return failed_reading()
    try:
        return reading_from_dict(rec["response"])
    except (KeyError, TypeError, ValueError):
        return failed_reading()


def load_saved_reading(run_dir: Path | str, bill_id: str) -> BillReading:
    return reading_from_record(load_record(run_dir, bill_id))


def saved_run_reader(run_dir: Path | str):
    """Reader for ``regression.py``: maps an image path to ``<run_dir>/<image stem>.json``."""

    def reader(image: Path) -> BillReading:
        return load_saved_reading(run_dir, Path(image).stem)

    reader.offline = True  # type: ignore[attr-defined]  # images need not exist locally
    return reader


def load_run(run_dir: Path | str, order: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Saved records in run order: ``order`` first (val.txt order), then any other ids sorted."""
    d = Path(run_dir)
    if not d.is_dir():
        raise RunReportError(f"không thấy thư mục chạy {d}")
    names = {p.stem for p in d.glob("*.json") if p.name != "run.json"}
    ids = [i for i in order if i in names]
    ids += sorted(names - set(ids))
    records = []
    for i in ids:
        rec = load_record(d, i)
        if rec is not None:
            rec.setdefault("id", i)
            records.append(rec)
    return records


# --------------------------------------------------------------------------
# Latency
# --------------------------------------------------------------------------


def p50_nearest_rank(values: Iterable[float]) -> float | None:
    xs = sorted(values)
    if not xs:
        return None
    return xs[max(math.ceil(0.5 * len(xs)), 1) - 1]


def _stats(values: list[float]) -> dict[str, Any]:
    return {
        "n": len(values),
        "p50": p50_nearest_rank(values),
        "p95": performance.p95_nearest_rank(values),
    }


def _total_ms(rec: dict[str, Any]) -> float | None:
    resp = rec.get("response")
    t = resp.get("timings_ms") if isinstance(resp, dict) else None
    v = t.get("total") if isinstance(t, dict) else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def latency_report(records: list[dict[str, Any]]) -> dict[str, Any]:
    """p50/p95 of client wall time and ``timings_ms.total``, warm and cold apart.

    The first call in run order is excluded as warm-up. Error records have no reader timing and are
    left out of the ``total`` figures; their client time is still counted.
    """
    warmup, measured = records[:1], records[1:]
    out: dict[str, Any] = {"warmup_excluded": len(warmup), "measured": len(measured)}
    for group, cold in (("warm", False), ("cold", True)):
        recs = [r for r in measured if bool(r.get("cold")) is cold]
        client = [r["client_ms"] for r in recs if isinstance(r.get("client_ms"), (int, float))]
        total = [t for t in (_total_ms(r) for r in recs) if t is not None]
        out[group] = {"client_ms": _stats(client), "total_ms": _stats(total)}
    p95 = out["warm"]["total_ms"]["p95"]
    out["p95_total_warm_target_ms"] = performance.P95_TARGET_MS
    out["p95_total_warm_pass"] = (
        p95 is not None
        and out["warm"]["total_ms"]["n"] >= performance.MIN_WARM_RUNS
        and p95 <= performance.P95_TARGET_MS
    )
    return out


# --------------------------------------------------------------------------
# Accuracy (validation only)
# --------------------------------------------------------------------------


def load_val_labels(root: Path, ids: Iterable[str]) -> dict[str, dict[str, str | None]]:
    """Labels (``gt`` column) of the given val ids. Ids outside val.txt are refused."""
    val = set(read_validation_ids(root / SPLITS_REL))
    wanted = list(ids)
    outside = [i for i in wanted if i not in val]
    if outside:
        raise RunReportError(f"{len(outside)} mã không thuộc tập kiểm định (val), ví dụ {outside[0]}.")
    path = root / LABELS_REL
    if not path.is_file():
        raise RunReportError(f"không tìm thấy {path}")
    want = set(wanted)
    labels: dict[str, dict[str, str | None]] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["id"] in want and row.get("split") == "val":
                labels[row["id"]] = json.loads(row["gt"])
    return labels


def accuracy_report(records: list[dict[str, Any]], labels: dict[str, dict[str, str | None]]) -> dict[str, Any]:
    readings = {r["id"]: reading_from_record(r) for r in records if r["id"] in labels}
    # bills without a saved record count as reading failures
    for bill in labels:
        readings.setdefault(bill, failed_reading())
    rep = metrics.build_report(readings, {}, labels)
    fv = rep["fabricated_value_rate"]
    return {
        "split": VAL_LABEL,
        "n_bills": rep["n_bills"],
        "n_reading_failures": sum(1 for r in readings.values() if r.reader_status != "OK"),
        "field_accuracy": {k: v["bill_reader"] for k, v in rep["field_accuracy"].items()},
        "field_accuracy_folded": {
            k: v["bill_reader_folded"] for k, v in rep["field_accuracy"].items() if "bill_reader_folded" in v
        },
        "fabricated_value_rate": {
            "percent": fv["percent"],
            "violations": fv["violations"],
            "read_fields": fv["read_fields"],
        },
    }


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def build_section(run_dir: Path, root: Path) -> dict[str, Any]:
    val_ids = read_validation_ids(root / SPLITS_REL)
    records = load_run(run_dir, val_ids)
    if not records:
        raise RunReportError(f"{run_dir} không có bản đọc nào.")
    labels = load_val_labels(root, val_ids)
    meta: dict[str, Any] = {}
    try:
        raw = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        for k in ("date", "function", "model_id", "memory_mb", "prompts_sha256", "GLOBAL_SEED",
                  "postprocess_applied"):
            if k in raw:
                meta[k] = raw[k]
    except (OSError, ValueError):
        pass
    return {
        "run": meta,
        "n_records": len(records),
        "n_error": sum(1 for r in records if r.get("status") != "ok"),
        "latency": latency_report(records),
        "accuracy": accuracy_report(records, labels),
    }


def write_section(results_path: Path, run_name: str, section: dict[str, Any]) -> None:
    """Set ``bill_reader.val_runs.<run_name>``; every other key is kept. Atomic replace."""
    data: dict[str, Any] = {}
    if results_path.is_file():
        data = json.loads(results_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RunReportError(f"{results_path} không phải đối tượng JSON.")
    br = data.setdefault("bill_reader", {})
    br.setdefault("val_runs", {})[run_name] = section
    results_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=results_path.parent, prefix=".eval-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, results_path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _f(v: Any) -> str:
    return "n/a" if v is None else (f"{v:.1f}" if isinstance(v, float) else str(v))


def render_markdown(run_name: str, section: dict[str, Any]) -> str:
    lat, acc = section["latency"], section["accuracy"]
    lines = [
        f"# Saved run {run_name}",
        "",
        f"Records: {section['n_records']} ({section['n_error']} errors). "
        f"First call excluded as warm-up: {lat['warmup_excluded']}.",
        "",
        "## Latency (ms)",
        "",
        "| Group | Measure | n | p50 | p95 |",
        "|---|---|---|---|---|",
    ]
    for g in ("warm", "cold"):
        for m, name in (("client_ms", "client wall time"), ("total_ms", "timings_ms.total")):
            s = lat[g][m]
            lines.append(f"| {g} | {name} | {s['n']} | {_f(s['p50'])} | {_f(s['p95'])} |")
    lines += [
        "",
        f"Warm p95 of timings_ms.total against {lat['p95_total_warm_target_ms']} ms: "
        + ("PASS" if lat["p95_total_warm_pass"] else "not met or too few warm runs (target unchanged)."),
        "",
        f"## Field accuracy: {acc['split']}",
        "",
        f"Bills: {acc['n_bills']}, reading failures: {acc['n_reading_failures']}.",
        "",
        "| Field_Key | Accuracy (exact) | Accuracy (folded: no diacritics, ratio >= 0.90) |",
        "|---|---|---|",
    ]
    folded = acc.get("field_accuracy_folded", {})
    for k, v in acc["field_accuracy"].items():
        fv_ = folded.get(k)
        fcell = "" if k not in folded else ("n/a" if fv_ is None else f"{fv_:.1f}%")
        lines.append(f"| {k} | {'n/a' if v is None else f'{v:.1f}%'} | {fcell} |")
    fv = acc["fabricated_value_rate"]
    lines += ["", f"Fabricated_Value_Rate: {fv['percent']:.2f}% ({fv['violations']} of {fv['read_fields']} READ fields, target 0)."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", type=Path, help="data/reader-runs/<run_name>")
    ap.add_argument("--root", type=Path, default=REPO_ROOT)
    ap.add_argument("--results", type=Path, default=None, help="default: <root>/data/metrics/evaluation-results.json")
    ap.add_argument("--no-write", action="store_true", help="print only; do not touch evaluation-results.json")
    args = ap.parse_args(argv)
    root = args.root.resolve()
    run_dir = args.run_dir if args.run_dir.is_absolute() else Path.cwd() / args.run_dir
    try:
        section = build_section(run_dir, root)
        if not args.no_write:
            write_section(args.results or root / RESULTS_REL, run_dir.name, section)
    except (RunReportError, SplitAccessError, OSError, ValueError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(render_markdown(run_dir.name, section))
    return 0


if __name__ == "__main__":
    sys.exit(main())
