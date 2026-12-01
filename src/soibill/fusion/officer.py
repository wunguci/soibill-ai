"""Officer console back end: sign-in token and the queue summary of a stored check.

Sign-in is a shared officer code. Only its SHA-256 digest is configured (`OFFICER_CODE_SHA256`); a valid code
is exchanged for a signed token with an expiry (HMAC-SHA256, key = the digest). This is demo-grade access
control: one shared code, no accounts, no audit of who decided. It keeps the queue (other people's checks)
away from the public pages; it is not a substitute for real accounts (docs/DECISIONS.md, 01/12).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any

TOKEN_TTL_S = 8 * 3600
DECISIONS = ("confirmed", "rejected")
_DIGITS = re.compile(r"\D")
_TOKEN = re.compile(r"^(\d{9,12})\.([0-9a-f]{64})$")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def code_ok(code: Any, digests: tuple[str, ...]) -> bool:
    """True when the digest of `code` equals a configured digest. Compares every digest in constant time."""
    if not isinstance(code, str) or not 1 <= len(code) <= 128 or not digests:
        return False
    given = sha256_hex(code)
    ok = False
    for digest in digests:
        ok |= hmac.compare_digest(given, digest)
    return ok


def _sign(secret: str, exp: int) -> str:
    return hmac.new(secret.encode("utf-8"), f"officer.{exp}".encode("ascii"), hashlib.sha256).hexdigest()


def make_token(secret: str, now_s: int, ttl_s: int = TOKEN_TTL_S) -> str:
    exp = now_s + ttl_s
    return f"{exp}.{_sign(secret, exp)}"


def verify_token(secret: str, token: Any, now_s: int) -> bool:
    if not secret or not isinstance(token, str):
        return False
    m = _TOKEN.match(token)
    if not m:
        return False
    exp = int(m.group(1))
    return exp > now_s and hmac.compare_digest(m.group(2), _sign(secret, exp))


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
    }


def valid_decision(body: Any) -> str | None:
    if isinstance(body, dict) and body.get("decision") in DECISIONS:
        return body["decision"]
    return None


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)
