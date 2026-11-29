"""Unit tests: aws/lambda/handler_fusion.py (task 10.1)."""
from __future__ import annotations

import copy
import dataclasses

from soibill.forensics import result as fr
from soibill.fusion.result import build_timings, validate_check_result
from soibill.fusion.types import LayerStatus

from . import helpers as h
from .lambda_modules import load

handler_fusion = load("handler_fusion")


def _event(evidence=None, **over):
    ev = evidence or h.evidence(forensics=fr.build_skipped_result(),
                                layer_status=LayerStatus(forensics="SKIPPED_CONFIRMED_MATCH"))
    data = dataclasses.asdict(ev)
    data["layer_status"] = ev.layer_status.to_dict()
    event = {
        "evidence_set": data,
        "check_id": "chk_20261128_0001",
        "created_at": "2026-11-28T10:00:00+07:00",
        "expires_at": "2026-12-05T10:00:00+07:00",
        "forensics_state": "SKIPPED",
        "demo": True,
        "timings_ms": build_timings(reader=5, total=10),
    }
    event.update(over)
    return event


def test_valid_event_returns_a_check_result():
    result, ms = handler_fusion.run(_event())
    validate_check_result(result)
    assert result["verdict"] == "RECEIVED" and result["demo"] is True and ms >= 0


def test_lambda_entry_point():
    assert handler_fusion.handler(_event())["verdict"] == "RECEIVED"


def test_txn_already_checked_passes_through():
    result, _ = handler_fusion.run(_event(txn_already_checked=True))
    assert "TXN_ALREADY_CHECKED" in result["flags"]


def test_malformed_events_return_fusion_error_without_raising():
    good = _event()
    bad_events = [None, [], {}, {**good, "forensics_state": "WAITING"}, {**good, "check_id": 5}]
    missing = copy.deepcopy(good)
    del missing["evidence_set"]["ledger"]
    bad_events.append(missing)
    bad_layer = copy.deepcopy(good)
    bad_layer["evidence_set"]["layer_status"]["forensics"] = "SOMETHING"
    bad_events.append(bad_layer)
    broken = copy.deepcopy(good)
    broken["evidence_set"]["ledger"] = {"ledger": "not an object"}
    bad_events.append(broken)
    for event in bad_events:
        result, _ = handler_fusion.run(event)
        assert result["error_code"] == "FUSION_ERROR"
