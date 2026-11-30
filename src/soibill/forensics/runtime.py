"""Layer 4: runtime plan and inference contract, loaded once from the package JSON files."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent
RUNTIME_PLAN_PATH = _PKG_DIR / "runtime_plan.json"
INFERENCE_CONTRACT_PATH = _PKG_DIR / "inference_contract.json"


@lru_cache(maxsize=1)
def runtime_plan() -> dict:
    with RUNTIME_PLAN_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def inference_contract() -> dict:
    with INFERENCE_CONTRACT_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def tile_size() -> int:
    return int(runtime_plan()["tile"])


def tile_overlap() -> int:
    return int(runtime_plan()["overlap"])


def precision() -> str:
    return str(runtime_plan()["precision"])


def onnx_file_name() -> str:
    return str(runtime_plan()["onnx"])


def model_name() -> str:
    return str(runtime_plan()["model"])
