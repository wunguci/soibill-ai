"""Layer 4: the heat map. A transparent PNG the size of the (capped) image; only pixels whose
probability reaches the locked pixel threshold are painted."""
from __future__ import annotations

import io

import numpy as np


def hot_mask(prob_map: np.ndarray, pixel_threshold: float) -> np.ndarray:
    return prob_map >= pixel_threshold


def hot_box(prob_map: np.ndarray, pixel_threshold: float) -> list[int] | None:
    """[x0, y0, x1, y1] around the hot pixels, or None when there are none."""
    ys, xs = np.where(hot_mask(prob_map, pixel_threshold))
    if ys.size == 0:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def overlay_rgba(prob_map: np.ndarray, pixel_threshold: float) -> np.ndarray:
    """(H, W, 4) uint8: red where hot, alpha growing with the probability, transparent elsewhere."""
    h, w = prob_map.shape
    out = np.zeros((h, w, 4), np.uint8)
    mask = hot_mask(prob_map, pixel_threshold)
    span = max(1e-6, 1.0 - pixel_threshold)
    strength = np.clip((prob_map - pixel_threshold) / span, 0.0, 1.0)
    out[mask, 0] = 220
    out[mask, 1] = 38
    out[mask, 2] = 38
    out[..., 3] = np.where(mask, (90 + 120 * strength).astype(np.uint8), 0)
    return out


def overlay_png(prob_map: np.ndarray, pixel_threshold: float) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(overlay_rgba(prob_map, pixel_threshold), "RGBA").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
