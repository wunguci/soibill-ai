"""POST /check/{id}/forensics: fan-out over the forensics worker, merge, store; verdict untouched."""
from __future__ import annotations

import io
import json
import os

import pytest
from PIL import Image

os.environ.setdefault("FORENSICS_NO_PRELOAD", "1")

from soibill.fusion.result import validate_check_result  # noqa: E402
from tests.forensics.test_inference import FakeSession  # noqa: E402

from .fake_aws import FakeLambda  # noqa: E402
from .lambda_modules import load  # noqa: E402
from .test_orchestrator import ENV, KEY, OTHER, TOKEN, World, _body, _check, _event, orch  # noqa: E402,F401
from .test_orchestrator import env  # noqa: E402,F401  (autouse fixture)

hf = load("handler_forensics")


def _big_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (924, 2000), (210, 220, 230)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def forensics_env(monkeypatch):
    monkeypatch.setenv("FORENSICS_FUNCTION", "forensics")
    monkeypatch.setenv("UPLOAD_BUCKET", "bucket")
    monkeypatch.setattr(hf, "_COLD", True)
    yield
    orch.set_clients(lambda_forensics=None)


def _world(hot=None, fail=None):
    w = World()
    w.upload(_big_png())
    calls = []

    def worker(payload):
        calls.append(payload)
        if fail and fail(payload):
            return RuntimeError("down")
        hf.set_clients(s3=w.s3, session=FakeSession(hot_rows=hot))
        return hf.handler(payload)

    w.forensics_calls = calls
    w.lam_f = FakeLambda({"forensics": worker})
    orch.set_clients(lambda_forensics=w.lam_f)
    return w


def _post(check_id, token=TOKEN):
    return orch.handler(_event("POST /check/{id}/forensics", check_id=check_id, token=token))


def _stored(w, cid):
    return json.loads(w.db.items[cid]["result_json"]["S"])


def test_below_threshold_stores_the_state_and_keeps_the_verdict():
    w = _world(hot=None)
    first = _body(_check(w))
    resp = _post(first["check_id"])
    assert resp["statusCode"] == 200
    out = _body(resp)
    validate_check_result(out)
    assert out["verdict"] == first["verdict"] and out["risk_level"] == first["risk_level"]
    assert out["forensics_state"] == "DONE" and out["forensics"]["image_above_threshold"] is False
    assert out["forensics"]["heatmap_key"] is None and out["forensics"]["heatmap_url"] is None
    assert _stored(w, first["check_id"])["forensics_state"] == "DONE"
    # about 10 tiles over 5 invocations, none with more than 2 tiles
    assert len(w.forensics_calls) == 5
    assert sorted(i for c in w.forensics_calls for i in c["tile_indexes"]) == list(range(10))


def test_above_threshold_draws_a_heatmap_and_gets_it_back_on_get():
    w = _world(hot=(100, 160))
    cid = _body(_check(w))["check_id"]
    out = _body(_post(cid))
    assert out["forensics"]["image_above_threshold"] is True
    key = out["forensics"]["heatmap_key"]
    assert key == f"heatmaps/{cid}.png" and w.s3.objects[key][:8] == b"\x89PNG\r\n\x1a\n"
    assert out["forensics"]["heatmap_url"] == "https://get.example/" + key
    got = _body(orch.handler(_event("GET /check/{id}", check_id=cid)))
    assert got["forensics"]["heatmap_url"] == "https://get.example/" + key
    assert orch.handler(_event("DELETE /check/{id}", check_id=cid))["statusCode"] == 204
    assert key not in w.s3.objects


def test_second_call_returns_the_stored_result_without_running_again():
    w = _world(hot=None)
    cid = _body(_check(w))["check_id"]
    _post(cid)
    n = len(w.forensics_calls)
    again = _post(cid)
    assert _body(again)["forensics_state"] == "DONE" and len(w.forensics_calls) == n


def test_other_browser_cannot_run_it():
    w = _world()
    cid = _body(_check(w))["check_id"]
    assert _post(cid, token=OTHER)["statusCode"] == 404
    assert w.forensics_calls == []


def test_a_failed_part_stores_failed_and_keeps_the_verdict():
    w = _world(fail=lambda p: 0 in p["tile_indexes"])
    first = _body(_check(w))
    out = _body(_post(first["check_id"]))
    assert out["forensics_state"] == "FAILED" and out["verdict"] == first["verdict"]
    assert out["forensics"]["image_score"] is None and out["forensics"]["status"] == "MODEL_UNAVAILABLE"
    validate_check_result(out)


def test_one_retry_rescues_a_part():
    state = {"n": 0}

    def flaky(p):
        if 0 in p["tile_indexes"]:
            state["n"] += 1
            return state["n"] == 1
        return False

    w = _world(fail=flaky)
    out = _body(_post(_body(_check(w))["check_id"]))
    assert out["forensics_state"] == "DONE"


def test_missing_function_env_is_service_unavailable(monkeypatch):
    w = _world()
    monkeypatch.delenv("FORENSICS_FUNCTION")
    cid = _body(_check(w))["check_id"]
    assert _post(cid)["statusCode"] == 503


def test_demo_cached_result_is_not_reachable_by_another_viewer():
    """The id of a cached demo answer belongs to the first runner; forensics for demo bills is precomputed."""
    w = _world()
    cid = _body(_check(w))["check_id"]
    assert _post(cid, token="tok_" + "C" * 30)["statusCode"] == 404
