"""LAYOUT_DISTANCE_LIMIT default is the value locked on the val run (0.1039)."""
from __future__ import annotations

from soibill import config


def test_default_when_unset(monkeypatch):
    monkeypatch.delenv("LAYOUT_DISTANCE_LIMIT", raising=False)
    assert config.layout_distance_limit() == 0.1039


def test_empty_disables_the_rule(monkeypatch):
    monkeypatch.setenv("LAYOUT_DISTANCE_LIMIT", "")
    assert config.layout_distance_limit() is None


def test_env_value_and_invalid_values(monkeypatch):
    monkeypatch.setenv("LAYOUT_DISTANCE_LIMIT", "0.2")
    assert config.layout_distance_limit() == 0.2
    monkeypatch.setenv("LAYOUT_DISTANCE_LIMIT", "abc")
    assert config.layout_distance_limit() is None
    monkeypatch.setenv("LAYOUT_DISTANCE_LIMIT", "1.5")
    assert config.layout_distance_limit() is None
