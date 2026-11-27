"""Regression_Set_20 check (bill-reader 12.4, 12.5)."""

import json

import pytest

from soibill.bill_reader.evaluation import regression as rg
from soibill.bill_reader.models import (
    FIELD_KEYS,
    BillReading,
    VerifiedField,
    all_unreadable_fields,
)


def _labels():
    return {k: None for k in FIELD_KEYS} | {"amount_vnd": "100"}


def _reading(amount_ok: bool) -> BillReading:
    f = all_unreadable_fields()
    f["amount_vnd"] = VerifiedField("100" if amount_ok else "999", 1, None, "READ")
    return BillReading(f)


@pytest.fixture
def env(tmp_path):
    bills = []
    for i in range(20):
        (tmp_path / f"b{i}.png").write_bytes(b"x")
        bills.append({"id": f"b{i}", "image": f"b{i}.png", "labels": _labels()})
    (tmp_path / "set.json").write_text(json.dumps({"bills": bills}), encoding="utf-8")
    (tmp_path / "prompts.yaml").write_text("v1", encoding="utf-8")
    return tmp_path


def _args(env):
    return ["--set", str(env / "set.json"), "--reference", str(env / "ref.json"),
            "--prompts", str(env / "prompts.yaml"), "--root", str(env)]


def _reader(bad=()):
    def read(path):
        return _reading(path.stem not in bad)
    return read


def _record(env, monkeypatch=None):
    return rg.main(_args(env) + ["--record"], reader=_reader())


def test_record_then_pass(env, monkeypatch):
    assert _record(env, monkeypatch) == 0
    assert rg.main(_args(env), reader=_reader()) == 0


def test_one_bill_lost_fails_and_names_key(env, monkeypatch, capsys):
    _record(env, monkeypatch)
    code = rg.main(_args(env), reader=_reader(bad={"b3"}))
    out = capsys.readouterr().out
    assert code == 1
    assert "amount_vnd: previous 100.0% (20/20), current 95.0% (19/20)" in out
    assert "b3" in out


def test_missing_set_or_reference_exits_nonzero(env, monkeypatch, capsys):
    assert rg.main(_args(env), reader=_reader()) == 2  # reference absent
    (env / "set.json").unlink()
    assert rg.main(_args(env) + ["--record"], reader=_reader()) == 2
    assert "LỖI ĐẦU VÀO" in capsys.readouterr().err


def test_compare_improvement_elsewhere_does_not_mask_loss():
    ref = {"a": {k: k != "app_name" for k in FIELD_KEYS}, "b": {k: k == "app_name" for k in FIELD_KEYS}}
    cur = {"a": {k: True for k in FIELD_KEYS}, "b": {k: False for k in FIELD_KEYS}}
    rep = rg.compare(ref, cur)
    assert [r.key for r in rep.regressions] == ["app_name"]
    assert rep.regressions[0].previous == rep.regressions[0].current == 50.0

