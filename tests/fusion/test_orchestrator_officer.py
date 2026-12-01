"""Officer console: accounts, sign-in, queue, one check, decision with who decided. Fake S3 and DynamoDB."""
from __future__ import annotations

import json
import secrets

import pytest

from soibill.fusion import officer as of

from .test_orchestrator import KEY, TOKEN, World, _body, _check, _event, orch  # noqa: F401
from .test_orchestrator import env  # noqa: F401  (autouse fixture)

SALT = "ab" * 16
# Passwords are made at run time: the test file holds no password-like text for a secret scanner to find.
PASSWORD = secrets.token_urlsafe(12)
OTHER_PASSWORD = secrets.token_urlsafe(12)
WRONG = secrets.token_urlsafe(12)


def _accounts() -> str:
    return ",".join([of.make_entry("lethu", PASSWORD, SALT), of.make_entry("chuyenvien2", OTHER_PASSWORD, "cd" * 16)])


@pytest.fixture(autouse=True)
def officer_env(monkeypatch):
    monkeypatch.setattr(of, "PBKDF2_ITERATIONS", 1000)  # fast; the format is what is tested
    monkeypatch.setattr(orch, "OFFICER_FAIL_DELAY_S", 0.0)
    monkeypatch.setenv("OFFICER_ACCOUNTS", _accounts())


def _login(username="lethu", pw=PASSWORD):
    return orch.handler({"routeKey": "POST /officer/login", "headers": {},
                         "body": json.dumps({"username": username, "password": pw})})


def _auth(route, token, check_id=None, body=None):
    ev = {"routeKey": route, "headers": {"Authorization": f"Bearer {token}"} if token else {},
          "body": json.dumps(body) if body is not None else None}
    if check_id is not None:
        ev["pathParameters"] = {"id": check_id}
    return ev


def _token(username="lethu", pw=PASSWORD):
    return _body(_login(username, pw))["token"]


# --- pure helpers ---------------------------------------------------------------------------
def test_entry_format_and_parsing():
    entry = of.make_entry("lethu", "x", SALT)
    assert entry.startswith("lethu:" + SALT + ":") and len(entry.split(":")[2]) == 64
    assert of.parse_accounts(entry + ", junk ,bad:entry") == {"lethu": (SALT, entry.split(":")[2])}
    for bad in ("Ab", "ab", "has space", "-start", "x" * 40):
        with pytest.raises(ValueError):
            of.make_entry(bad, "x", SALT)


def test_check_login():
    accounts = of.parse_accounts(of.make_entry("lethu", PASSWORD, SALT))
    assert of.check_login("lethu", PASSWORD, accounts) == "lethu"
    assert of.check_login("  LeThu ", PASSWORD, accounts) == "lethu"  # spaces around and letter case are ignored
    assert of.check_login("le thu", PASSWORD, accounts) is None  # a space inside is not
    assert of.check_login("lethu", WRONG, accounts) is None
    assert of.check_login("khong-co", PASSWORD, accounts) is None
    assert of.check_login("lethu", "", accounts) is None and of.check_login(None, PASSWORD, accounts) is None
    assert of.check_login("lethu", PASSWORD, {}) is None


def test_token_carries_the_user_and_expires():
    key = of.signing_key(_accounts())
    t = of.make_token(key, "lethu", 1_000_000_000)
    assert of.verify_token(key, t, 1_000_000_100) == "lethu"
    assert of.verify_token(key, t, 1_000_000_000 + of.TOKEN_TTL_S + 1) is None
    assert of.verify_token(of.signing_key(_accounts() + ",x"), t, 1_000_000_100) is None  # accounts changed
    exp, user, sig = t.split(".")
    assert of.verify_token(key, f"{exp}.chuyenvien2.{sig}", 1_000_000_100) is None  # another user's name, same signature
    assert of.verify_token(key, t[:-1] + ("0" if t[-1] != "0" else "1"), 1_000_000_100) is None
    assert of.verify_token(key, "garbage", 1) is None


def test_bearer_header():
    assert of.bearer({"authorization": "Bearer abc"}) == "abc"
    assert of.bearer({"authorization": "Basic abc"}) is None and of.bearer({}) is None


# --- routes ---------------------------------------------------------------------------------
def test_login_returns_a_token_and_the_username():
    ok = _login()
    assert ok["statusCode"] == 200
    body = _body(ok)
    assert body["username"] == "lethu" and body["expires_in"] == of.TOKEN_TTL_S and body["token"].count(".") >= 2
    assert _login("chuyenvien2", OTHER_PASSWORD)["statusCode"] == 200


@pytest.mark.parametrize("name,pw", [("lethu", WRONG), ("khong-co", PASSWORD), ("lethu", ""), ("", ""), ("lethu", "x" * 500)])
def test_wrong_credentials_are_refused_the_same_way(name, pw):
    r = _login(name, pw)
    assert r["statusCode"] == 401 and _body(r)["error_code"] == "OFFICER_UNAUTHORIZED"
    assert orch.handler({"routeKey": "POST /officer/login", "headers": {}, "body": "not json"})["statusCode"] == 401


def test_console_is_off_without_accounts(monkeypatch):
    monkeypatch.delenv("OFFICER_ACCOUNTS")
    assert _login()["statusCode"] == 503
    assert orch.handler(_auth("GET /officer/queue", "x"))["statusCode"] == 503


def test_every_officer_route_needs_a_valid_token():
    w = World()
    w.upload()
    cid = _body(_check(w))["check_id"]
    forged = "9999999999.lethu." + "0" * 64
    for ev in (_auth("GET /officer/queue", None), _auth("GET /officer/queue", forged),
               _auth("GET /officer/checks/{id}", None, cid),
               _auth("POST /officer/checks/{id}/decision", None, cid, {"decision": "confirmed"})):
        r = orch.handler(ev)
        assert r["statusCode"] == 401 and _body(r)["error_code"] == "OFFICER_UNAUTHORIZED"
    assert orch.handler({"routeKey": "GET /officer/queue", "headers": {"X-Client-Token": TOKEN}})["statusCode"] == 401


def test_removing_an_account_ends_its_sessions(monkeypatch):
    World()
    tok = _token()
    assert orch.handler(_auth("GET /officer/queue", tok))["statusCode"] in (200,)
    monkeypatch.setenv("OFFICER_ACCOUNTS", of.make_entry("chuyenvien2", OTHER_PASSWORD, "cd" * 16))
    assert orch.handler(_auth("GET /officer/queue", tok))["statusCode"] == 401


def test_queue_lists_flagged_checks_with_no_personal_data():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    first = _body(_check(w))
    r = orch.handler(_auth("GET /officer/queue", _token()))
    assert r["statusCode"] == 200
    items = _body(r)["items"]
    assert [i["check_id"] for i in items] == [first["check_id"]]
    row = items[0]
    assert row["decision"] is None and row["decided_by"] is None
    assert row["seller_ref"] and len(row["seller_ref"]) == 6
    text = json.dumps(row)
    assert "shop_secret_seller" not in text and "sender_name" not in text and PASSWORD not in text


def test_a_check_that_is_not_flagged_is_not_in_the_queue():
    w = World()
    w.upload()
    assert _body(_check(w))["verdict"] == "RECEIVED"
    assert _body(orch.handler(_auth("GET /officer/queue", _token())))["items"] == []


def test_officer_check_returns_the_result_with_urls():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    cid = _body(_check(w))["check_id"]
    r = orch.handler(_auth("GET /officer/checks/{id}", _token(), cid))
    assert r["statusCode"] == 200
    body = _body(r)
    assert body["check_id"] == cid and body["forensics"]["image_url"] == "https://get.example/" + KEY
    assert body["officer_decision"] is None and body["officer_by"] is None and body["officer_at"] is None
    assert orch.handler(_auth("GET /officer/checks/{id}", _token(), "chk_20261201_9999"))["statusCode"] == 404
    assert orch.handler(_auth("GET /officer/checks/{id}", _token(), "../x"))["statusCode"] == 400


def test_decision_is_stored_with_who_decided_and_when():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    cid = _body(_check(w))["check_id"]
    r = orch.handler(_auth("POST /officer/checks/{id}/decision", _token(), cid, {"decision": "confirmed"}))
    assert r["statusCode"] == 200
    out = _body(r)
    assert out["decision"] == "confirmed" and out["officer_by"] == "lethu" and out["officer_at"].startswith("20")
    tok2 = _token("chuyenvien2", OTHER_PASSWORD)
    row = _body(orch.handler(_auth("GET /officer/queue", tok2)))["items"][0]
    assert row["decision"] == "confirmed" and row["decided_by"] == "lethu"
    detail = _body(orch.handler(_auth("GET /officer/checks/{id}", tok2, cid)))
    assert detail["officer_by"] == "lethu" and detail["officer_at"] == out["officer_at"]
    # a later decision by someone else replaces it and says who
    orch.handler(_auth("POST /officer/checks/{id}/decision", tok2, cid, {"decision": "rejected"}))
    detail = _body(orch.handler(_auth("GET /officer/checks/{id}", tok2, cid)))
    assert detail["officer_decision"] == "rejected" and detail["officer_by"] == "chuyenvien2"


@pytest.mark.parametrize("body", [None, {}, {"decision": "x"}, {"decision": 1}, [1]])
def test_bad_decisions_are_rejected(body):
    w = World(ledger_status="not_found", matched=())
    w.upload()
    cid = _body(_check(w))["check_id"]
    assert orch.handler(_auth("POST /officer/checks/{id}/decision", _token(), cid, body))["statusCode"] == 400


def test_decision_for_a_missing_check_is_not_found():
    World()
    r = orch.handler(_auth("POST /officer/checks/{id}/decision", _token(), "chk_20261201_0099", {"decision": "confirmed"}))
    assert r["statusCode"] == 404


def test_login_never_logs_the_password_or_the_username(caplog, capfd):
    _login("lethu", WRONG)
    _login()
    out = capfd.readouterr()
    text = out.out + out.err + caplog.text
    assert WRONG not in text and PASSWORD not in text and "lethu" not in text
