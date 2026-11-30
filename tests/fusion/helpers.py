"""Hand-built Evidence_Set fixtures for example-based fusion tests."""
from __future__ import annotations

from soibill.bill_reader.models import FIELD_KEYS
from soibill.consistency.rules import RULE_IDS
from soibill.forensics import result as fr
from soibill.forensics.types import SCORED_FIELDS
from soibill.fusion.types import EvidenceSet, LayerStatus
from soibill.ledger.matcher import COMPARED_FIELDS

META = {
    "width": 1080, "height": 2340, "format": "PNG", "matches_phone_screen": True,
    "jpeg_recompression_count": None, "exif_present": False, "exif_software": None,
}


def reading(*, reader_status: str = "OK", unreadable: tuple[str, ...] = ()) -> dict:
    fields = {}
    for key in FIELD_KEYS:
        read = key not in unreadable
        fields[key] = {
            "value": "x" if read else None,
            "line_id": 1 if read else None,
            "bbox": [0.0, 0.0, 10.0, 10.0] if read else None,
            "status": "READ" if read else "UNREADABLE",
        }
    return {
        "fields": fields, "ocr_lines": [], "image_size": {"width": 1080, "height": 2340},
        "reader_status": reader_status, "timings_ms": {"total": 1},
    }


def ledger(
    status: str = "match",
    *,
    matched_on: tuple[str, ...] = ("amount_vnd", "txn_id", "datetime"),
    mismatched: tuple[str, ...] = (),
    reason: str = "NONE",
    candidates: int = 0,
) -> dict:
    return {
        "ledger": {
            "status": status, "reason": reason, "txn_id": "FT1",
            "matched_on": list(matched_on), "mismatched_fields": list(mismatched),
            "candidates_count": candidates, "detail": "fixture",
        },
        "fields": [
            {
                "name": n, "value": None, "line_id": None, "bbox": None, "ledger_value": None,
                "ledger_check": "match" if n in matched_on else (
                    "mismatch" if n in mismatched else "not_compared"),
            }
            for n in COMPARED_FIELDS
        ],
        "timings_ms": {"lookup": 0, "match": 0, "total": 0},
    }


def consistency(*, violations: int = 0, layout_distance: float | None = 0.0) -> dict:
    rules = [
        {"rule": r, "passed": i >= violations, "applicable": True, "detail": "fixture"}
        for i, r in enumerate(RULE_IDS)
    ]
    return {
        "brand": "vi_mau", "rules": rules,
        "violations": [r["rule"] for r in rules if not r["passed"]],
        "violation_count": violations, "layout_distance": layout_distance,
        "timings_ms": {"rules": 0, "total": 0},
    }


def forensics_ok(image_score: float = 0.1, field_score: float = 0.1) -> dict:
    fields = [
        {"name": n, "bbox": [0, 0, 5, 5], "forensic_score": field_score, "above_threshold": False}
        for n in SCORED_FIELDS
    ]
    return fr.build_result(
        status="OK", fields=fields,
        forensics={
            "image_score": image_score, "heatmap_key": "heatmaps/chk_x.png",
            "image_key_field": "txn_id", "image_threshold": 0.9873,
            "image_above_threshold": False,
        },
        missing_key_fields=[], flags=[], image_meta=META, model_version="soibill-forensics-v2",
        domain="soibill_vn_synthetic", timings_ms=fr.build_timings(total=1),
    )


def evidence(
    *,
    reading_: dict | None = None,
    ledger_: dict | None = None,
    consistency_: dict | None = None,
    forensics: dict | None = None,
    layer_status: LayerStatus | None = None,
) -> EvidenceSet:
    """Default: a Confirmed_Match with forensics skipped because of the match."""
    return EvidenceSet(
        bill_reading=reading_ or reading(),
        ledger=ledger_ or ledger(),
        consistency=consistency_ or consistency(),
        forensics=forensics or fr.build_skipped_result(),
        request_time="2026-11-28T10:00:00+07:00",
        layer_status=layer_status or LayerStatus(forensics="SKIPPED_CONFIRMED_MATCH"),
    )
