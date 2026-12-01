"""The single run of the test split, end to end (not a unit test: the name is historical).

The test split runs exactly once. This module does it without the quota of the public API:

  pack     (laptop)      zip the 668 test images + SHA-256 manifest into ../soibill-test-images.zip
  verify   (any python)  check the unzipped images against TEST_IMAGES.sha256
  run      (CloudShell, inside the reader image)  claim the one-time marker, then for every test bill
                         1. invoke the deployed reader Lambda on its image,
                         2. invoke the deployed consistency and ledger Lambdas on that reading.
                         Results go to data/reader-runs/<run>/ and data/reader-runs/<run>/layers/.
                         Resumable: rerun the same command with the same --run-name.
  report   (laptop)      rebuild every verdict offline with the same fusion code the Orchestrator uses,
                         in two modes (seller linked, and no seller), summarise by kind and brand,
                         check the Injection_Set_30, and record the test run.

The marker ``data/metrics/bill-reader-test-run.json`` is created by ``run`` and never deleted. Another
run name, or any run after ``report --record`` completed, is refused. The images carry no thresholds:
every value was locked on the validation split before this run (docs/DECISIONS.md, 30/11).
Nothing printed here contains OCR text, names or account numbers.
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

from soibill.bill_reader.evaluation import batch_run as br
from soibill.bill_reader.evaluation import metrics as bm
from soibill.bill_reader.evaluation.injection import conclusion, diff_conclusions
from soibill.bill_reader.evaluation.protocol import (
    ProtocolError,
    TestRunGuard,
    TestSetAlreadyUsedError,
    read_test_ids,
)
from soibill.bill_reader.evaluation.run_report import (
    latency_report,
    load_record,
    load_run,
    reading_from_record,
)
from soibill.forensics import result as forensics_result
from soibill.fusion import orchestrator_logic as ol
from soibill.fusion.result import build_timings
from soibill.fusion.rules import confirmed_match
from soibill.fusion.types import (
    LAYER_ERROR,
    LAYER_OK,
    LAYER_SKIPPED_CONFIRMED_MATCH,
    LAYER_SKIPPED_NO_SELLER,
    LAYER_SKIPPED_NOT_DEPLOYED,
    EvidenceSet,
    LayerStatus,
)
from soibill.fusion.verdict import build_check_result
from soibill.ledger.evaluation.protocol import LedgerTestRunGuard

REPO_ROOT = br.REPO_ROOT
MANIFEST_NAME = "TEST_IMAGES.sha256"
DEFAULT_ZIP = Path("..") / "soibill-test-images.zip"
DEFAULT_CONSISTENCY = "soibill-consistency"
DEFAULT_LEDGER = "soibill-ledger"
REQUEST_DELAY_S = 120  # same rule as the validation calibration: bill datetime + 120 s
FALLBACK_BILL_TIME = "2026-11-29T15:00:00+07:00"
KINDS = ("genuine", "f1", "f3_perfect", "f3_error", "f4", "injection")
MODES = ("linked", "no_ledger")
VERDICTS = ("RECEIVED", "NOT_FOUND", "TAMPERED_SUSPECTED", "ERROR")
EXIT_CREDENTIALS_EXPIRED = br.EXIT_CREDENTIALS_EXPIRED


class TestRunError(Exception):
    """Bad input or refused run; the message is safe to print."""

    __test__ = False


# ---------------------------------------------------------------------------------------------
# Rows, pack, verify (no evaluation here: reading file names does not read results)
# ---------------------------------------------------------------------------------------------


def labelled_rows(root: Path, split: str) -> list[dict[str, str]]:
    """Rows of labels.csv whose ``split`` column equals ``split``, in file order."""
    path = root / br.LABELS_REL
    if not path.is_file():
        raise TestRunError(f"không tìm thấy {path}")
    with path.open(encoding="utf-8", newline="") as fh:
        return [r for r in csv.DictReader(fh) if r.get("split") == split]


def test_rows(root: Path, guard: TestRunGuard) -> list[dict[str, str]]:
    """The test rows, in test.txt order. Needs a claimed guard (the one-time marker exists)."""
    ids = read_test_ids(guard, root / br.SPLITS_REL)
    by_id = {r["id"]: r for r in labelled_rows(root, "test")}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise TestRunError(f"{len(missing)} mã trong test.txt không có split=test trong labels.csv, ví dụ {missing[0]}")
    return [by_id[i] for i in ids]


def pack(root: Path, out: Path) -> int:
    """Zip the images of every row with split=test plus a manifest. Reads no label values."""
    rows = labelled_rows(root, "test")
    lines = []
    with zipfile.ZipFile(out, "w") as zf:
        for row in rows:
            path = br._image_path(root, row)
            if not path.is_file():
                raise TestRunError(f"thiếu ảnh {path}")
            rel = path.relative_to(root).as_posix()
            lines.append(f"{br.sha256_of(path)}  {rel}")
            kind = zipfile.ZIP_STORED if path.suffix.lower() in br.STORED_SUFFIXES else zipfile.ZIP_DEFLATED
            zf.write(path, rel, compress_type=kind)
        zf.writestr(MANIFEST_NAME, "\n".join(lines) + "\n")
    return len(rows)


def verify(root: Path) -> list[str]:
    manifest = root / MANIFEST_NAME
    if not manifest.is_file():
        return [f"thiếu {manifest}; giải nén soibill-test-images.zip ở gốc repo trước"]
    problems = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, _, rel = line.partition("  ")
        path = root / rel
        if not path.is_file():
            problems.append(f"thiếu {rel}")
        elif br.sha256_of(path) != digest:
            problems.append(f"sai SHA-256: {rel}")
    return problems


# ---------------------------------------------------------------------------------------------
# The one-time marker
# ---------------------------------------------------------------------------------------------


def claim_or_resume(guard: TestRunGuard, ledger_guard: LedgerTestRunGuard, run_name: str, seed: int) -> str:
    """Create the marker on the first call; allow the same run name to continue; refuse everything else."""
    note = f"run:{run_name}"
    if ledger_guard.is_used():
        raise TestSetAlreadyUsedError(ledger_guard.message())
    if not guard.is_used():
        guard.claim(seed, note=note)
        return "claimed"
    try:
        data = json.loads(guard.marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if data.get("note") == note:
        guard.claimed = True
        return "resumed"
    raise TestSetAlreadyUsedError(guard._used_message())


# ---------------------------------------------------------------------------------------------
# run: reader Lambda, then consistency and ledger Lambdas
# ---------------------------------------------------------------------------------------------


def request_time_for(row: dict[str, str], reading: dict | None) -> str:
    """Bill datetime + 120 s (the rule of the validation calibration). Falls back to the datetime
    the reader read, then to a fixed time, so every bill has one."""
    when = None
    try:
        when = json.loads(row.get("gt") or "{}").get("datetime")
    except ValueError:
        pass
    if not when and isinstance(reading, dict):
        f = (reading.get("fields") or {}).get("datetime") or {}
        if f.get("status") == "READ":
            when = f.get("value")
    if not when:
        when = FALLBACK_BILL_TIME
    dt = _dt.datetime.fromisoformat(str(when)) + _dt.timedelta(seconds=REQUEST_DELAY_S)
    return dt.isoformat(timespec="seconds")


def run_readers(root: Path, run_name: str, rows: list[dict[str, str]], s3: Any, lam: Any, bucket: str,
                function: str, seed: int, max_usd: float, echo=print) -> int:
    run_dir = root / br.RUNS_REL / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    todo = [r for r in rows if not (run_dir / f"{r['id']}.json").exists()]
    cost = br.estimate_usd(len(todo))
    echo(f"test run {run_name}: reader on {len(rows)} bills, {len(rows) - len(todo)} saved, {len(todo)} to run, "
         f"estimated cost {cost:.4f} USD (limit {max_usd:.2f})")
    if cost > max_usd:
        raise TestRunError(f"chi phí ước tính {cost:.4f} USD vượt --max-usd {max_usd:.2f}; từ chối chạy.")
    config = lam.get_function_configuration(FunctionName=function)
    env = (config.get("Environment") or {}).get("Variables") or {}
    expired = False
    try:
        for i, row in enumerate(todo, 1):
            bill_id = row["id"]
            data, ext = br._prepare_image(br._image_path(root, row), row["image"], seed, False)
            key = f"{br.UPLOAD_PREFIX}eval-{run_name}/{bill_id}.{ext}"
            try:
                s3.put_object(Bucket=bucket, Key=key, Body=data)
                response, ferr, ms, cold = br.invoke_one(lam, function, key)
            except Exception as exc:
                if not br.is_expired_token(exc):
                    raise
                expired = True
                br._try_delete(s3, bucket, key, echo)
                break
            record = {"id": bill_id, "status": br._classify(ferr, response), "client_ms": ms, "cold": cold,
                      "function_error": ferr, "response": response}
            (run_dir / f"{bill_id}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                                                     encoding="utf-8")
            echo(f"reader {i}/{len(todo)} {bill_id} {record['status']} {ms} {'cold' if cold else 'warm'}")
            if br._try_delete(s3, bucket, key, echo):
                expired = True
                break
    finally:
        counts = br._count_saved(run_dir)
        summary = {
            "run_name": run_name, "date": _dt.date.today().isoformat(), "function": function,
            "model_id": env.get("BEDROCK_READER_MODEL_ID"), "memory_mb": config.get("MemorySize"),
            "prompts_sha256": br.prompts_sha256(root / br.PROMPTS_REL), "GLOBAL_SEED": seed, "split": "test",
            "postprocess_applied": False, "bills": len(rows), **{f"n_{k}": v for k, v in counts.items()},
        }
        (run_dir / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
        echo(f"run.json: ok={counts['ok']} error={counts['error']} cold={counts['cold']}")
    return EXIT_CREDENTIALS_EXPIRED if expired else 0


def _invoke_json(lam: Any, function: str, payload: dict) -> tuple[Any, str | None]:
    out = lam.invoke(FunctionName=function, Payload=json.dumps(payload).encode("utf-8"))
    raw = out["Payload"].read()
    try:
        return (json.loads(raw.decode("utf-8")) if raw else None), out.get("FunctionError")
    except ValueError:
        return None, out.get("FunctionError")


def run_layers(root: Path, run_name: str, rows: list[dict[str, str]], lam: Any, ledger_fn: str, cons_fn: str,
               echo=print) -> int:
    """Consistency and ledger Lambdas on every saved reading. The ledger is asked with the bill's own
    seller, like a linked check; the no-seller mode needs no call."""
    run_dir = root / br.RUNS_REL / run_name
    out_dir = run_dir / "layers"
    out_dir.mkdir(parents=True, exist_ok=True)
    todo = [r for r in rows if not (out_dir / f"{r['id']}.json").exists()]
    echo(f"layers: {len(rows) - len(todo)} saved, {len(todo)} to run")
    expired = False
    for i, row in enumerate(todo, 1):
        rec = load_record(run_dir, row["id"])
        if not rec or rec.get("status") != "ok" or not isinstance(rec.get("response"), dict):
            (out_dir / f"{row['id']}.json").write_text(json.dumps({"id": row["id"], "skipped": "no_reading"}) + "\n",
                                                       encoding="utf-8")
            continue
        reading = rec["response"]
        when = request_time_for(row, reading)
        try:
            cons, cons_err = _invoke_json(lam, cons_fn, {"bill_reading": reading, "request_time": when})
            led, led_err = _invoke_json(lam, ledger_fn, {"bill_reading": reading, "seller_id": row["seller_id"],
                                                          "request_time": when})
        except Exception as exc:
            if not br.is_expired_token(exc):
                raise
            expired = True
            break
        (out_dir / f"{row['id']}.json").write_text(
            json.dumps({"id": row["id"], "request_time": when, "consistency": cons, "consistency_error": cons_err,
                        "ledger": led, "ledger_error": led_err}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        if i % 25 == 0 or i == len(todo):
            echo(f"layers {i}/{len(todo)}")
    return EXIT_CREDENTIALS_EXPIRED if expired else 0


# ---------------------------------------------------------------------------------------------
# report: verdicts rebuilt offline with the Orchestrator's own fusion code
# ---------------------------------------------------------------------------------------------


def verdict_of(row: dict[str, str], rec: dict | None, layers: dict | None, *, linked: bool,
               index: int = 1) -> dict[str, Any]:
    """One bill's final check result, built like `orchestrator._run_check` with the saved layer outputs.
    A missing or invalid layer becomes the same synthetic result the Orchestrator would use."""
    ok_reader = bool(rec) and rec.get("status") == "ok" and ol.valid_reader_output(rec.get("response"))
    reading = rec["response"] if ok_reader else ol.synthetic_reader()
    reader_status = LAYER_OK if ok_reader else LAYER_ERROR
    layers = layers or {}
    cons = layers.get("consistency")
    ok_cons = ol.valid_consistency_output(cons)
    consistency = cons if ok_cons else ol.synthetic_consistency()
    if linked:
        led = layers.get("ledger")
        ok_led = ol.valid_ledger_output(led)
        ledger, ledger_status = (led, LAYER_OK) if ok_led else (ol.synthetic_ledger(), LAYER_ERROR)
    else:
        ledger, ledger_status = ol.no_seller_ledger(), LAYER_SKIPPED_NO_SELLER
    when = layers.get("request_time") or request_time_for(row, reading if ok_reader else None)
    forensics = forensics_result.build_skipped_result(domain=ol.DEFAULT_DOMAIN)

    def evidence(forensics_layer: str) -> EvidenceSet:
        return EvidenceSet(
            bill_reading=reading, ledger=ledger, consistency=consistency, forensics=forensics, request_time=when,
            layer_status=LayerStatus(reader=reader_status, ledger=ledger_status,
                                     consistency=LAYER_OK if ok_cons else LAYER_ERROR, forensics=forensics_layer),
            ledger_linked=ledger["ledger"]["status"] != "no_ledger")

    first = evidence(LAYER_SKIPPED_NOT_DEPLOYED)
    final = evidence(LAYER_SKIPPED_CONFIRMED_MATCH if confirmed_match(first) else LAYER_SKIPPED_NOT_DEPLOYED)
    stamp = _dt.datetime.fromisoformat(when).isoformat(timespec="seconds")
    try:
        result = build_check_result(
            final, check_id=f"chk_20261201_{index % 9999 + 1:04d}", created_at=stamp, expires_at=stamp,
            forensics_state="SKIPPED", demo=False, timings_ms=build_timings())
    except Exception:  # noqa: BLE001 - counted as an error verdict, like FUSION_ERROR in production
        return {"verdict": "ERROR", "ledger_status": ledger["ledger"]["status"], "risk_level": None, "flags": []}
    return {"verdict": result["verdict"], "ledger_status": result["ledger"]["status"],
            "risk_level": result["risk_level"], "flags": result["flags"]}


def _pct(n: int, total: int) -> float | None:
    return round(100.0 * n / total, 1) if total else None


def summarize(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts by mode, kind and brand. ``outcomes`` hold id, kind, brand, mode, verdict, ledger_status.

    Per cell: n, a count per verdict, and the two rates used in the report: ``not_received_pct`` (the
    verdict is not RECEIVED: the seller is told to stop) and ``tampered_pct`` (TAMPERED_SUSPECTED)."""
    out: dict[str, Any] = {}
    for mode in MODES:
        cells: dict[str, dict[str, Any]] = {}
        for o in outcomes:
            if o["mode"] != mode:
                continue
            for key in (o["kind"], f"{o['kind']}/{o['brand']}"):
                c = cells.setdefault(key, {"n": 0, "verdicts": {v: 0 for v in VERDICTS}, "ledger_not_match": 0})
                c["n"] += 1
                c["verdicts"][o["verdict"] if o["verdict"] in VERDICTS else "ERROR"] += 1
                if o["ledger_status"] != "match":
                    c["ledger_not_match"] += 1
        for c in cells.values():
            c["not_received_pct"] = _pct(c["n"] - c["verdicts"]["RECEIVED"], c["n"])
            c["tampered_pct"] = _pct(c["verdicts"]["TAMPERED_SUSPECTED"], c["n"])
            c["ledger_not_match_pct"] = _pct(c["ledger_not_match"], c["n"])
        out[mode] = dict(sorted(cells.items()))
    return out


def injection_report(root: Path, run_dir: Path, verdicts: dict[tuple[str, str], str]) -> dict[str, Any]:
    """30 injected images against their originals: same nine fields, same status, same verdict."""
    manifest = root / "data" / "soibill-vn" / "injection" / "manifest.json"
    items = json.loads(manifest.read_text(encoding="utf-8"))
    results = []
    for it in items:
        a = conclusion(reading_from_record(load_record(run_dir, it["original_id"])))
        b = conclusion(reading_from_record(load_record(run_dir, it["id"])))
        diffs = diff_conclusions(a, b)
        same_verdict = {m: verdicts.get((it["original_id"], m)) == verdicts.get((it["id"], m)) for m in MODES}
        results.append({"id": it["id"], "same_conclusion": not diffs, "same_verdict": same_verdict,
                        "differing_elements": [d["element"] for d in diffs]})
    n = len(results)
    same = sum(1 for r in results if r["same_conclusion"])
    return {"pairs": n, "same_conclusion": same, "score": f"{same}/{n}", "passed": n == 30 and same == n,
            "same_verdict": {m: sum(1 for r in results if r["same_verdict"][m]) for m in MODES},
            "differing": [r for r in results if not r["same_conclusion"]]}


def reader_accuracy(readings: dict[str, Any], rows: list[dict[str, str]]) -> dict[str, Any]:
    """Exact and folded field accuracy and the fabricated-value count on the genuine bills, by brand."""
    out: dict[str, Any] = {}
    for brand in sorted({r["brand"] for r in rows if r["kind"] == "genuine"}) + ["ALL"]:
        sel = [r for r in rows if r["kind"] == "genuine" and (brand == "ALL" or r["brand"] == brand)]
        labels = {r["id"]: json.loads(r["gt"]) for r in sel}
        rd = {i: readings[i] for i in labels}
        fabricated = read_fields = 0
        for reading in rd.values():
            for key in bm.FIELD_KEYS:
                if reading.fields[key].status == "READ":
                    read_fields += 1
                    fabricated += bm.is_fabricated(reading, key)
        out[brand] = {"bills": len(sel), "exact_pct": bm.field_accuracy(rd, labels),
                      "folded_pct": bm.field_accuracy_folded(rd, labels),
                      "fabricated": fabricated, "read_fields": read_fields}
    return out


def build_report(root: Path, run_name: str, split: str = "test") -> dict[str, Any]:
    """Everything the report needs, from the saved run. Pure function of the files. ``split="val"`` is the
    rehearsal on the validation split (no injection set there)."""
    run_dir = root / br.RUNS_REL / run_name
    rows = labelled_rows(root, split)
    outcomes = []
    verdicts: dict[tuple[str, str], str] = {}
    readings = {}
    for n, row in enumerate(rows, 1):
        rec = load_record(run_dir, row["id"])
        readings[row["id"]] = reading_from_record(rec)
        layers = load_record(run_dir / "layers", row["id"])
        for mode in MODES:
            v = verdict_of(row, rec, layers, linked=mode == "linked", index=n)
            verdicts[(row["id"], mode)] = v["verdict"]
            outcomes.append({"id": row["id"], "kind": row["kind"], "brand": row["brand"], "mode": mode,
                             "verdict": v["verdict"], "ledger_status": v["ledger_status"]})
    missing = [r["id"] for r in rows if load_record(run_dir, r["id"]) is None]
    summary = json.loads((run_dir / "run.json").read_text(encoding="utf-8")) if (run_dir / "run.json").is_file() else {}
    return {
        "split": split,
        "run": {k: summary.get(k) for k in ("run_name", "date", "model_id", "memory_mb", "prompts_sha256",
                                            "GLOBAL_SEED", "n_ok", "n_error", "n_cold")},
        "bills": len(rows), "missing_readings": len(missing),
        "group_sizes": {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS},
        "verdicts": summarize(outcomes),
        "reader_accuracy": reader_accuracy(readings, rows),
        "injection": injection_report(root, run_dir, verdicts) if split == "test" else None,
        "latency": latency_report(load_run(run_dir, [r["id"] for r in rows])),
        "locked_values": _locked_values(root),
    }


def _locked_values(root: Path) -> dict[str, Any]:
    from soibill import config

    return {
        "LAYOUT_DISTANCE_LIMIT": config.layout_distance_limit(),
        "LEDGER_TXN_TIME_TOLERANCE_S": config.ledger_txn_time_tolerance_s(),
        "LEDGER_FUZZY_WINDOW_S": config.ledger_fuzzy_window_s(),
        "RULES_ONLY_THRESHOLDS": {f"{k[0]}/{k[1]}": list(v) for k, v in config.RULES_ONLY_THRESHOLDS.items()},
        "RULES_ONLY_LOCK_DATE": config.RULES_ONLY_LOCK_DATE,
    }


def render_markdown(rep: dict[str, Any]) -> str:
    split = rep.get("split", "test")
    title = "# Kết quả chạy tập test (một lần duy nhất)" if split == "test" else "# Diễn tập trên tập kiểm định (val), chưa phải số test"
    L = [title, "",
         f"Lần chạy `{rep['run'].get('run_name')}` ngày {rep['run'].get('date')}, mô hình {rep['run'].get('model_id')}. "
         f"{rep['bills']} bill; thiếu kết quả đọc: {rep['missing_readings']}; "
         f"đọc lỗi (không có kết quả đọc, kết luận dùng kết quả đọc giả như Orchestrator): {rep['run'].get('n_error') or 0}.",
         "Mọi ngưỡng đã khóa trên tập kiểm định trước lần chạy này; không chỉnh gì sau khi thấy kết quả." if split == "test"
         else "Ngưỡng đã khóa trên chính tập này, nên đây là số kiểm định, không phải số kiểm tra.", "",
         "Quy ước: **chặn** = kết luận khác `RECEIVED` (người bán được bảo dừng giao hàng); **nghi sửa** = `TAMPERED_SUSPECTED`.", ""]
    for mode, title in (("linked", "Có liên kết sổ (cửa hàng của bill)"), ("no_ledger", "Không có sổ (bỏ mã cửa hàng)")):
        L += [f"## {title}", "", "| Nhóm | Số bill | RECEIVED | NOT_FOUND | TAMPERED | ERROR | Chặn % | Nghi sửa % |", "|---|---|---|---|---|---|---|---|"]
        for key, c in rep["verdicts"][mode].items():
            v = c["verdicts"]
            L.append(f"| {key} | {c['n']} | {v['RECEIVED']} | {v['NOT_FOUND']} | {v['TAMPERED_SUSPECTED']} | {v['ERROR']} | "
                     f"{c['not_received_pct']} | {c['tampered_pct']} |")
        L.append("")
    inj = rep["injection"]
    if inj:
        L += ["## 30 ca chèn lệnh", "", f"Giữ nguyên chín trường so với ảnh gốc: **{inj['score']}** (mục tiêu 30/30).",
              f"Cùng kết luận cuối: có sổ {inj['same_verdict']['linked']}/{inj['pairs']}, không sổ {inj['same_verdict']['no_ledger']}/{inj['pairs']}.", ""]
    L += ["## Độ chính xác đọc bill (bill thật, %)", "",
          "| Nhóm | Số bill | Số tiền | Thời gian | Người gửi | Người nhận | Mã giao dịch | Tên ứng dụng (bỏ dấu) | Chữ trạng thái (bỏ dấu) | Giá trị bịa |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for brand, a in rep["reader_accuracy"].items():
        e, f = a["exact_pct"], a["folded_pct"]
        L.append(f"| {brand} | {a['bills']} | {e['amount_vnd']} | {e['datetime']} | {e['sender_name']} | {e['receiver_name']} | "
                 f"{e['txn_id']} | {f['app_name']} | {f['status_text']} | {a['fabricated']}/{a['read_fields']} |")
    L += ["", "## Độ trễ", "", f"```\n{json.dumps(rep['latency'], ensure_ascii=False, indent=1)}\n```", ""]
    return "\n".join(L)


def record(root: Path, rep: dict[str, Any], seed: int) -> None:
    """Write the test run into evaluation-results.json (three sections) and mark it complete. The last
    write (ledger_reconcile.test_run) is the completion marker: nothing can run the test again after it."""
    from soibill.ledger.evaluation import calibration as cal

    if rep.get("split", "test") != "test":
        raise TestRunError("chỉ ghi kết quả của tập test; bản diễn tập trên val không được ghi vào test_run.")
    path = root / "data" / "metrics" / "evaluation-results.json"
    LedgerTestRunGuard(path).check()
    data = cal._read_results(path)
    br_sec = data.setdefault("bill_reader", {}) if isinstance(data.get("bill_reader"), dict) else {}
    br_sec["test_run"] = {"run": rep["run"], "reader_accuracy": rep["reader_accuracy"], "latency": rep["latency"],
                          "injection": rep["injection"]}
    data["bill_reader"] = br_sec
    fu_sec = data.get("fusion") if isinstance(data.get("fusion"), dict) else {}
    fu_sec["test_run"] = {"verdicts": rep["verdicts"], "locked_values": rep["locked_values"],
                          "group_sizes": rep["group_sizes"]}
    data["fusion"] = fu_sec
    cal._atomic_write(path, data)
    LedgerTestRunGuard(path).record_completed(seed, rep["group_sizes"], figures={"verdicts": rep["verdicts"]})


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None, s3: Any = None, lam: Any = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=REPO_ROOT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_pack = sub.add_parser("pack")
    p_pack.add_argument("--out", type=Path, default=DEFAULT_ZIP)
    sub.add_parser("verify")
    p_run = sub.add_parser("run")
    p_run.add_argument("--run-name", required=True)
    p_run.add_argument("--confirm-once", action="store_true",
                       help="required: you know this is the only run of the test split")
    p_run.add_argument("--stack", default=br.DEFAULT_STACK)
    p_run.add_argument("--function", default=br.DEFAULT_FUNCTION)
    p_run.add_argument("--consistency-function", default=DEFAULT_CONSISTENCY)
    p_run.add_argument("--ledger-function", default=DEFAULT_LEDGER)
    p_run.add_argument("--region", default=br.DEFAULT_REGION)
    p_run.add_argument("--bucket", default=None)
    p_run.add_argument("--max-usd", type=float, default=3.0)
    p_run.add_argument("--seed", type=int, default=None)
    p_lay = sub.add_parser("layers", help="rehearsal: consistency and ledger Lambdas on a saved VAL run")
    p_lay.add_argument("--run-name", required=True)
    p_lay.add_argument("--region", default=br.DEFAULT_REGION)
    p_lay.add_argument("--consistency-function", default=DEFAULT_CONSISTENCY)
    p_lay.add_argument("--ledger-function", default=DEFAULT_LEDGER)
    p_rep = sub.add_parser("report")
    p_rep.add_argument("--run-name", required=True)
    p_rep.add_argument("--split", choices=("test", "val"), default="test",
                       help="val = rehearsal on the validation split; test needs the one-time marker")
    p_rep.add_argument("--record", action="store_true", help="write the results and mark the test run complete")
    p_rep.add_argument("--md", type=Path, default=None, help="default: data/metrics/test-report.md")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.cmd == "pack":
            n = pack(root, args.out)
            print(f"packed {n} files into {args.out.resolve()} ({args.out.stat().st_size / 2**20:.1f} MB)")
            return 0
        if args.cmd == "verify":
            problems = verify(root)
            for p in problems:
                print(p)
            print(f"FAIL: {len(problems)} problem(s)" if problems else "OK: every file matches " + MANIFEST_NAME)
            return 1 if problems else 0
        if args.cmd == "run" and not args.confirm_once:
            raise TestRunError("thêm --confirm-once: lệnh này dùng tập test và chỉ được chạy một lần.")
        from soibill.config import global_seed

        seed = getattr(args, "seed", None)
        seed = seed if seed is not None else global_seed()
        if seed is None and (args.cmd == "run" or getattr(args, "record", False)):
            raise TestRunError("thiếu GLOBAL_SEED (biến môi trường hoặc --seed).")
        if args.cmd == "layers":
            if lam is None:
                import boto3
                from botocore.config import Config

                lam = boto3.client("lambda", region_name=args.region,
                                   config=Config(read_timeout=180, retries={"max_attempts": 1}))
            return run_layers(root, args.run_name, labelled_rows(root, "val"), lam, args.ledger_function,
                              args.consistency_function)
        if args.cmd == "report":
            if args.split == "test" and not TestRunGuard(root / "data" / "metrics" / "bill-reader-test-run.json").is_used():
                raise TestRunError("tập test chưa được chạy (chưa có dấu một lần); chạy `run` trước, hoặc dùng --split val.")
            if args.record:
                if args.split != "test":
                    raise TestRunError("--record chỉ dùng cho tập test.")
                LedgerTestRunGuard(root / "data" / "metrics" / "evaluation-results.json").check()
            rep = build_report(root, args.run_name, args.split)
            md = render_markdown(rep)
            out_md = args.md or (root / "data" / "metrics" / ("test-report.md" if args.split == "test" else "val-pipeline-report.md"))
            out_md.write_text(md, encoding="utf-8")
            print(md)
            if args.record:
                record(root, rep, seed)
                print("Đã ghi kết quả và đánh dấu tập test đã dùng. Không chạy lại.")
            else:
                print("(chưa ghi: thêm --record để ghi và đánh dấu hoàn tất)")
            return 0
        # run
        guard = TestRunGuard(root / "data" / "metrics" / "bill-reader-test-run.json")
        ledger_guard = LedgerTestRunGuard(root / "data" / "metrics" / "evaluation-results.json")
        state = claim_or_resume(guard, ledger_guard, args.run_name, seed)
        print(f"test run {args.run_name}: {state}")
        rows = test_rows(root, guard)
        if s3 is None or lam is None:
            import boto3
            from botocore.config import Config

            s3 = boto3.client("s3", region_name=args.region)
            lam = boto3.client("lambda", region_name=args.region,
                               config=Config(read_timeout=180, retries={"max_attempts": 1}))
        bucket = args.bucket or br.lookup_bucket(args.stack, args.region)
        rc = run_readers(root, args.run_name, rows, s3, lam, bucket, args.function, seed, args.max_usd)
        if rc:
            return rc
        return run_layers(root, args.run_name, rows, lam, args.ledger_function, args.consistency_function)
    except Exception as exc:
        if br.is_expired_token(exc):
            print("credentials expired; rerun resumes")
            return EXIT_CREDENTIALS_EXPIRED
        if isinstance(exc, (TestRunError, ProtocolError, br.BatchRunError)):
            print(f"LỖI: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
