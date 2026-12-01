"""Layer 4: locked thresholds, read from `thresholds.json` (locked on the validation split, never edited)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

THRESHOLDS_PATH = Path(__file__).resolve().parent / "thresholds.json"
DEFAULT_DOMAIN = "soibill_vn_synthetic"


@lru_cache(maxsize=1)
def _all() -> dict:
    with THRESHOLDS_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def domain_thresholds(domain: str = DEFAULT_DOMAIN) -> dict:
    """`image_threshold`, `field_threshold`, `pixel_threshold` and `tile_policy` of one domain."""
    domains = _all()["domains"]
    if domain not in domains:
        raise KeyError(f"no locked thresholds for domain {domain!r}")
    return dict(domains[domain])


def locked_on() -> str:
    return str(_all()["locked_on"])
