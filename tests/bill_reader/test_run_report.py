"""Reports from a saved run (bill-reader task 13.2) on a tiny fake run directory."""
import csv
import json

import pytest

from soibill.bill_reader.evaluation import regression, run_report as rr
from soibill.bill_reader.models import (
    FIELD_KEYS,
    FIELD_STATUS_READ,
    BillReading,
    Bbox,
    ImageSize,
    OcrLine,
    VerifiedField,
    all_unreadable_fields,
)
from soibill.utils.json_utils import reading_to_dict


def _reading(amount: str | None, total: int = 100) -> BillReading:
    fields = all_unreadable_fields()
    lines = []
    if amount is not None:
        lines = [OcrLine(1, amount, Bbox(0, 0, 10, 10), 0.9)]
        fields["amount_vnd"] = VerifiedField(amount, 1, Bbox(0, 0, 10, 10), FIELD_STATUS_READ)
    return BillReading(fields, lines, ImageSize(100, 200), "OK", {"total": total})


def _rec(bill_id, ms, cold, response, status="ok"):
    return {"id": bill_id, "status": status, "client_ms": ms, "cold": cold,
            "function_error": None, "response": response}


@pytest.fixture
def root(tmp_path):
    gen = tmp_path / "data" / "soibill-vn" / "generated"
    gen.mkdir(parents=True)
    (tmp_path / "data" / "splits").mkdir()
    ids = ["vn_1", "vn_2", "vn_3", "vn_4"]
    (tmp_path / "data" / "splits" / "val.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
    with (gen / "labels.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "split", "gt"])
        for i in ids:
            w.writerow([i, "val", json.dumps({"amount_vnd": "5000"})])
        w.writerow(["vn_9", "test", json.dumps({"amount_vnd": "1"})])
    run = tmp_path / "data" / "reader-runs" / "r1"
    run.mkdir(parents=True)
    saved = {
        "vn_1": _rec("vn_1", 4000, True, reading_to_dict(_reading("5000", 3000))),
        "vn_2": _rec("vn_2", 900, False, reading_to_dict(_reading("5000", 700))),
        "vn_3": _rec("vn_3", 1100, False, {"error_code": "IMAGE_INVALID", "message": "x"}, status="error"),
    }  # vn_4 has no saved file
    for i, rec in saved.items():
        (run / f"{i}.json").write_text(json.dumps(rec), encoding="utf-8")
    (run / "run.json").write_text(json.dumps({"run_name": "r1", "GLOBAL_SEED": 42}), encoding="utf-8")
    return tmp_path


def test_missing_and_error_entries_are_unreadable(root):
    run = root / "data" / "reader-runs" / "r1"
    for bill in ("vn_3", "vn_4"):
        r = rr.load_saved_reading(run, bill)
        assert all(f.status == "UNREADABLE" for f in r.fields.values())
        assert set(r.fields) == set(FIELD_KEYS)
    assert rr.load_saved_reading(run, "vn_2").fields["amount_vnd"].value == "5000"


def test_latency_excludes_first_call_and_groups_by_cold(root):
    recs = rr.load_run(root / "data" / "reader-runs" / "r1", ["vn_1", "vn_2", "vn_3", "vn_4"])
    lat = rr.latency_report(recs)
    assert lat["warmup_excluded"] == 1 and lat["measured"] == 2
    assert lat["cold"]["client_ms"]["n"] == 0  # the only cold call was the first one
    assert lat["warm"]["client_ms"] == {"n": 2, "p50": 900, "p95": 1100}
    assert lat["warm"]["total_ms"] == {"n": 1, "p50": 700, "p95": 700}
    assert lat["p95_total_warm_pass"] is False  # fewer than the minimum warm runs


def test_accuracy_counts_missing_as_failure_and_val_only(root):
    recs = rr.load_run(root / "data" / "reader-runs" / "r1")
    labels = rr.load_val_labels(root, ["vn_1", "vn_2", "vn_3", "vn_4"])
    acc = rr.accuracy_report(recs, labels)
    assert acc["split"] == "validation (not the reported test figure)"
    assert acc["n_bills"] == 4 and acc["n_reading_failures"] == 2
    assert acc["field_accuracy"]["amount_vnd"] == 50.0
    with pytest.raises(rr.RunReportError):
        rr.load_val_labels(root, ["vn_9"])


def test_write_section_keeps_other_keys_and_has_no_text(root):
    results = root / "data" / "metrics" / "evaluation-results.json"
    results.parent.mkdir(parents=True)
    results.write_text(json.dumps({"ledger_reconcile": {"x": 1}, "bill_reader": {"other": 2}}), encoding="utf-8")
    assert rr.main([str(root / "data" / "reader-runs" / "r1"), "--root", str(root)]) == 0
    data = json.loads(results.read_text(encoding="utf-8"))
    assert data["ledger_reconcile"] == {"x": 1}
    assert data["bill_reader"]["other"] == 2
    section = data["bill_reader"]["val_runs"]["r1"]
    assert section["accuracy"]["field_accuracy"]["amount_vnd"] == 50.0
    assert section["run"]["GLOBAL_SEED"] == 42
    assert "5000" not in json.dumps(section) and "ocr_lines" not in json.dumps(section)
    assert not list(results.parent.glob("*.tmp"))


def test_regression_from_run_counts_missing_as_unreadable(root, tmp_path):
    bills = [{"id": f"vn_{i}", "image": f"images/vn_{i}.jpg", "labels": {"amount_vnd": "5000"}}
             for i in range(1, 21)]
    set_path = tmp_path / "set.json"
    set_path.write_text(json.dumps({"bills": bills}), encoding="utf-8")
    prompts = tmp_path / "prompts.yaml"
    prompts.write_text("v1", encoding="utf-8")
    ref = tmp_path / "ref.json"
    run = str(root / "data" / "reader-runs" / "r1")
    common = ["--set", str(set_path), "--reference", str(ref), "--prompts", str(prompts),
              "--root", str(tmp_path / "no-images"), "--from-run", run]
    assert regression.main(["--record", *common]) == 0
    recorded = json.loads(ref.read_text(encoding="utf-8"))["bills"]
    assert recorded["vn_1"]["amount_vnd"] is True
    assert recorded["vn_3"]["amount_vnd"] is False  # error entry
    assert recorded["vn_20"]["amount_vnd"] is False  # missing entry
    assert regression.main(common) == 0
