"""The forensics worker Lambda with a fake S3 and a fake ONNX session."""
import io
import os
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("FORENSICS_NO_PRELOAD", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "aws" / "lambda"))

import handler_forensics as hf  # noqa: E402
from soibill.forensics import inference  # noqa: E402
from tests.forensics.test_inference import FakeSession  # noqa: E402

KEY = "uploads/" + "A" * 22


class FakeS3:
    def __init__(self, data=b"", error=False):
        self.data, self.error = data, error

    def get_object(self, Bucket, Key):  # noqa: N803
        if self.error:
            raise RuntimeError("boom")
        return {"Body": io.BytesIO(self.data)}


def _png(w=924, h=2000):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 200, 200)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("UPLOAD_BUCKET", "bucket")
    monkeypatch.setattr(hf, "_COLD", True)
    hf.set_clients(s3=FakeS3(_png()), session=FakeSession())


def test_scores_the_requested_tiles_only():
    out = hf.handler({"image_key": KEY, "tile_indexes": [0, 3]})
    assert out["ok"] and out["n_tiles"] == 10 and out["size"] == [924, 2000]
    assert out["indexes"] == [0, 3] and out["cold"] is True
    assert inference.unpack_probs(out["probs"], 2).shape == (2, 512, 512)
    assert hf.handler({"image_key": KEY, "tile_indexes": [1]})["cold"] is False


@pytest.mark.parametrize("event", [
    None, {}, {"image_key": "x", "tile_indexes": [0]}, {"image_key": KEY, "tile_indexes": []},
    {"image_key": KEY, "tile_indexes": [0, 0]}, {"image_key": KEY, "tile_indexes": [-1]},
    {"image_key": KEY, "tile_indexes": [True]}, {"image_key": KEY, "tile_indexes": list(range(9))},
    {"image_key": "uploads/../../etc/passwd" + "A" * 22, "tile_indexes": [0]},
])
def test_rejects_bad_requests(event):
    assert hf.handler(event) == {"ok": False, "error": "INVALID_REQUEST"}


def test_tile_index_beyond_the_grid_is_invalid():
    assert hf.handler({"image_key": KEY, "tile_indexes": [10]})["error"] == "INVALID_REQUEST"


def test_storage_and_image_errors():
    hf.set_clients(s3=FakeS3(error=True))
    assert hf.handler({"image_key": KEY, "tile_indexes": [0]})["error"] == "STORAGE_ERROR"
    hf.set_clients(s3=FakeS3(b"not an image"))
    assert hf.handler({"image_key": KEY, "tile_indexes": [0]})["error"] == "IMAGE_UNREADABLE"


def test_model_unavailable(monkeypatch):
    hf.set_clients(session=None)
    monkeypatch.setenv("FORENSICS_MODEL_PATH", str(Path("does-not-exist.onnx")))
    assert hf.handler({"image_key": KEY, "tile_indexes": [0]})["error"] == "MODEL_UNAVAILABLE"


def test_worker_results_merge_to_the_whole_image_result():
    """Fan-out must give the same probability map as one pass over all tiles."""
    rgb = np.asarray(Image.open(io.BytesIO(_png())).convert("RGB"))
    whole, _, n = inference.score_image(rgb, FakeSession(hot_rows=(40, 90)))
    coords, shape = inference.tile_grid(rgb.shape[0], rgb.shape[1])
    probs = np.zeros((n, 512, 512), np.float32)
    for group in inference.split_indexes(n, 5):
        hf.set_clients(session=FakeSession(hot_rows=(40, 90)))
        out = hf.handler({"image_key": KEY, "tile_indexes": group})
        probs[group] = inference.unpack_probs(out["probs"], len(group))
    merged = inference.merge(probs, coords, shape)
    assert np.abs(merged - whole).max() < 1e-4
