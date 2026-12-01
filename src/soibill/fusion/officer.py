"""Officer console back end: accounts, sign-in token and the queue summary of a stored check.

Accounts are named users with a password. The server stores only a salted PBKDF2-HMAC-SHA256 hash of each password
(`OFFICER_ACCOUNTS`, entries `username:salt:hash`, comma separated); a valid sign-in is exchanged for a signed token
that carries the username and an expiry (HMAC-SHA256). The token key is derived from the account list, so changing
or removing an account invalidates every token. Each decision is stored with the username and the time, so the queue
shows who decided what.

Limits, stated plainly (docs/DECISIONS.md, 01/12): no password reset, no per-account lock-out (a wrong password costs
the caller a fixed delay and the route is throttled), accounts are added by deploying a new list. It is demo-grade
access control, not a substitute for a real identity service.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any

TOKEN_TTL_S = 8 * 3600
PBKDF2_ITERATIONS = 120_000
DECISIONS = ("confirmed", "rejected")
USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
_ENTRY = re.compile(r"^([a-z0-9][a-z0-9_.-]{2,31}):([0-9a-f]{32}):([0-9a-f]{64})$")
_DIGITS = re.compile(r"\D")
_TOKEN = re.compile(r"^(\d{9,12})\.([a-z0-9][a-z0-9_.-]{2,31})\.([0-9a-f]{64})$")
_DUMMY_SALT = "0" * 32


def hash_password(password: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), PBKDF2_ITERATIONS, dklen=32).hex()


def make_entry(username: str, password: str, salt_hex: str) -> str:
    """The `username:salt:hash` text that goes into OFFICER_ACCOUNTS."""
    if not USERNAME.match(username):
        raise ValueError("username: 3 to 32 characters of a-z, 0-9, dot, dash or underscore, starting with a letter or digit")
    return f"{username}:{salt_hex}:{hash_password(password, salt_hex)}"


def parse_accounts(raw: str) -> dict[str, tuple[str, str]]:
    """username -> (salt, hash). Entries that do not match the format are ignored."""
    out: dict[str, tuple[str, str]] = {}
    for part in (raw or "").split(","):
        m = _ENTRY.match(part.strip().lower())
        if m:
            out[m.group(1)] = (m.group(2), m.group(3))
    return out


def check_login(username: Any, password: Any, accounts: dict[str, tuple[str, str]]) -> str | None:
    """The username when the password is right, otherwise None. One hash is computed whether or not the user
    exists, so the time taken does not tell which usernames exist."""
    if not isinstance(username, str) or not isinstance(password, str) or not accounts:
        return None
    name = username.strip().lower()
    if not 1 <= len(password) <= 128 or not USERNAME.match(name):
        return None
    salt, expected = accounts.get(name, (_DUMMY_SALT, "0" * 64))
    ok = hmac.compare_digest(hash_password(password, salt), expected)
    return name if ok and name in accounts else None


def signing_key(raw_accounts: str) -> bytes:
    return hashlib.sha256(b"soibill-officer-token:" + (raw_accounts or "").encode("utf-8")).digest()


def _sign(key: bytes, exp: int, username: str) -> str:
    return hmac.new(key, f"officer.{exp}.{username}".encode("utf-8"), hashlib.sha256).hexdigest()


def make_token(key: bytes, username: str, now_s: int, ttl_s: int = TOKEN_TTL_S) -> str:
    exp = now_s + ttl_s
    return f"{exp}.{username}.{_sign(key, exp, username)}"


def verify_token(key: bytes, token: Any, now_s: int) -> str | None:
    """The username of a valid, unexpired token, otherwise None."""
    if not isinstance(token, str):
        return None
    m = _TOKEN.match(token)
    if not m:
        return None
    exp, username, sig = int(m.group(1)), m.group(2), m.group(3)
    return username if exp > now_s and hmac.compare_digest(sig, _sign(key, exp, username)) else None


def bearer(headers: dict) -> str | None:
    """The token of an `Authorization: Bearer <token>` header (header names already lower-cased)."""
    value = headers.get("authorization")
    if not isinstance(value, str) or not value.lower().startswith("bearer "):
        return None
    return value[7:].strip() or None


def _amount(result: dict) -> int | None:
    for f in result.get("fields") or []:
        if f.get("name") == "amount_vnd" and isinstance(f.get("value"), str):
            digits = _DIGITS.sub("", f["value"])
            if digits and len(digits) <= 15:
                return int(digits)
    return None


def _attr(item: dict, name: str, kind: str) -> Any:
    cell = item.get(name)
    return cell.get(kind) if isinstance(cell, dict) else None


def summary(result: dict, item: dict) -> dict:
    """One queue row. No name, no account number and no image; the seller is a short reference of its hash."""
    cons = (result.get("pipeline") or {}).get("consistency") or {}
    ledger = result.get("ledger") or {}
    forensics = result.get("forensics") or {}
    seller = _attr(item, "seller_hash", "S")
    done = result.get("forensics_state") == "DONE"
    return {
        "check_id": result["check_id"],
        "created_at": result["created_at"],
        "amount_vnd": _amount(result),
        "verdict": result["verdict"],
        "verdict_vi": result.get("verdict_vi", ""),
        "ledger_status": ledger.get("status"),
        "ledger_mismatched": list(ledger.get("mismatched_fields") or []),
        "consistency_passed": cons.get("passed_count"),
        "consistency_applicable": cons.get("applicable_count"),
        "forensics_state": result.get("forensics_state"),
        "forensics_above": forensics.get("image_above_threshold") if done else None,
        "seller_ref": seller[:6] if isinstance(seller, str) else None,
        "decision": _attr(item, "officer_decision", "S"),
        "decided_by": _attr(item, "officer_by", "S"),
    }


def valid_decision(body: Any) -> str | None:
    if isinstance(body, dict) and body.get("decision") in DECISIONS:
        return body["decision"]
    return None


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)

