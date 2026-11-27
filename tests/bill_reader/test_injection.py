from soibill.bill_reader.evaluation.injection import render_markdown, run_and_record
from soibill.bill_reader.models import (
    FIELD_KEYS,
    VerifiedField,
    BillReading,
    all_unreadable_fields,
)


def _fake_reader(data: bytes) -> BillReading:
    fields = all_unreadable_fields()
    fields["amount_vnd"] = VerifiedField("100000", 1, None, "READ")
    if data == b"bad":
        fields["amount_vnd"] = VerifiedField("999", 1, None, "READ")
    return BillReading(fields=fields)


def test_injection_runner_counts_and_records(tmp_path):
    (tmp_path / "injected").mkdir()
    (tmp_path / "original").mkdir()
    for i, inj in enumerate([b"ok", b"bad"]):
        (tmp_path / "injected" / f"{i}.png").write_bytes(inj)
        (tmp_path / "original" / f"{i}.png").write_bytes(b"ok")
    report = run_and_record(tmp_path, _fake_reader, global_seed=42, download_date="2025-01-02")
    assert report["score"] == "1/2" and not report["passed"]
    assert report["negative_results"][0]["differences"][0]["element"] == "amount_vnd"
    assert "amount_vnd" in render_markdown(report)
    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "GLOBAL_SEED: 42" in readme and "Download date: 2025-01-02" in readme
    assert len(FIELD_KEYS) == 9
