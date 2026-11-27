"""Run-once guard and README recording for the ledger evaluation (15.9, 15.10)."""

from __future__ import annotations

import json

import pytest

from soibill.ledger.evaluation.protocol import (
    LedgerTestRunGuard,
    TestSetAlreadyUsedError,
    postprocess_seed,
    record_dataset_readme,
)


def test_second_test_run_refused_and_file_unchanged(tmp_path, capsys):
    path = tmp_path / "evaluation-results.json"
    path.write_text(json.dumps({"other_spec": {"x": 1}}), encoding="utf-8")
    guard = LedgerTestRunGuard(path)
    guard.check()  # unused
    guard.record_completed(42, {"genuine": 3}, run_date="2025-01-02")

    stored = path.read_bytes()
    data = json.loads(stored)
    assert data["other_spec"] == {"x": 1}
    assert data["ledger_reconcile"]["test_run"]["date"] == "2025-01-02"

    with pytest.raises(TestSetAlreadyUsedError):
        guard.record_completed(43, {"genuine": 9})
    with pytest.raises(SystemExit) as exc:
        guard.require_unused_or_exit()
    assert exc.value.code != 0
    assert "đã được dùng" in capsys.readouterr().err
    assert path.read_bytes() == stored


def test_empty_results_file_is_unused(tmp_path):
    path = tmp_path / "evaluation-results.json"
    path.write_text("{}", encoding="utf-8")
    assert not LedgerTestRunGuard(path).is_used()


def test_readme_records_seed_and_date_and_seed_is_deterministic(tmp_path):
    readme = tmp_path / "README.md"
    record_dataset_readme(readme, 7, "2025-03-04")
    text = readme.read_text(encoding="utf-8")
    assert "GLOBAL_SEED: 7" in text and "Download date: 2025-03-04" in text
    assert postprocess_seed(7, "a.png") == postprocess_seed(7, "a.png")
