"""Layer 4 inference: tile an image, run the ONNX model, merge the tile probabilities, score the image.

Contract: `inference_contract.json` and `runtime_plan.json` (tile 512, overlap 64, zero pad right and
bottom, mean over overlaps, image score = mean of the top 0.5% pixel probabilities). The functions are
pure numpy so that tests can run them with a fake session; only `open_session` needs onnxruntime.

The model takes RGB in 0..1 (normalisation and the three SRM noise channels are inside the model).
"""
from __future__ import annotations

import base64
import zlib
from pathlib import Path
from typing import Any

import numpy as np

from soibill.forensics import runtime

TOP_FRACTION = 0.005
LONG_SIDE_CAP = 2000
Coords = list[tuple[int, int]]
Shape = tuple[int, int, int, int]  # H, W, padded H, padded W


def capped_size(width: int, height: int, cap: int = LONG_SIDE_CAP) -> tuple[int, int]:
    """Size after the long-side cap. The Orchestrator uses it to plan tiles without decoding the image,
    and `cap_long_side` resizes to exactly this size, so both sides agree on the tile grid."""
    long_side = max(width, height)
    if long_side <= cap:
        return width, height
    scale = cap / long_side
    return max(1, round(width * scale)), max(1, round(height * scale))


def cap_long_side(image: Any, cap: int = LONG_SIDE_CAP) -> Any:
    """Shrink a PIL image so its long side is at most `cap` pixels (the same cap as the training
    post-processing); a smaller image is returned unchanged."""
    size = capped_size(image.size[0], image.size[1], cap)
    return image if size == tuple(image.size) else image.resize(size)


def _axis_starts(n: int, tile: int, step: int) -> list[int]:
    n = max(n, tile)
    return sorted(set(list(range(0, n - tile + 1, step)) + [n - tile]))


def tile_grid(height: int, width: int, tile: int | None = None, overlap: int | None = None) -> tuple[Coords, Shape]:
    """Top-left corners of the tiles and the padded shape. At least one tile; the last row and column
    end exactly at the padded edge."""
    tile = tile or runtime.tile_size()
    overlap = runtime.tile_overlap() if overlap is None else overlap
    step = tile - overlap
    hp, wp = max(height, tile), max(width, tile)
    coords = [(y, x) for y in _axis_starts(hp, tile, step) for x in _axis_starts(wp, tile, step)]
    return coords, (height, width, hp, wp)


def tile_count(height: int, width: int) -> int:
    return len(tile_grid(height, width)[0])


def cut_tiles(rgb: np.ndarray, coords: Coords, tile: int | None = None) -> np.ndarray:
    """(n, 3, tile, tile) float32 in 0..1 for the given corners; `rgb` is (H, W, 3) uint8."""
    tile = tile or runtime.tile_size()
    a = rgb.astype(np.float32) / 255.0
    h, w = a.shape[:2]
    a = np.pad(a, ((0, max(0, tile - h)), (0, max(0, tile - w)), (0, 0)))
    return np.stack([a[y:y + tile, x:x + tile] for y, x in coords]).transpose(0, 3, 1, 2).copy()


def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-z))


def run_tiles(session: Any, tiles: np.ndarray) -> np.ndarray:
    """Probabilities (n, tile, tile), one tile per run (batch 1, the measured best plan)."""
    out = [session.run(None, {"image": tiles[i:i + 1]})[0][0, 0] for i in range(len(tiles))]
    return sigmoid(np.stack(out)) if out else np.zeros((0,) + tiles.shape[2:], np.float32)


def merge(probs: np.ndarray, coords: Coords, shape: Shape, tile: int | None = None) -> np.ndarray:
    """Mean over overlapping tiles, cropped back to (H, W)."""
    tile = tile or runtime.tile_size()
    h, w, hp, wp = shape
    acc = np.zeros((hp, wp), np.float32)
    cnt = np.zeros((hp, wp), np.float32)
    for (y, x), p in zip(coords, probs):
        acc[y:y + tile, x:x + tile] += p
        cnt[y:y + tile, x:x + tile] += 1
    return (acc / np.maximum(cnt, 1))[:h, :w]


def topk_mean(values: np.ndarray, fraction: float = TOP_FRACTION) -> float:
    v = values.ravel()
    k = max(1, int(len(v) * fraction))
    return float(np.partition(v, -k)[-k:].mean())


def image_score(prob_map: np.ndarray) -> float:
    return topk_mean(prob_map, TOP_FRACTION)


def score_image(rgb: np.ndarray, session: Any) -> tuple[np.ndarray, float, int]:
    """Whole-image path: (probability map, image score, tile count)."""
    coords, shape = tile_grid(rgb.shape[0], rgb.shape[1])
    probs = run_tiles(session, cut_tiles(rgb, coords))
    pm = merge(probs, coords, shape)
    return pm, image_score(pm), len(coords)


# --- tile probabilities over the wire (fan-out across Lambda invocations) -------------------------------

def pack_probs(probs: np.ndarray) -> str:
    """uint16 quantisation (error under 2e-5), zlib, base64. Most of a tile is near zero, so it is small."""
    q = np.clip(np.rint(probs * 65535.0), 0, 65535).astype("<u2")
    return base64.b64encode(zlib.compress(q.tobytes(), 3)).decode("ascii")


def unpack_probs(text: str, n: int, tile: int | None = None) -> np.ndarray:
    tile = tile or runtime.tile_size()
    raw = zlib.decompress(base64.b64decode(text.encode("ascii")))
    q = np.frombuffer(raw, dtype="<u2")
    if q.size != n * tile * tile:
        raise ValueError("tile payload has the wrong size")
    return (q.astype(np.float32) / 65535.0).reshape(n, tile, tile)


def split_indexes(n_tiles: int, parts: int) -> list[list[int]]:
    """Contiguous, near-equal groups of tile indexes; never an empty group."""
    parts = max(1, min(parts, n_tiles))
    base, extra = divmod(n_tiles, parts)
    out, start = [], 0
    for i in range(parts):
        size = base + (1 if i < extra else 0)
        out.append(list(range(start, start + size)))
        start += size
    return out


def open_session(model_path: str | Path, threads: int = 2) -> Any:
    """ONNX Runtime CPU session with the measured plan (one session, `threads` intra-op threads)."""
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(model_path), so, providers=["CPUExecutionProvider"])


__all__ = [
    "capped_size", "cap_long_side", "tile_grid", "tile_count", "cut_tiles", "run_tiles", "merge", "image_score", "score_image",
    "pack_probs", "unpack_probs", "split_indexes", "open_session", "topk_mean",
]
