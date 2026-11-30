"""Unit tests: forensics result builders, runtime plan and config (tasks 1.1, 1.2)."""
from __future__ import annotations

import pytest

from soibill import config
from soibill.forensics import runtime
from soibill.forensics.result import (
    build_config_error,
    build_invalid_result,
    build_result,
    build_skipped_result,
    build_timings,
    build_unavailable_result,
    deserialize_forensics_result,
    deserialize_image_meta,
    serialize_forensics_result,
    serialize_image_meta,
    validate_forensics_result,
)
from soibill.forensics.types import (
    FORENSICS_STATUSES,
    KEY_FIELD_GROUPS,
    SCORED_FIELDS,
    UNAVAILABLE_CAUSES,
)

TOP_KEYS = [
    "fields", "forensics", "forensics_status", "missing_key_fields", "flags",
    "image_meta", "model_version", "domain", "timings_ms",
]
META = {
    "width": 1080, "height": 2340, "format": "PNG", "matches_phone_screen": True,
    "jpeg_recompression_count": None, "exif_present": False, "exif_software": None,
}


def _ok_result() -> dict:
    fields = [
        {"name": n, "bbox": [1, 2, 3, 4], "forensic_score": 0.1, "above_threshold": False}
        for n in SCORED_FIELDS
    ]
    forensics = {
        "image_score": 0.2, "heatmap_key": "heatmaps/chk_abc.png",
        "image_key_field": "txn_id", "image_threshold": 0.9873, "image_above_threshold": False,
    }
    return build_result(
        status="OK", fields=fields, forensics=forensics, missing_key_fields=[], flags=[],
        image_meta=META, model_version="soibill-forensics-v2", domain="soibill_vn_synthetic",
        timings_ms=build_timings(inference=100, total=120),
    )


def test_runtime_plan_values():
    plan = runtime.runtime_plan()
    assert "estimate_lambda" not in plan
    assert plan["parallel"] == {
        "sessions": 1, "intra_op_threads": "vcpu_count", "inter_op_threads": 1, "batch": 1,
        "assignment": "all tiles in one session, one tile per run",
    }
    assert (runtime.tile_size(), runtime.tile_overlap()) == (512, 64)
    assert plan["tile_policy"] == "full"
    assert runtime.precision() == "fp32"
    assert runtime.onnx_file_name() == "model.onnx"
    assert runtime.model_name() == "soibill-forensics-v2"
    assert "kaggle_cpu" in plan and "score_check" in plan


def test_inference_contract_loaded():
    contract = runtime.inference_contract()
    assert contract["input"]["name"] == "image"
    assert contract["output"]["name"] == "logits"


def test_forensics_config(monkeypatch):
    monkeypatch.delenv("FORENSICS_MODEL_PATH", raising=False)
    assert config.forensics_model_path() == ""
    monkeypatch.setenv("FORENSICS_MODEL_PATH", " models/forensics/model.onnx ")
    assert config.forensics_model_path() == "models/forensics/model.onnx"
    assert config.REQUIRED_FORENSICS_ENV == (
        "AWS_REGION", "UPLOAD_BUCKET", "FORENSICS_MODEL_PATH", "GLOBAL_SEED",
    )


def test_skipped_status_is_a_forensics_status():
    assert "SKIPPED_NOT_DEPLOYED" in FORENSICS_STATUSES


def test_skipped_result_is_neutral_and_fixed_shape():
    result = build_skipped_result(domain="soibill_vn_synthetic")
    assert list(result) == TOP_KEYS
    assert result["forensics_status"] == "SKIPPED_NOT_DEPLOYED"
    assert [f["name"] for f in result["fields"]] == list(SCORED_FIELDS)
    assert all(f["forensic_score"] is None and f["above_threshold"] is None for f in result["fields"])
    assert all(v is None for k, v in result["forensics"].items())
    assert result["model_version"] is None and result["image_meta"] is None
    assert result["flags"] == []
    assert deserialize_forensics_result(serialize_forensics_result(result)) == result


def test_invalid_and_unavailable_results():
    invalid = build_invalid_result()
    assert invalid["forensics_status"] == "INVALID_INPUT"
    assert invalid["forensics"]["image_threshold"] is None
    assert invalid["domain"] is None
    for cause in UNAVAILABLE_CAUSES:
        res = build_unavailable_result(
            cause, domain="document_scan", image_meta=META, image_threshold=0.9884,
            timings_ms=build_timings(meta=5, total=8),
        )
        assert list(res) == TOP_KEYS
        assert res["forensics_status"] == "MODEL_UNAVAILABLE"
        assert res["image_meta"] == META
        assert res["timings_ms"]["total"] == 8
        expected = None if cause == "THRESHOLDS_UNAVAILABLE" else 0.9884
        assert res["forensics"]["image_threshold"] == expected
        assert res["forensics"]["image_score"] is None
        assert res["model_version"] is None
    with pytest.raises(ValueError):
        build_unavailable_result("SOMETHING_ELSE")


def test_config_error_is_single_key():
    assert build_config_error() == {"error_code": "CONFIG_ERROR"}


def test_build_timings():
    t = build_timings(load=1, meta=2, inference=30, score=4, store=5, total=10)
    assert list(t) == ["load", "meta", "inference", "score", "store", "total"]
    assert t["total"] == 30
    with pytest.raises(ValueError):
        build_timings(load=-1)
    with pytest.raises(ValueError):
        build_timings(meta=True)


def test_ok_result_round_trip_and_meta_round_trip():
    result = _ok_result()
    assert deserialize_forensics_result(serialize_forensics_result(result)) == result
    assert deserialize_image_meta(serialize_image_meta(META)) == META


def test_validation_rejects_bad_shapes():
    result = _ok_result()
    bad = {**result, "extra": 1}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)
    bad = {**result, "forensics_status": "RECEIVED"}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)
    bad = {**result, "flags": ["TAMPERED_SUSPECTED"]}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)
    bad = {**result, "flags": ["this is a Scam"]}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)
    bad = {**result, "fields": list(reversed(result["fields"]))}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)
    bad = {**result, "forensics": {**result["forensics"], "image_key_field": None}}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)


def test_key_field_groups_order():
    assert KEY_FIELD_GROUPS == ("amount_vnd", "datetime", "txn_id", "receiver")


# --- review 29/11: results without model scores, Vietnamese banned phrases --------------------
import copy  # noqa: E402

NO_SCORE_BUILDERS = {
    "SKIPPED_NOT_DEPLOYED": lambda: build_skipped_result(domain="soibill_vn_synthetic"),
    "INVALID_INPUT": lambda: build_invalid_result(domain="document_scan"),
    "MODEL_UNAVAILABLE": lambda: build_unavailable_result("RUNTIME_ERROR", image_threshold=0.9873),
}


@pytest.mark.parametrize("status", sorted(NO_SCORE_BUILDERS))
def test_no_score_statuses_reject_any_score(status):
    base = NO_SCORE_BUILDERS[status]()
    validate_forensics_result(base)  # the builders themselves are valid
    mutations = [
        lambda r: r["forensics"].update(image_score=0.99, image_key_field="txn_id"),
        lambda r: r["forensics"].update(image_above_threshold=True),
        lambda r: r["forensics"].update(heatmap_key="heatmaps/chk_x.png"),
        lambda r: r["fields"][0].update(forensic_score=0.5),
        lambda r: r["fields"][2].update(above_threshold=False),
    ]
    for mutate in mutations:
        bad = copy.deepcopy(base)
        mutate(bad)
        with pytest.raises(ValueError):
            validate_forensics_result(bad)


def test_unavailable_keeps_the_image_threshold_rule():
    r = build_unavailable_result("TIMEOUT", image_threshold=0.9884)
    assert r["forensics"]["image_threshold"] == 0.9884
    validate_forensics_result(r)


def test_scored_statuses_still_accept_scores():
    r = _ok_result()
    for status in ("OK", "PARTIAL", "NO_KEY_FIELDS"):
        validate_forensics_result({**r, "forensics_status": status})


@pytest.mark.parametrize("phrase", ["ảnh giả", "Bill giả", "LỪA ĐẢO", "gian lận", "fake bill", "Scam"])
def test_vietnamese_and_english_banned_phrases(phrase):
    bad = {**_ok_result(), "flags": [f"note: {phrase}"]}
    with pytest.raises(ValueError):
        validate_forensics_result(bad)


def test_simulated_data_label_is_not_banned():
    ok = {**_ok_result(), "flags": ["Dữ liệu giả lập"]}
    validate_forensics_result(ok)


def test_skipped_missing_key_fields_means_not_checked():
    # All four groups are listed because the image was not checked, not because the bill lacks them.
    assert build_skipped_result()["missing_key_fields"] == ["amount_vnd", "datetime", "txn_id", "receiver"]
