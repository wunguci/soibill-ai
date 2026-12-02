"""Unit tests: fusion types and configuration (task 1.1)."""
from __future__ import annotations

import pytest
from hypothesis import given

from soibill import config
from soibill.forensics.types import FORENSICS_STATUSES
from soibill.fusion.result import contains_forbidden_term
from soibill.fusion.types import (
    ALLOWED_LAYER_STATUS,
    FORENSICS_NOT_CHECKED_VI,
    FORENSICS_STATES,
    FORENSICS_STATUS_LABEL_VI,
    VERDICT_VI,
    ForensicsState,
    LayerStatus,
    ThresholdEntry,
    Verdict,
)

from .strategies import evidence_sets


def test_verdict_labels_and_severity_order():
    assert Verdict.RECEIVED.severity < Verdict.NOT_FOUND.severity < Verdict.TAMPERED_SUSPECTED.severity
    assert Verdict.RECEIVED.verdict_vi == "Đã nhận tiền"
    assert Verdict.NOT_FOUND.verdict_vi == "Chưa thấy tiền, đừng giao hàng"
    assert Verdict.TAMPERED_SUSPECTED.verdict_vi == "Ảnh có dấu hiệu chỉnh sửa"
    assert set(VERDICT_VI) == {v.value for v in Verdict}


def test_forensics_state_values():
    assert FORENSICS_STATES == ("PENDING", "DONE", "FAILED", "SKIPPED")
    assert ForensicsState.PENDING.value == "PENDING"


def test_layer_status_accepts_skipped_not_deployed():
    status = LayerStatus(forensics="SKIPPED_NOT_DEPLOYED")
    assert status.to_dict()["forensics"] == "SKIPPED_NOT_DEPLOYED"
    assert list(status.to_dict()) == ["reader", "ledger", "consistency", "forensics"]


def test_layer_status_matches_forensics_statuses():
    """Every SKIPPED_* status of the forensics layer is an allowed forensics layer_status."""
    skipped = [s for s in FORENSICS_STATUSES if s.startswith("SKIPPED_")]
    assert "SKIPPED_NOT_DEPLOYED" in skipped
    for status in skipped:
        assert status in ALLOWED_LAYER_STATUS["forensics"]
    for status in ("PENDING", "SKIPPED_CONFIRMED_MATCH", "OK", "TIMEOUT", "ERROR"):
        assert status in ALLOWED_LAYER_STATUS["forensics"]


@pytest.mark.parametrize(
    "layer, value",
    [
        ("reader", "PENDING"),
        ("reader", "SKIPPED_NOT_DEPLOYED"),
        ("ledger", "SKIPPED_NOT_DEPLOYED"),
        ("consistency", "SKIPPED_NO_SELLER"),
        ("forensics", "SKIPPED_NO_SELLER"),
        ("forensics", "UNKNOWN"),
    ],
)
def test_layer_status_rejects_values_outside_the_set(layer, value):
    with pytest.raises(ValueError):
        LayerStatus(**{layer: value})


def test_not_checked_text_is_neutral():
    assert FORENSICS_STATUS_LABEL_VI["SKIPPED_NOT_DEPLOYED"] == FORENSICS_NOT_CHECKED_VI == "Chưa kiểm tra ảnh"
    assert not contains_forbidden_term(FORENSICS_NOT_CHECKED_VI)
    for text in VERDICT_VI.values():
        assert not contains_forbidden_term(text)


def test_forbidden_terms_are_detected():
    for text in ("bill giả", "Hóa đơn giả", "lừa đảo", "This is a Scam", "FRAUD"):
        assert contains_forbidden_term(text)


def test_threshold_entry_validation():
    ThresholdEntry(0.5, 0.3)
    for args in ((1.5, 0.3), (0.5, 0.6), (float("nan"), 0.1), (0.5, -0.1)):
        with pytest.raises(ValueError):
            ThresholdEntry(*args)


def test_rules_only_config_shape():
    table = config.RULES_ONLY_THRESHOLDS
    assert set(table) == {
        ("linked", True), ("linked", False), ("no_ledger", True), ("no_ledger", False),
    }
    for risk, medium in table.values():
        ThresholdEntry(risk, medium)
    assert config.RULES_VIOLATION_WEIGHT > 0 and config.RULES_LAYOUT_WEIGHT > 0
    # Locked on the validation split (scripts/lock-rules-only.py); see test_rules for the record check.
    assert config.RULES_ONLY_LOCK_DATE == "2026-11-30"


def test_env_helpers(monkeypatch):
    for name in ("DEMO_MODE", "FUSION_MODEL_PATH", "CHECKS_TABLE"):
        monkeypatch.delenv(name, raising=False)
    assert config.demo_mode() is False
    assert config.fusion_model_path() == ""
    for raw, expected in (("true", True), ("TRUE", True), ("false", False), ("yes", False), ("", False)):
        monkeypatch.setenv("DEMO_MODE", raw)
        assert config.demo_mode() is expected
    monkeypatch.setenv("CHECKS_TABLE", "soibill-checks")
    assert config.checks_table() == "soibill-checks"
    assert "CHECKS_TABLE" in config.REQUIRED_ORCHESTRATOR_ENV


@given(evidence_sets())
def test_evidence_set_strategy_builds_valid_shapes(evidence):
    assert len(evidence.bill_reading["fields"]) == 9
    assert len(evidence.consistency["rules"]) == 11
    assert len(evidence.forensics["fields"]) == 5
    assert evidence.layer_status.forensics in ALLOWED_LAYER_STATUS["forensics"]


def test_allowed_origins_is_a_list_without_wildcards(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGIN", "http://localhost:5173, https://app.example.org/ ,*,http://evil.example,https://app.example.org")
    assert config.allowed_origins() == ("http://localhost:5173", "https://app.example.org")
    monkeypatch.setenv("ALLOWED_ORIGIN", "")
    assert config.allowed_origins() == ()
