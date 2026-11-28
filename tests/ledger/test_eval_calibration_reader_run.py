"""Task 12.1: calibration from a saved reader run (tiny fake run directory, no real data)."""

import csv
import json

import pytest

from soibill.ledger.evaluation import calibration as cal
from soibill.ledger.evaluation.protocol import ProtocolError, SplitAccessError
from soibill.utils.json_utils import reading_to_dict

GT = {
    "app_name": "Ví Mẫu",
    "status_text": "Chuyển tiền thành công",
    "amount_vnd": "136000",
    "datetime": "2026-11-30T14:51:00+07:00",
    "sender_name": "HO NGOC L.",
    "receiver_name": "BANH MI BA LAN",
    "receiver_account_last4": "0496",
    "txn_id": "VM26113054476",
    "message": "CK tien vai",
}
VAL = ["v1", "v2", "v3", "v4"]
RUN_META = {"run_name": "fake", "date": "2026-12-01", "model_id": "us.amazon.nova-2-lite-v1:0",
            "prompts_sha256": "ab" * 32, "GLOBAL_SEED": 42}


def _write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture()
def env(tmp_path):
    labels = tmp_path / "labels.csv"
    with labels.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "split", "kind", "seller_id", "gt", "fields", "width", "height"])
        w.writeheader()
        for i, kind in zip(VAL, ["genuine", "genuine", "genuine", "f3"]):
            w.writerow({"id": i, "split": "val", "kind": kind, "seller_id": "shop_a", "gt": json.dumps(GT),
                        "fields": "{}", "width": 874, "height": 1937})
    ledger = tmp_path / "ledger.json"
    _write_json(ledger, [{"seller_id": "shop_a", "txn_id": "VM26113054476", "amount_vnd": 136000,
                          "datetime": "2026-11-30T14:51:51+07:00", "sender_name": "HO NGOC LONG",
                          "receiver_account_last4": "0496", "brand": "vi_mau"}])
    run = tmp_path / "run"
    run.mkdir()
    _write_json(run / "run.json", RUN_META)
    saved = cal._reading_from_gt(GT, {}, 874, 1937)
    resp = reading_to_dict(saved)
    resp["fields"]["amount_vnd"]["value"] = "999000"  # differs from the ground truth
    _write_json(run / "v1.json", {"id": "v1", "status": "ok", "client_ms": 10, "cold": False,
                                  "function_error": None, "response": resp})
    _write_json(run / "v2.json", {"id": "v2", "status": "error", "client_ms": 10, "cold": False,
                                  "function_error": None,
                                  "response": {"error_code": "EXTRACTOR_UNAVAILABLE", "message": "x"}})
    # v3 has no saved file; v4 is not Group_Genuine
    _write_json(run / "v4.json", {"id": "v4", "status": "ok", "client_ms": 10, "cold": False,
                                  "function_error": None, "response": reading_to_dict(saved)})
    return {"labels": labels, "ledger": ledger, "run": run, "tmp": tmp_path}


def _kw(env):
    return {"labels_path": env["labels"], "ledger_path": env["ledger"], "val_ids": VAL}


def test_saved_readings_used_and_error_and_missing_counted(env):
    run = cal.load_reader_run(env["run"], VAL)
    bills = {b.bill_id: b for b in cal.load_validation_genuine(env["labels"], VAL, reader_run=run)}
    assert set(bills) == {"v1", "v2", "v3"}  # none dropped
    assert bills["v1"].reading.fields["amount_vnd"].value == "999000"
    assert [bills[i].outcome for i in ("v1", "v2", "v3")] == ["ok", "reader_error", "missing"]
    for i in ("v2", "v3"):
        assert all(f.status == "UNREADABLE" for f in bills[i].reading.fields.values())
        assert bills[i].reading.reader_status != "OK"
        assert bills[i].seller_id == "shop_a"  # request data still from the labels


def test_lock_records_source_counts_and_keeps_default_when_target_unmet(env):
    lock = cal.calibrate("val", readings_dir=env["run"], **_kw(env))
    assert lock["source"] == "reader_run:fake"
    info = lock["reader_run"]
    assert info["model_id"] == RUN_META["model_id"] and info["prompts_sha256"] == RUN_META["prompts_sha256"]
    assert (info["genuine_bills"], info["read_ok"], info["missing"], info["reader_error"]) == (3, 1, 1, 1)
    # two of three bills cannot match: no candidate reaches 1%, defaults kept, target not loosened
    assert lock["values"]["LEDGER_TXN_TIME_TOLERANCE_S"] == cal.DEFAULT_TIME_TOLERANCE_S
    assert lock["values"]["LEDGER_FUZZY_WINDOW_S"] == cal.DEFAULT_FUZZY_WINDOW_S
    assert lock["false_alarm_target_percent"] == 1.0
    metrics = {n["metric"] for n in lock["negative_results"]}
    assert {"false_alarm_pct:Time_Tolerance", "false_alarm_pct:Fuzzy_Window"} <= metrics


def test_ground_truth_lock_still_records_source(env):
    lock = cal.calibrate("val", **_kw(env))
    assert lock["source"] == "ground_truth" and lock["input_source"] == "ground_truth_fields"


def test_non_val_id_in_run_is_refused(env):
    _write_json(env["run"] / "t9.json", {"id": "t9", "status": "ok", "response": {}})
    with pytest.raises(SplitAccessError):
        cal.calibrate("val", readings_dir=env["run"], **_kw(env))


def test_missing_run_json_or_key_is_refused(env):
    meta = dict(RUN_META)
    del meta["prompts_sha256"]
    _write_json(env["run"] / "run.json", meta)
    with pytest.raises(ProtocolError):
        cal.calibrate("val", readings_dir=env["run"], **_kw(env))
    (env["run"] / "run.json").unlink()
    with pytest.raises(ProtocolError):
        cal.calibrate("val", readings_dir=env["run"], **_kw(env))


def test_lock_on_validation_keeps_previous_ground_truth_lock(env):
    results = env["tmp"] / "results.json"
    old = {"input_source": "ground_truth_fields", "lock_date": "2026-11-20",
           "values": {"LEDGER_TXN_TIME_TOLERANCE_S": 300, "LEDGER_FUZZY_WINDOW_S": 1800,
                      "LAYOUT_DISTANCE_LIMIT": 0.105}}
    _write_json(results, {"bill_reader": {"x": 1}, "ledger_reconcile": {"keep": 2, "validation_lock": old}})
    lock = cal.lock_on_validation(results, readings_dir=env["run"], **_kw(env))
    data = json.loads(results.read_text(encoding="utf-8"))
    assert data["bill_reader"] == {"x": 1} and data["ledger_reconcile"]["keep"] == 2
    saved = data["ledger_reconcile"]["validation_lock"]
    assert saved["source"] == "reader_run:fake"
    assert saved["previous_ground_truth_lock"]["values"]["LAYOUT_DISTANCE_LIMIT"] == 0.105
    assert saved["change"]["LEDGER_FUZZY_WINDOW_S"] == {"old": 1800, "new": 1800, "changed": False}
    text = cal.render_summary(lock)
    assert "LedgerFuzzyWindowS=1800" in text and "Not applied" in text

    # a second reader lock keeps the original ground-truth lock, not the first reader lock
    again = cal.lock_on_validation(results, readings_dir=env["run"], **_kw(env))
    assert again["previous_ground_truth_lock"]["values"]["LAYOUT_DISTANCE_LIMIT"] == 0.105
