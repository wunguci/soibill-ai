"""On-demand image forensics: summarise a probability map and apply it to a stored CheckResult.

The check verdict is NOT changed here. The thresholds of the fusion layer were locked without
forensics, so the image score is shown as extra evidence only (docs/DECISIONS.md, 01/12).
"""
from __future__ import annotations

import copy
from typing import Any

import numpy as np

from soibill.forensics import heatmap, inference, threshold

STATUS_OK = "OK"


def summarise(prob_map: np.ndarray, domain: str = threshold.DEFAULT_DOMAIN) -> dict[str, Any]:
    t = threshold.domain_thresholds(domain)
    score = round(inference.image_score(prob_map), 4)
    return {
        "image_score": score,
        "image_threshold": float(t["image_threshold"]),
        "image_above_threshold": bool(score >= float(t["image_threshold"])),
        "pixel_threshold": float(t["pixel_threshold"]),
        "hot_pixels": int(heatmap.hot_mask(prob_map, float(t["pixel_threshold"])).sum()),
        "hot_box": heatmap.hot_box(prob_map, float(t["pixel_threshold"])),
        "size": [int(prob_map.shape[1]), int(prob_map.shape[0])],
    }


def apply_to_result(result: dict, summary: dict, heatmap_key: str | None) -> dict:
    """A copy of the stored result with the forensics view filled in and `forensics_state` DONE.
    Verdict, risk, flags and every other field stay as stored. The heat map key is kept only when the
    score is above the locked threshold."""
    out = copy.deepcopy(result)
    above = bool(summary["image_above_threshold"])
    out["forensics"].update(
        image_score=summary["image_score"],
        image_key_field=None,
        image_above_threshold=above,
        heatmap_key=heatmap_key if above else None,
        heatmap_url=None,
        highlight=None,
        status=STATUS_OK,
    )
    out["pipeline"]["forensics"]["forensics_status"] = STATUS_OK
    out["pipeline"]["fusion"]["layer_status"]["forensics"] = STATUS_OK
    out["forensics_state"] = "DONE"
    return out


def apply_failure(result: dict) -> dict:
    """The check keeps its verdict; the forensics view says the check could not run."""
    out = copy.deepcopy(result)
    out["forensics"].update(image_score=None, image_above_threshold=None, heatmap_key=None, heatmap_url=None,
                            highlight=None, status="MODEL_UNAVAILABLE")
    out["pipeline"]["forensics"]["forensics_status"] = "MODEL_UNAVAILABLE"
    out["pipeline"]["fusion"]["layer_status"]["forensics"] = "ERROR"
    out["forensics_state"] = "FAILED"
    return out
