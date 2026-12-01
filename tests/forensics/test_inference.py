"""Tile planning, merging, scoring and the wire format of the forensics core (no model file needed)."""
import numpy as np
import pytest

from soibill.forensics import heatmap, inference, ondemand, threshold


class FakeSession:
    """Returns a constant logit map per tile, or a stripe, so the merge can be checked."""

    def __init__(self, logit=-8.0, hot_rows=None):
        self.logit, self.hot_rows, self.calls = logit, hot_rows, 0

    def run(self, _names, feed):
        self.calls += 1
        n = feed["image"].shape[0]
        out = np.full((n, 1, 512, 512), self.logit, np.float32)
        if self.hot_rows:
            out[:, :, self.hot_rows[0]:self.hot_rows[1], :] = 9.0
        return [out]


def test_capped_size_matches_resize():
    from PIL import Image

    assert inference.capped_size(924, 2000) == (924, 2000)
    w, h = inference.capped_size(1500, 4000)
    assert max(w, h) == 2000
    img = inference.cap_long_side(Image.new("RGB", (1500, 4000)))
    assert img.size == (w, h)


def test_tile_grid_counts():
    assert inference.tile_count(2000, 924) == 10
    assert inference.tile_count(100, 100) == 1
    coords, shape = inference.tile_grid(2000, 924)
    assert shape == (2000, 924, 2000, 924)
    assert coords[0] == (0, 0)
    assert max(y for y, _ in coords) == 2000 - 512
    assert max(x for _, x in coords) == 924 - 512


def test_cut_tiles_pads_small_images_with_zero():
    rgb = np.full((100, 80, 3), 255, np.uint8)
    coords, _ = inference.tile_grid(100, 80)
    t = inference.cut_tiles(rgb, coords)
    assert t.shape == (1, 3, 512, 512)
    assert t[0, 0, 0, 0] == 1.0 and t[0, 0, 200, 200] == 0.0


def test_merge_is_the_mean_over_overlaps():
    coords, shape = inference.tile_grid(600, 600)
    probs = np.stack([np.full((512, 512), float(i), np.float32) for i in range(len(coords))])
    pm = inference.merge(probs, coords, shape)
    assert pm.shape == (600, 600)
    assert pm[0, 0] == pytest.approx(0.0)
    assert 0.0 < pm[300, 300] < len(coords) - 1


def test_score_image_with_fake_session():
    rgb = np.zeros((2000, 924, 3), np.uint8)
    pm, score, n = inference.score_image(rgb, FakeSession(logit=-8.0))
    assert n == 10 and pm.shape == (2000, 924)
    assert score < 0.01
    pm2, score2, _ = inference.score_image(rgb, FakeSession(hot_rows=(100, 140)))
    assert score2 > 0.99


def test_topk_mean_uses_the_top_half_percent():
    v = np.zeros(1000, np.float32)
    v[:5] = 1.0
    assert inference.topk_mean(v, 0.005) == pytest.approx(1.0)


def test_pack_roundtrip_is_close_and_small():
    rng = np.random.default_rng(42)
    a = np.zeros((3, 512, 512), np.float32)
    a[1, 100:140, 50:300] = rng.random((40, 250)).astype(np.float32)
    text = inference.pack_probs(a)
    b = inference.unpack_probs(text, 3)
    assert np.abs(a - b).max() < 2e-5
    assert len(text) < 3 * 512 * 512 * 2


def test_unpack_rejects_wrong_size():
    with pytest.raises(ValueError):
        inference.unpack_probs(inference.pack_probs(np.zeros((2, 512, 512), np.float32)), 3)


def test_split_indexes_covers_every_tile_once():
    for n, parts in ((10, 5), (10, 3), (3, 5), (1, 4)):
        groups = inference.split_indexes(n, parts)
        flat = [i for g in groups for i in g]
        assert sorted(flat) == list(range(n)) and all(groups)


def test_thresholds_are_the_locked_ones():
    t = threshold.domain_thresholds("soibill_vn_synthetic")
    assert t["image_threshold"] == 0.9873 and t["pixel_threshold"] == 0.7
    with pytest.raises(KeyError):
        threshold.domain_thresholds("nope")


def test_heatmap_paints_only_hot_pixels():
    pm = np.zeros((50, 60), np.float32)
    pm[10:20, 5:25] = 0.95
    rgba = heatmap.overlay_rgba(pm, 0.7)
    assert rgba[15, 10, 3] > 0 and rgba[0, 0, 3] == 0
    assert heatmap.hot_box(pm, 0.7) == [5, 10, 25, 20]
    assert heatmap.hot_box(np.zeros((5, 5), np.float32), 0.7) is None
    assert heatmap.overlay_png(pm, 0.7)[:8] == b"\x89PNG\r\n\x1a\n"


def _stored_result():
    return {
        "verdict": "NOT_FOUND", "risk_level": "low", "flags": ["FUSION_MODEL_UNAVAILABLE"],
        "forensics": {"image_score": None, "image_key_field": None, "image_above_threshold": None,
                      "heatmap_key": None, "heatmap_url": None, "image_url": None, "highlight": None,
                      "status": "SKIPPED_NOT_DEPLOYED"},
        "pipeline": {"forensics": {"forensics_status": "SKIPPED_NOT_DEPLOYED", "missing_key_fields": []},
                     "fusion": {"hard_rules_applied": [], "risk_source": "rules_only",
                                "layer_status": {"reader": "OK", "ledger": "OK", "consistency": "OK",
                                                 "forensics": "SKIPPED_NOT_DEPLOYED"}}},
        "forensics_state": "SKIPPED",
    }


def test_apply_keeps_the_verdict_and_gates_the_heatmap():
    pm_low = np.full((600, 500), 0.1, np.float32)
    s_low = ondemand.summarise(pm_low)
    out = ondemand.apply_to_result(_stored_result(), s_low, "heatmaps/x.png")
    assert out["verdict"] == "NOT_FOUND" and out["risk_level"] == "low"
    assert out["flags"] == ["FUSION_MODEL_UNAVAILABLE"]
    assert out["forensics_state"] == "DONE" and out["forensics"]["heatmap_key"] is None
    assert out["forensics"]["image_above_threshold"] is False

    pm_hi = np.zeros((600, 500), np.float32)
    pm_hi[100:140, 50:300] = 0.999
    s_hi = ondemand.summarise(pm_hi)
    assert s_hi["image_above_threshold"] is True and s_hi["hot_box"] == [50, 100, 300, 140]
    out2 = ondemand.apply_to_result(_stored_result(), s_hi, "heatmaps/x.png")
    assert out2["forensics"]["heatmap_key"] == "heatmaps/x.png"
    assert out2["verdict"] == "NOT_FOUND"


def test_apply_failure_marks_failed_without_touching_the_verdict():
    out = ondemand.apply_failure(_stored_result())
    assert out["forensics_state"] == "FAILED" and out["verdict"] == "NOT_FOUND"
    assert out["forensics"]["status"] == "MODEL_UNAVAILABLE"
