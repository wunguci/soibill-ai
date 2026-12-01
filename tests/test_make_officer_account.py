"""scripts/make-officer-account.py must produce entries the server accepts."""
import importlib.util
import secrets
from pathlib import Path

from soibill.fusion import officer as of

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "make-officer-account.py"
spec = importlib.util.spec_from_file_location("make_officer_account", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def test_same_algorithm_as_the_server():
    assert script.ITERATIONS == of.PBKDF2_ITERATIONS
    assert script.USERNAME.pattern == of.USERNAME.pattern
    salt = "ef" * 16
    pw = secrets.token_urlsafe(12)  # made at run time, no password-like text in the file
    assert script.make_entry("lethu", pw, salt) == of.make_entry("lethu", pw, salt)


def test_generated_entry_logs_in(capsys):
    assert script.main(["lethu", "--generate"]) == 0
    out = capsys.readouterr().out
    password = next(l for l in out.splitlines() if l.startswith("MAT KHAU")).split(":", 1)[1].split()[0]
    entry = next(l for l in out.splitlines() if l.startswith("MUC TAI KHOAN")).split(": ", 1)[1].strip()
    accounts = of.parse_accounts(entry)
    assert of.check_login("lethu", password, accounts) == "lethu"
    assert password not in entry


def test_bad_username_is_refused(capsys):
    assert script.main(["Ab", "--generate"]) == 2
