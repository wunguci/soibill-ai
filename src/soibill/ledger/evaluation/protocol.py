"""Split discipline and dataset recording for the ledger-reconcile evaluation.

Covers requirements 15.8 to 15.12. Shared pieces (seeded random post-process,
validation ids, dataset README recording) are reused from the bill-reader
protocol; only the test-run record differs: it lives in
``data/metrics/evaluation-results.json`` under the ``ledger_reconcile`` key.

Only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa are allowed.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, NoReturn

from soibill.bill_reader.evaluation.protocol import (
    ALLOWED_BRANDS,
    POSTPROCESS_PATH,
    ProtocolError,
    SplitAccessError,
    TestSetAlreadyUsedError,
    apply_random_postprocess,
    load_postprocess,
    postprocess_seed,
    read_validation_ids,
    record_dataset_readme,
)

__all__ = [
    "ALLOWED_BRANDS",
    "POSTPROCESS_PATH",
    "RESULTS_KEY",
    "RESULTS_PATH",
    "LedgerTestRunGuard",
    "ProtocolError",
    "SplitAccessError",
    "TestSetAlreadyUsedError",
    "apply_random_postprocess",
    "load_postprocess",
    "postprocess_seed",
    "read_validation_ids",
    "record_dataset_readme",
]

REPO_ROOT = Path(__file__).resolve().parents[4]
RESULTS_PATH = REPO_ROOT / "data" / "metrics" / "evaluation-results.json"
RESULTS_KEY = "ledger_reconcile"
EXIT_TEST_ALREADY_USED = 2


def _load_results(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ProtocolError(f"{path} phải chứa một đối tượng JSON.")
    return data


class LedgerTestRunGuard:
    """Run-once guard for the test split, backed by ``evaluation-results.json``.

    A completed run is recorded as ``{"ledger_reconcile": {"test_run":
    {"completed": true, "global_seed": ..., "date": ..., ...}}}``. Other
    top-level keys written by other specs are preserved. An existing
    completed record is never modified.
    """

    def __init__(self, results_path: Path | str | None = None) -> None:
        self.results_path = Path(results_path) if results_path is not None else RESULTS_PATH

    def is_used(self) -> bool:
        section = _load_results(self.results_path).get(RESULTS_KEY)
        if not isinstance(section, dict):
            return False
        run = section.get("test_run")
        return isinstance(run, dict) and run.get("completed") is True

    def message(self) -> str:
        return (
            "Tập kiểm tra đã được dùng: kết quả lần chạy đã hoàn tất nằm trong "
            f"{self.results_path}. Chỉ được chạy một lần; không chạy lại."
        )

    def check(self) -> None:
        """Raise ``TestSetAlreadyUsedError`` if a completed run is stored.

        Reads only; the stored file is left unchanged.
        """
        if self.is_used():
            raise TestSetAlreadyUsedError(self.message())

    def require_unused_or_exit(self) -> None:
        """Command-line entry: print the error and exit non-zero, running no bill."""
        try:
            self.check()
        except TestSetAlreadyUsedError as exc:
            _exit_with(str(exc))

    def record_completed(
        self,
        global_seed: int | str,
        group_sizes: dict[str, int],
        figures: dict[str, Any] | None = None,
        run_date: str | _dt.date | None = None,
    ) -> dict[str, Any]:
        """Add the completed test run under ``ledger_reconcile``, keeping all
        other content of the file. Refuses if a completed run already exists."""
        self.check()
        if run_date is None:
            date_str = _dt.date.today().isoformat()
        elif isinstance(run_date, _dt.date):
            date_str = run_date.isoformat()
        else:
            date_str = _dt.date.fromisoformat(str(run_date)).isoformat()

        data = _load_results(self.results_path)
        section = data.get(RESULTS_KEY)
        if not isinstance(section, dict):
            section = {}
        run: dict[str, Any] = {
            "completed": True,
            "global_seed": str(global_seed),
            "date": date_str,
            "group_sizes": dict(group_sizes),
        }
        if figures:
            run["figures"] = figures
        section["test_run"] = run
        data[RESULTS_KEY] = section

        self.results_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.results_path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self.results_path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return run


def _exit_with(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(EXIT_TEST_ALREADY_USED)
