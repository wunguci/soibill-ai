"""Bedrock timeout is configurable (bill-reader 11.2, requirements 4.9, 5.5)."""

from __future__ import annotations

import sys
import types

import pytest

from soibill import config
from soibill.bill_reader import extractor


def test_default_is_3(monkeypatch):
    monkeypatch.delenv("BEDROCK_TIMEOUT_S", raising=False)
    assert config.bedrock_timeout_s() == 3


@pytest.mark.parametrize("raw,expected", [("1", 1), ("6", 6), ("12", 12), (" 8 ", 8)])
def test_valid_value(monkeypatch, raw, expected):
    monkeypatch.setenv("BEDROCK_TIMEOUT_S", raw)
    assert config.bedrock_timeout_s() == expected


@pytest.mark.parametrize("raw", ["0", "13", "-2", "abc", "", "2.5", "1e1"])
def test_out_of_range_or_garbage_falls_back(monkeypatch, raw):
    monkeypatch.setenv("BEDROCK_TIMEOUT_S", raw)
    assert config.bedrock_timeout_s() == 3


def test_extractor_client_uses_configured_timeout(monkeypatch):
    captured: dict = {}
    fake_boto3 = types.ModuleType("boto3")

    def fake_client(service, **kwargs):
        captured["service"] = service
        captured["config"] = kwargs["config"]
        return object()

    fake_boto3.client = fake_client
    # botocore is not installed in the dev venv; stand in a Config that keeps its kwargs.
    fake_botocore = types.ModuleType("botocore")
    fake_botocore_config = types.ModuleType("botocore.config")

    class Config:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    fake_botocore_config.Config = Config
    fake_botocore.config = fake_botocore_config
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setitem(sys.modules, "botocore", fake_botocore)
    monkeypatch.setitem(sys.modules, "botocore.config", fake_botocore_config)
    monkeypatch.setattr(extractor, "_CLIENT", None)
    monkeypatch.setenv("BEDROCK_TIMEOUT_S", "7")

    extractor._get_client()

    assert captured["service"] == "bedrock-runtime"
    assert captured["config"].connect_timeout == 7
    assert captured["config"].read_timeout == 7
