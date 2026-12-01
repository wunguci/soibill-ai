"""Officer console: sign-in, queue, one check, decision. Fake S3 and DynamoDB, no network."""
from __future__ import annotations

import json

import pytest

from soibill.fusion import officer as of
from soibill.fusion.orchestrator_logic import sha256_hex

from .test_orchestrator import KEY, TOKEN, World, _body, _check, _event, orch  # noqa: F401
from .test_orchestrator import env  # noqa: F401  (autouse fixture)

CODE = "chuyen-vien-2026"
DIGEST = sha256_hex(CODE)


@pytest.fixture(autouse=True)
def officer_env(monkeypatch):
    monkeypatch.setenv("OFFICER_CODE_SHA256", DIGEST)
    monkeypatch.setattr(orch, "OFFICER_FAIL_DELAY_S", 0.0)


def _login(code=CODE):
    return orch.handler({"routeKey": "POST /officer/login", "headers": {}, "body": json.dumps({"code": code})})


def _auth(route, token, check_id=None, body=None):
    ev = {"routeKey": route, "headers": {"Authorization": f"Bearer {token}"} if token else {},
          "body": json.dumps(body) if body is not None else None}
    if check_id is not None:
        ev["pathParameters"] = {"id": check_id}
    return ev


def _token():
    return _body(_login())["token"]


# --- pure helpers ---------------------------------------------------------------------------
def test_code_and_token_checks():
    assert of.code_ok(CODE, (DIGEST,)) and not of.code_ok("sai", (DIGEST,))
    assert not of.code_ok(None, (DIGEST,)) and not of.code_ok(CODE, ())
    t = of.make_token(DIGEST, 1_000_000_000)
    assert of.verify_token(DIGEST, t, 1_000_000_100)
    assert not of.verify_token(DIGEST, t, 1_000_000_000 + of.TOKEN_TTL_S + 1)  # expired
    assert not of.verify_token("other" * 13, t, 1_000_000_100)  # another key
    assert not of.verify_token(DIGEST, t[:-1] + ("0" if t[-1] != "0" else "1"), 1_000_000_100)  # tampered
    assert not of.verify_token(DIGEST, "garbage", 1) and not of.verify_token("", t, 1)


def test_bearer_header():
    assert of.bearer({"authorization": "Bearer abc"}) == "abc"
    assert of.bearer({"authorization": "bearer  abc "}) == "abc"
    assert of.bearer({"authorization": "Basic abc"}) is None and of.bearer({}) is None


# --- routes ---------------------------------------------------------------------------------
def test_login_with_the_right_code_gives_a_token_and_a_wrong_code_does_not():
    ok = _login()
    assert ok["statusCode"] == 200 and _body(ok)["expires_in"] == of.TOKEN_TTL_S
    bad = _login("sai")
    assert bad["statusCode"] == 401 and _body(bad)["error_code"] == "OFFICER_UNAUTHORIZED"
    assert orch.handler({"routeKey": "POST /officer/login", "headers": {}, "body": "not json"})["statusCode"] == 401


def test_console_is_off_without_a_configured_code(monkeypatch):
    monkeypatch.delenv("OFFICER_CODE_SHA256")
    assert _login()["statusCode"] == 503
    assert orch.handler(_auth("GET /officer/queue", "x"))["statusCode"] == 503


def test_every_officer_route_needs_a_valid_token():
    w = World()
    w.upload()
    cid = _body(_check(w))["check_id"]
    for ev in (_auth("GET /officer/queue", None), _auth("GET /officer/queue", "9999999999." + "0" * 64),
               _auth("GET /officer/checks/{id}", None, cid),
               _auth("POST /officer/checks/{id}/decision", None, cid, {"decision": "confirmed"})):
        r = orch.handler(ev)
        assert r["statusCode"] == 401 and _body(r)["error_code"] == "OFFICER_UNAUTHORIZED"
    # the browser token of a seller is not an officer token
    assert orch.handler({"routeKey": "GET /officer/queue", "headers": {"X-Client-Token": TOKEN}})["statusCode"] == 401


def test_queue_lists_flagged_checks_newest_first_with_no_personal_data():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    first = _body(_check(w))
    assert first["verdict"] in ("NOT_FOUND", "TAMPERED_SUSPECTED")
    r = orch.handler(_auth("GET /officer/queue", _token()))
    assert r["statusCode"] == 200
    items = _body(r)["items"]
    assert [i["check_id"] for i in items] == [first["check_id"]]
    row = items[0]
    assert row["verdict"] == first["verdict"] and row["decision"] is None
    assert row["seller_ref"] and len(row["seller_ref"]) == 6
    text = json.dumps(row)
    assert "shop_secret_seller" not in text and "sender_name" not in text


def test_a_check_that_is_not_flagged_is_not_in_the_queue():
    w = World()  # linked ledger, confirmed match: RECEIVED
    w.upload()
    assert _body(_check(w))["verdict"] == "RECEIVED"
    assert _body(orch.handler(_auth("GET /officer/queue", _token())))["items"] == []


def test_officer_check_returns_the_result_with_urls_and_the_decision():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    cid = _body(_check(w))["check_id"]
    r = orch.handler(_auth("GET /officer/checks/{id}", _token(), cid))
    assert r["statusCode"] == 200
    body = _body(r)
    assert body["check_id"] == cid and body["forensics"]["image_url"] == "https://get.example/" + KEY
    assert body["officer_decision"] is None
    assert orch.handler(_auth("GET /officer/checks/{id}", _token(), "chk_20261201_9999"))["statusCode"] == 404
    assert orch.handler(_auth("GET /officer/checks/{id}", _token(), "../x"))["statusCode"] == 400


def test_decision_is_stored_and_shows_in_the_queue_and_the_detail():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    cid = _body(_check(w))["check_id"]
    tok = _token()
    r = orch.handler(_auth("POST /officer/checks/{id}/decision", tok, cid, {"decision": "confirmed"}))
    assert r["statusCode"] == 200 and _body(r) == {"check_id": cid, "decision": "confirmed"}
    assert _body(orch.handler(_auth("GET /officer/queue", tok)))["items"][0]["decision"] == "confirmed"
    assert _body(orch.handler(_auth("GET /officer/checks/{id}", tok, cid)))["officer_decision"] == "confirmed"
    orch.handler(_auth("POST /officer/checks/{id}/decision", tok, cid, {"decision": "rejected"}))
    assert _body(orch.handler(_auth("GET /officer/checks/{id}", tok, cid)))["officer_decision"] == "rejected"


@pytest.mark.parametrize("body", [None, {}, {"decision": "x"}, {"decision": 1}, [1]])
def test_bad_decisions_are_rejected(body):
    w = World(ledger_status="not_found", matched=())
    w.upload()
    cid = _body(_check(w))["check_id"]
    r = orch.handler(_auth("POST /officer/checks/{id}/decision", _token(), cid, body))
    assert r["statusCode"] == 400


def test_decision_for_a_missing_check_is_not_found():
    World()
    r = orch.handler(_auth("POST /officer/checks/{id}/decision", _token(), "chk_20261201_0099", {"decision": "confirmed"}))
    assert r["statusCode"] == 404


def test_login_never_logs_the_code(caplog, capfd):
    _login("mã-bí-mật-xyz")
    _login()
    out = capfd.readouterr()
    assert "mã-bí-mật-xyz" not in out.out + out.err + caplog.text and CODE not in out.out + out.err + caplog.text
