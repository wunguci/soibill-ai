"""Run the forensics model once over the four demo bills and write frontend/public/demo/forensics.json.

The demo bills are answered from a cache and their images are not kept, so the on-demand route cannot run
for them. Their forensics result is computed here with the same model, the same tiling and the same locked
threshold, then shipped with the page and labelled "tính sẵn". Only the yes/no against the locked image
threshold is stored, never the score.

    python scripts/precompute-demo-forensics.py            (needs models/forensics/model.onnx, about 1 minute)
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from soibill.forensics import inference, ondemand, runtime, threshold  # noqa: E402

DEMO = ROOT / "frontend" / "public" / "demo"
MODEL = ROOT / "models" / "forensics" / "model.onnx"


def main() -> int:
    if not MODEL.is_file():
        print(f"missing {MODEL}", file=sys.stderr)
        return 2
    session = inference.open_session(MODEL, threads=4)
    manifest = json.loads((DEMO / "demo.json").read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for scenario in manifest["scenarios"]:
        name = scenario.get("file")
        if not name:
            continue
        rgb = np.asarray(inference.cap_long_side(Image.open(DEMO / name).convert("RGB")))
        pm, _score, _n = inference.score_image(rgb, session)
        summary = ondemand.summarise(pm)
        out[name] = {"image_above_threshold": summary["image_above_threshold"]}
        print(f"{name}: above={summary['image_above_threshold']}")
    payload = {
        "model": runtime.model_name(),
        "image_threshold": threshold.domain_thresholds()["image_threshold"],
        "computed_on": date.today().isoformat(),
        "note": "Tính sẵn bằng cùng mô hình và ngưỡng đã khóa; chỉ lưu có hay không vượt ngưỡng.",
        "scenarios": out,
    }
    (DEMO / "forensics.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", DEMO / "forensics.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
