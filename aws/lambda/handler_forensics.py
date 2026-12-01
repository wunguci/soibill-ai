"""Lambda: handler_forensics. A worker that scores some tiles of one uploaded image.

The Orchestrator fans one image out over several invocations (each a few of the ~10 tiles of a bill) and
merges the tile probabilities itself, because one invocation of all tiles takes 15 to 18 seconds on CPU,
more than a check may take.

Event:   {"image_key": "uploads/<id>", "tile_indexes": [0, 1]}
Reply:   {"ok": true, "n_tiles": 10, "size": [w, h], "indexes": [0, 1], "probs": "<packed>", "cold": bool,
          "timings_ms": {"load": .., "decode": .., "inference": .., "total": ..}}
         {"ok": false, "error": "INVALID_REQUEST" | "IMAGE_UNREADABLE" | "MODEL_UNAVAILABLE" | "STORAGE_ERROR"}

No image, score or file name is logged. The model file is in the image (`models/forensics/model.onnx`).
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import numpy as np

from soibill.forensics import inference

LOG = logging.getLogger("soibill.forensics")
MAX_TILES_PER_CALL = 8
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_IMAGE_KEY = re.compile(r"^uploads/[A-Za-z0-9_-]{22,64}$")

_CLIENTS: dict[str, Any] = {}
_SESSION: Any = None
_COLD = True


def set_clients(**clients: Any) -> None:
    """For tests: replace the S3 client, or the ONNX session under the name `session`."""
    global _SESSION
    for name, client in clients.items():
        if name == "session":
            _SESSION = client
        else:
            _CLIENTS[name] = client


def _s3() -> Any:
    if "s3" not in _CLIENTS:
        import boto3

        _CLIENTS["s3"] = boto3.client("s3")
    return _CLIENTS["s3"]


def model_path() -> Path:
    env = os.environ.get("FORENSICS_MODEL_PATH")
    if env:
        return Path(env)
    root = Path(os.environ.get("LAMBDA_TASK_ROOT", Path(__file__).resolve().parents[2]))
    return root / "models" / "forensics" / "model.onnx"


def _session() -> Any:
    global _SESSION
    if _SESSION is None:
        _SESSION = inference.open_session(model_path(), threads=int(os.environ.get("FORENSICS_THREADS", "2")))
    return _SESSION


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


def _valid(event: Any) -> tuple[str, list[int]] | None:
    if not isinstance(event, dict):
        return None
    key, idx = event.get("image_key"), event.get("tile_indexes")
    if not isinstance(key, str) or not _IMAGE_KEY.match(key):
        return None
    if not isinstance(idx, list) or not 1 <= len(idx) <= MAX_TILES_PER_CALL:
        return None
    if any(isinstance(i, bool) or not isinstance(i, int) or i < 0 for i in idx) or len(set(idx)) != len(idx):
        return None
    return key, list(idx)


def handler(event: Any, context: Any = None) -> dict:
    global _COLD
    t0 = time.perf_counter()
    cold, _COLD = _COLD, False
    ok = _valid(event)
    if ok is None:
        return _fail("INVALID_REQUEST")
    key, indexes = ok

    t_load = time.perf_counter()
    try:
        session = _session()
    except Exception as exc:  # noqa: BLE001
        LOG.error("model_unavailable %s", type(exc).__name__)
        return _fail("MODEL_UNAVAILABLE")
    load_ms = _ms(t_load)

    t_dec = time.perf_counter()
    try:
        obj = _s3().get_object(Bucket=os.environ["UPLOAD_BUCKET"], Key=key)
        data = obj["Body"].read(MAX_IMAGE_BYTES + 1)
    except Exception as exc:  # noqa: BLE001
        LOG.warning("storage_error %s", type(exc).__name__)
        return _fail("STORAGE_ERROR")
    if len(data) > MAX_IMAGE_BYTES:
        return _fail("IMAGE_UNREADABLE")
    try:
        from PIL import Image

        image = inference.cap_long_side(Image.open(io.BytesIO(data)).convert("RGB"))
        rgb = np.asarray(image)
    except Exception:  # noqa: BLE001
        return _fail("IMAGE_UNREADABLE")
    coords, _shape = inference.tile_grid(rgb.shape[0], rgb.shape[1])
    if max(indexes) >= len(coords):
        return _fail("INVALID_REQUEST")
    decode_ms = _ms(t_dec)

    t_inf = time.perf_counter()
    try:
        probs = inference.run_tiles(session, inference.cut_tiles(rgb, [coords[i] for i in indexes]))
    except Exception as exc:  # noqa: BLE001
        LOG.error("inference_failed %s", type(exc).__name__)
        return _fail("MODEL_UNAVAILABLE")
    inference_ms = _ms(t_inf)
    return {
        "ok": True, "n_tiles": len(coords), "size": [int(rgb.shape[1]), int(rgb.shape[0])], "indexes": indexes,
        "probs": inference.pack_probs(probs), "cold": cold,
        "timings_ms": {"load": load_ms, "decode": decode_ms, "inference": inference_ms, "total": _ms(t0)},
    }


def _preload() -> None:
    """Load the model during init so the first invocation does not pay for it. A failure is not fatal:
    the handler tries again and answers MODEL_UNAVAILABLE."""
    if os.environ.get("FORENSICS_NO_PRELOAD") == "1" or not model_path().is_file():
        return
    try:
        _session()
    except Exception:  # noqa: BLE001
        LOG.error("preload_failed")


_preload()
_ = json
