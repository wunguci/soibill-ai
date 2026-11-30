"""Repository-wide pytest setup.

Marker `requires_data(*paths)`: the test reads files under data/ that come from
soibill-handoff-data.zip and are not all tracked in git. When any listed path (relative to the
repo root) is missing, the test is skipped with the missing path named, instead of failing.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "requires_data(*paths): needs files under data/ (from soibill-handoff-data.zip); "
        "skipped when one is missing",
    )


def pytest_collection_modifyitems(config, items):
    for item in items:
        for marker in item.iter_markers(name="requires_data"):
            missing = [p for p in marker.args if not (ROOT / p).exists()]
            if missing:
                item.add_marker(pytest.mark.skip(reason="missing data: " + ", ".join(missing)))
