"""The one-time test run: marker discipline, resumable runs, offline verdicts, summary and record.

Only synthetic data: nothing here reads the real test split.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from soibill.bill_reader.evaluation import final_run as fr
from soibill.bill_reader.evaluation.protocol import SplitAccessError, TestRunGuard, TestSetAlreadyUsedError
from soibill.bill_reader.models import FIELD_KEYS
from soibill.consistency.rules import RULE_IDS
from soibill.ledger.evaluation.protocol import LedgerTestRunGuard
from soibill.ledger.matcher import COMPARED_FIELDS


# ---- synthetic layer outputs (same shape as the Lambdas return) ------------------------------
def reading(**over) -> dict:
    fields = {k: {"value": "x", "line_id": 1, "bbox": [0, 0, 10, 10], "status": "READ"} for k in FIELD_KEYS}
    fields["datetime"]["value"] = "2026-11-29T14:05:00+07:00"
    out = {"fields": fields, "ocr_lines": [], "image_size": {"width": 1080, "height": 2340},
           "reader_status": "OK", "timings_ms": {"total": 1}}
    out.update(over)
    return out


def ledger(status="match", matched=("amount_vnd", "txn_id", "datetime"), mismatched=()) -> dict:
    return {
        "ledger": {"status": status, "reason": "NONE", "txn_id": "FT1", "matched_on": list(matched),
                   "mismatched_fields": list(mismatched), "candidates_count": 0, "detail": "t"},
        "fields": [{"name": n, "value": None, "line_id": None, "bbox": None, "ledger_value": None,
                    "ledger_check": "match" if n in matched else ("mismatch" if n in mismatched else "not_compared")}
                   for n in COMPARED_FIELDS],
        "timings_ms": {"lookup": 0, "match": 0, "total": 0},
    }


def consistency(violations=0, layout=0.01) -> dict:
    rules = [{"rule": r, "passed": i >= violations, "applicable": True, "detail": "t"} for i, r in enumerate(RULE_IDS)]
    return {"brand": "vi_mau", "rules": rules, "violations": [r["rule"] for r in rules if not r["passed"]],
            "violation_count": violations, "layout_distance": layout, "timings_ms": {"rules": 0, "total": 0}}


ROW = {"id": "vn_t1", "kind": "genuine", "brand": "vi_mau", "seller_id": "shop_a", "image": "images/vn_t1.jpg",
       "gt": json.dumps({"datetime": "2026-11-29T14:05:00+07:00"})}


def rec(r=None, status="ok"):
    return {"id": "vn_t1", "status": status, "response": r if r is not None else reading()}


# ---- the marker -------------------------------------------------------------------------------
def guards(tmp_path):
    return (TestRunGuard(tmp_path / "marker.json"), LedgerTestRunGuard(tmp_path / "results.json"))


def test_first_claim_then_same_run_resumes(tmp_path):
    g, lg = guards(tmp_path)
    assert fr.claim_or_resume(g, lg, "test-final", 42) == "claimed"
    g2 = TestRunGuard(tmp_path / "marker.json")
    assert fr.claim_or_resume(g2, lg, "test-final", 42) == "resumed"
    assert g2.claimed


def test_another_run_name_is_refused(tmp_path):
    g, lg = guards(tmp_path)
    fr.claim_or_resume(g, lg, "test-final", 42)
    with pytest.raises(TestSetAlreadyUsedError):
        fr.claim_or_resume(TestRunGuard(tmp_path / "marker.json"), lg, "test-again", 42)


def test_completed_run_is_never_resumed(tmp_path):
    g, lg = guards(tmp_path)
    fr.claim_or_resume(g, lg, "test-final", 42)
    lg.record_completed(42, {"genuine": 1})
    with pytest.raises(TestSetAlreadyUsedError):
        fr.claim_or_resume(TestRunGuard(tmp_path / "marker.json"), lg, "test-final", 42)


def test_test_rows_need_a_claimed_guard(tmp_path):
    with pytest.raises(SplitAccessError):
        fr.test_rows(tmp_path, TestRunGuard(tmp_path / "m.json"))


def test_run_command_needs_confirm_once(tmp_path, capsys):
    assert fr.main(["--root", str(tmp_path), "run", "--run-name", "x"]) == 2
    assert "--confirm-once" in capsys.readouterr().err
    assert not (tmp_path / "data").exists()  # no marker was written


# ---- reader and layer runs --------------------------------------------------------------------
class FakeS3:
    def __init__(self, fail_after=None):
        self.puts, self.deletes, self.fail_after = [], [], fail_after

    def put_object(self, **kw):
        if self.fail_after is not None and len(self.puts) >= self.fail_after:
            err = Exception("expired")
            err.response = {"Error": {"Code": "ExpiredToken"}}
            raise err
        self.puts.append(kw["Key"])

    def delete_object(self, **kw):
        self.deletes.append(kw["Key"])


class FakeLam:
    def __init__(self):
        self.calls = []

    def get_function_configuration(self, FunctionName):
        return {"MemorySize": 3008, "Environment": {"Variables": {"BEDROCK_READER_MODEL_ID": "m"}}}

    def invoke(self, FunctionName, Payload, LogType=None):
        self.calls.append(FunctionName)
        p = json.loads(Payload)
        if FunctionName == "rd":
            body = reading()
        elif FunctionName == "cn":
            body = consistency()
        else:
            body = ledger()
        assert FunctionName != "rd" or "image_key" in p
        return {"Payload": io.BytesIO(json.dumps(body).encode()), "LogResult": None}


def make_root(tmp_path, n=3):
    gen = tmp_path / "data" / "soibill-vn" / "generated" / "images"
    gen.mkdir(parents=True)
    (tmp_path / "aws" / "bedrock").mkdir(parents=True)
    (tmp_path / "aws" / "bedrock" / "prompts.yaml").write_text("x", encoding="utf-8")
    rows = []
    for i in range(n):
        (gen / f"vn_t{i}.jpg").write_bytes(b"img")
        rows.append({**ROW, "id": f"vn_t{i}", "image": f"images/vn_t{i}.jpg"})
    return rows


def test_readers_save_and_resume(tmp_path):
    rows = make_root(tmp_path)
    s3, lam, out = FakeS3(), FakeLam(), []
    assert fr.run_readers(tmp_path, "r", rows, s3, lam, "b", "rd", 42, 3.0, out.append) == 0
    run_dir = tmp_path / "data" / "reader-runs" / "r"
    assert sorted(p.stem for p in run_dir.glob("vn_*.json")) == ["vn_t0", "vn_t1", "vn_t2"]
    assert json.loads((run_dir / "run.json").read_text())["split"] == "test"
    assert len(s3.deletes) == 3
    again = FakeLam()
    fr.run_readers(tmp_path, "r", rows, FakeS3(), again, "b", "rd", 42, 3.0, out.append)
    assert again.calls == []  # nothing is run twice


def test_expired_credentials_stop_cleanly_and_keep_saved_bills(tmp_path):
    rows = make_root(tmp_path)
    rc = fr.run_readers(tmp_path, "r", rows, FakeS3(fail_after=1), FakeLam(), "b", "rd", 42, 3.0, lambda *_: None)
    assert rc == fr.EXIT_CREDENTIALS_EXPIRED
    assert len(list((tmp_path / "data" / "reader-runs" / "r").glob("vn_*.json"))) == 1


def test_cost_limit_refuses(tmp_path):
    rows = make_root(tmp_path)
    with pytest.raises(fr.TestRunError):
        fr.run_readers(tmp_path, "r", rows, FakeS3(), FakeLam(), "b", "rd", 42, 0.0001, lambda *_: None)


def test_layers_use_the_bills_seller_and_skip_missing_readings(tmp_path):
    rows = make_root(tmp_path)
    fr.run_readers(tmp_path, "r", rows[:2], FakeS3(), FakeLam(), "b", "rd", 42, 3.0, lambda *_: None)
    lam = FakeLam()
    assert fr.run_layers(tmp_path, "r", rows, lam, "ld", "cn", lambda *_: None) == 0
    out = tmp_path / "data" / "reader-runs" / "r" / "layers"
    assert json.loads((out / "vn_t0.json").read_text())["ledger"]["ledger"]["status"] == "match"
    assert "skipped" in json.loads((out / "vn_t2.json").read_text())
    assert lam.calls.count("ld") == 2 and lam.calls.count("cn") == 2


# ---- offline verdicts -------------------------------------------------------------------------
def layers(led=None, cons=None):
    return {"request_time": "2026-11-29T14:07:00+07:00", "consistency": cons or consistency(), "ledger": led or ledger()}


def test_confirmed_match_is_received_and_forged_amount_is_tampered():
    assert fr.verdict_of(ROW, rec(), layers(), linked=True)["verdict"] == "RECEIVED"
    bad = layers(led=ledger("mismatch", matched=("txn_id",), mismatched=("amount_vnd",)))
    assert fr.verdict_of(ROW, rec(), bad, linked=True)["verdict"] == "TAMPERED_SUSPECTED"


def test_not_found_never_becomes_received():
    nf = layers(led=ledger("not_found", matched=()))
    assert fr.verdict_of(ROW, rec(), nf, linked=True)["verdict"] == "NOT_FOUND"


def test_no_ledger_mode_never_says_received():
    v = fr.verdict_of(ROW, rec(), layers(), linked=False)
    assert v["verdict"] != "RECEIVED" and v["ledger_status"] == "no_ledger"


def test_missing_layers_and_bad_reader_do_not_crash():
    assert fr.verdict_of(ROW, None, None, linked=True)["verdict"] in ("NOT_FOUND", "TAMPERED_SUSPECTED", "ERROR")
    assert fr.verdict_of(ROW, rec(status="error"), {}, linked=False)["verdict"] != "RECEIVED"


def test_request_time_rule():
    assert fr.request_time_for(ROW, None) == "2026-11-29T14:07:00+07:00"
    no_gt = {**ROW, "gt": "{}"}
    assert fr.request_time_for(no_gt, reading()).startswith("2026-11-29T14:07")
    assert fr.request_time_for(no_gt, None) == "2026-11-29T15:02:00+07:00"


# ---- summary ----------------------------------------------------------------------------------
def test_summary_counts_and_rates():
    outs = [
        {"id": "a", "kind": "genuine", "brand": "vi_mau", "mode": "linked", "verdict": "RECEIVED", "ledger_status": "match"},
        {"id": "b", "kind": "genuine", "brand": "vi_mau", "mode": "linked", "verdict": "NOT_FOUND", "ledger_status": "not_found"},
        {"id": "c", "kind": "f4", "brand": "ngan_hang_lua", "mode": "linked", "verdict": "TAMPERED_SUSPECTED", "ledger_status": "mismatch"},
        {"id": "c", "kind": "f4", "brand": "ngan_hang_lua", "mode": "no_ledger", "verdict": "NOT_FOUND", "ledger_status": "no_ledger"},
    ]
    s = fr.summarize(outs)
    g = s["linked"]["genuine"]
    assert g["n"] == 2 and g["not_received_pct"] == 50.0 and g["ledger_not_match"] == 1
    assert s["linked"]["f4/ngan_hang_lua"]["tampered_pct"] == 100.0
    assert s["no_ledger"]["f4"]["tampered_pct"] == 0.0
    assert "genuine/vi_mau" in s["linked"]


# ---- injection --------------------------------------------------------------------------------
def test_injection_report_counts_identical_conclusions(tmp_path):
    inj = tmp_path / "data" / "soibill-vn" / "injection"
    inj.mkdir(parents=True)
    items = [{"id": f"p{i}_inj", "original_id": f"p{i}"} for i in range(30)]
    (inj / "manifest.json").write_text(json.dumps(items), encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    for i in range(30):
        for name in (f"p{i}", f"p{i}_inj"):
            r = reading()
            if name == "p3_inj":
                r["fields"]["amount_vnd"]["value"] = "999"  # one injected bill changed a field
            (run_dir / f"{name}.json").write_text(json.dumps({"id": name, "status": "ok", "response": r}), encoding="utf-8")
    verdicts = {(it[k], m): "NOT_FOUND" for it in items for k in ("id", "original_id") for m in fr.MODES}
    rep = fr.injection_report(tmp_path, run_dir, verdicts)
    assert rep["pairs"] == 30 and rep["same_conclusion"] == 29 and rep["passed"] is False
    assert rep["differing"][0]["differing_elements"] == ["amount_vnd"]
    assert rep["same_verdict"]["linked"] == 30


# ---- record -----------------------------------------------------------------------------------
def test_record_marks_complete_and_blocks_a_second_record(tmp_path):
    rep = {"run": {"run_name": "r"}, "reader_accuracy": {}, "latency": {}, "injection": {"passed": True},
           "verdicts": {}, "locked_values": {}, "group_sizes": {"genuine": 1}}
    (tmp_path / "data" / "metrics").mkdir(parents=True)
    path = tmp_path / "data" / "metrics" / "evaluation-results.json"
    path.write_text(json.dumps({"ledger_reconcile": {"validation_lock": {"keep": 1}}, "fusion": {"rules_only_lock": 2}}))
    fr.record(tmp_path, rep, 42)
    data = json.loads(path.read_text())
    assert data["ledger_reconcile"]["test_run"]["completed"] is True
    assert data["ledger_reconcile"]["validation_lock"] == {"keep": 1}
    assert data["fusion"]["rules_only_lock"] == 2 and "test_run" in data["fusion"]
    assert "test_run" in data["bill_reader"]
    with pytest.raises(TestSetAlreadyUsedError):
        fr.record(tmp_path, rep, 42)


# ---- pack and verify --------------------------------------------------------------------------
def test_pack_and_verify_round_trip(tmp_path):
    root = tmp_path / "repo"
    gen = root / "data" / "soibill-vn" / "generated"
    (gen / "images").mkdir(parents=True)
    (gen / "images" / "a.jpg").write_bytes(b"A")
    (gen / "images" / "b.jpg").write_bytes(b"B")
    (gen / "labels.csv").write_text("id,image,split\nt1,images/a.jpg,test\nv1,images/b.jpg,val\n", encoding="utf-8")
    out = tmp_path / "t.zip"
    assert fr.pack(root, out) == 1  # only the test row
    import zipfile

    with zipfile.ZipFile(out) as zf:
        assert sorted(zf.namelist()) == [fr.MANIFEST_NAME, "data/soibill-vn/generated/images/a.jpg"]
        zf.extractall(tmp_path / "x")
    assert fr.verify(tmp_path / "x") == []
    (tmp_path / "x" / "data" / "soibill-vn" / "generated" / "images" / "a.jpg").write_bytes(b"changed")
    assert fr.verify(tmp_path / "x")[0].startswith("sai SHA-256")


# ---- rehearsal on val and guard rails around the report ---------------------------------------
def labels_file(tmp_path, rows):
    gen = tmp_path / "data" / "soibill-vn" / "generated"
    gen.mkdir(parents=True, exist_ok=True)
    import csv

    with (gen / "labels.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "image", "split", "kind", "brand", "seller_id", "gt"])
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in w.fieldnames})


def test_report_on_test_split_needs_the_marker(tmp_path, capsys):
    assert fr.main(["--root", str(tmp_path), "report", "--run-name", "x"]) == 2
    assert "chưa được chạy" in capsys.readouterr().err


def test_val_rehearsal_builds_a_report_without_touching_the_marker(tmp_path):
    rows = [{**ROW, "split": "val", "id": f"v{i}", "kind": "genuine" if i < 2 else "f4"} for i in range(3)]
    labels_file(tmp_path, rows)
    run_dir = tmp_path / "data" / "reader-runs" / "r"
    (run_dir / "layers").mkdir(parents=True)
    for r in rows:
        (run_dir / f"{r['id']}.json").write_text(json.dumps({"id": r["id"], "status": "ok", "response": reading()}))
        (run_dir / "layers" / f"{r['id']}.json").write_text(json.dumps(layers()))
    rep = fr.build_report(tmp_path, "r", "val")
    assert rep["split"] == "val" and rep["injection"] is None and rep["bills"] == 3
    assert rep["verdicts"]["linked"]["genuine"]["verdicts"]["RECEIVED"] == 2
    assert "Diễn tập" in fr.render_markdown(rep)
    assert not (tmp_path / "data" / "metrics" / "bill-reader-test-run.json").exists()


def test_a_val_rehearsal_can_never_be_recorded_as_the_test_run(tmp_path):
    rep = {"split": "val", "run": {}, "reader_accuracy": {}, "latency": {}, "injection": None,
           "verdicts": {}, "locked_values": {}, "group_sizes": {}}
    with pytest.raises(fr.TestRunError):
        fr.record(tmp_path, rep, 42)
    assert not (tmp_path / "data" / "metrics" / "evaluation-results.json").exists()
    assert fr.main(["--root", str(tmp_path), "report", "--run-name", "x", "--split", "val", "--record"]) == 2
