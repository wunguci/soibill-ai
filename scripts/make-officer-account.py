"""Make one officer account entry for the OfficerAccounts parameter (username:salt:hash).

    python3 scripts/make-officer-account.py lethu                 # asks for the password twice, hidden
    python3 scripts/make-officer-account.py lethu --generate      # makes a random password and prints it once

The entry holds a salted PBKDF2-SHA256 hash, never the password. Join several entries with commas and pass the
result as OfficerAccounts to `sam deploy` (docs/DEPLOY.md, 6g). Needs Python 3.8 or newer; no other package.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import re
import secrets
import sys

# Same algorithm and format as src/soibill/fusion/officer.py (kept in step by tests/test_make_officer_account.py).
ITERATIONS = 120_000
USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")


def make_entry(username: str, password: str, salt_hex: str) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), ITERATIONS, dklen=32)
    return f"{username}:{salt_hex}:{digest.hex()}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("username")
    ap.add_argument("--generate", action="store_true", help="make a random password and print it once")
    args = ap.parse_args(argv)
    name = args.username.strip().lower()
    if not USERNAME.match(name):
        print("Tên đăng nhập: 3 đến 32 ký tự gồm a-z, 0-9, dấu chấm, gạch ngang hoặc gạch dưới, bắt đầu bằng chữ hoặc số.",
              file=sys.stderr)
        return 2
    if args.generate:
        password = secrets.token_urlsafe(12)
    else:
        password = getpass.getpass("Mật khẩu (ít nhất 8 ký tự): ")
        if getpass.getpass("Nhập lại mật khẩu: ") != password:
            print("Hai lần nhập không giống nhau.", file=sys.stderr)
            return 2
    if not 8 <= len(password) <= 128:
        print("Mật khẩu phải dài 8 đến 128 ký tự.", file=sys.stderr)
        return 2
    entry = make_entry(name, password, secrets.token_hex(16))
    print(f"TEN DANG NHAP : {name}")
    if args.generate:
        print(f"MAT KHAU      : {password}   (chỉ hiện một lần, hãy ghi vào nơi riêng của nhóm)")
    print(f"MUC TAI KHOAN : {entry}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
