"""Shared Hypothesis profile for the fusion tests.

At least 100 examples, derandomized so a run is repeatable, and the shrunk counterexample with
its reproduce blob is printed on failure. `GLOBAL_SEED` (default 42) is shown in the report header.
"""
from __future__ import annotations

import os

from hypothesis import HealthCheck, settings

GLOBAL_SEED = int(os.environ.get("GLOBAL_SEED", "42") or "42")

settings.register_profile(
    "soibill-fusion",
    max_examples=100,
    derandomize=True,
    print_blob=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("soibill-fusion")


def pytest_configure(config):
    # Registered here so pyproject.toml stays unchanged (docs/DECISIONS.md). The save hook runs
    # `-m "not slow"`; the full `pytest tests` run before a commit still runs these tests.
    config.addinivalue_line(
        "markers", "slow: long property tests (10,000 examples); skipped by the save hook"
    )


def pytest_report_header(config):
    return f"fusion tests: GLOBAL_SEED={GLOBAL_SEED}, hypothesis profile soibill-fusion"
