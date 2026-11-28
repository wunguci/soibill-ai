"""Composite Hypothesis strategies that build valid EvidenceSet fixtures directly in the
Evidence_Set shape (every ledger, forensics, reader and layer status; both ledger_linked values).
They do not call the scoring pipeline."""
from __future__ import annotations

from hypothesis import strategies as st

from soibill.bill_reader.models import FIELD_KEYS, READER_STATUSES
from soibill.consistency.rules import RULE_IDS
from soibill.consistency.result import BRANDS
from soibill.forensics import result as fr
from soibill.forensics.types import KEY_FIELD_GROUPS, SCORED_FIELDS, UNAVAILABLE_CAUSES
from soibill.fusion.types import ALLOWED_LAYER_STATUS, EvidenceSet, LayerStatus
from soibill.ledger.matcher import COMPARED_FIELDS, LEDGER_CHECKS, LEDGER_STATUSES, RECONCILE_REASONS

_text = st.text(alphabet="abcdefghij0123456789 ", min_size=1, max_size=12)
_score = st.floats(min_value=0.0, max_value=1.0, allow_nan=False).map(lambda v: round(v, 4))
_coord = st.integers(min_value=0, max_value=2000)
_bbox = st.lists(_coord, min_size=4, max_size=4).map(lambda b: [float(x) for x in b])


@st.composite
def bill_readings(draw) -> dict:
    fields = {}
    for key in FIELD_KEYS:
        read = draw(st.booleans())
        fields[key] = {
            "value": draw(_text) if read else None,
            "line_id": draw(st.integers(0, 40)) if read else None,
            "bbox": draw(_bbox) if read else None,
            "status": "READ" if read else "UNREADABLE",
        }
    return {
        "fields": fields,
        "ocr_lines": [],
        "image_size": {"width": 1080, "height": 2340},
        "reader_status": draw(st.sampled_from(sorted(READER_STATUSES))),
        "timings_ms": {"total": 1},
    }


@st.composite
def ledger_results(draw) -> dict:
    matched = draw(st.lists(st.sampled_from(COMPARED_FIELDS), unique=True, max_size=5))
    mismatched = draw(st.lists(st.sampled_from(COMPARED_FIELDS), unique=True, max_size=5))
    fields = [
        {
            "name": name,
            "value": None,
            "line_id": None,
            "bbox": None,
            "ledger_value": draw(st.none() | _text),
            "ledger_check": draw(st.sampled_from(LEDGER_CHECKS)),
        }
        for name in COMPARED_FIELDS
    ]
    return {
        "ledger": {
            "status": draw(st.sampled_from(LEDGER_STATUSES)),
            "reason": draw(st.sampled_from(RECONCILE_REASONS)),
            "txn_id": draw(st.none() | _text),
            "matched_on": [n for n in COMPARED_FIELDS if n in matched],
            "mismatched_fields": [n for n in COMPARED_FIELDS if n in mismatched],
            "candidates_count": draw(st.integers(0, 3)),
            "detail": "fixture",
        },
        "fields": fields,
        "timings_ms": {"lookup": 0, "match": 0, "total": 0},
    }


@st.composite
def consistency_results(draw) -> dict:
    rules = [
        {
            "rule": rule_id,
            "passed": draw(st.booleans()),
            "applicable": draw(st.booleans()),
            "detail": "fixture",
        }
        for rule_id in RULE_IDS
    ]
    violations = [r["rule"] for r in rules if r["applicable"] and not r["passed"]]
    return {
        "brand": draw(st.sampled_from(BRANDS)),
        "rules": rules,
        "violations": violations,
        "violation_count": len(violations),
        "layout_distance": draw(st.none() | _score),
        "timings_ms": {"rules": 0, "total": 0},
    }


_META = {
    "width": 1080, "height": 2340, "format": "PNG", "matches_phone_screen": True,
    "jpeg_recompression_count": None, "exif_present": False, "exif_software": None,
}


@st.composite
def forensics_results(draw) -> dict:
    kind = draw(st.sampled_from(("ok", "skipped", "invalid", "unavailable")))
    if kind == "skipped":
        return fr.build_skipped_result()
    if kind == "invalid":
        return fr.build_invalid_result()
    if kind == "unavailable":
        return fr.build_unavailable_result(draw(st.sampled_from(UNAVAILABLE_CAUSES)))
    scores = {name: draw(_score) for name in SCORED_FIELDS}
    fields = [
        {
            "name": name,
            "bbox": draw(_bbox),
            "forensic_score": scores[name],
            "above_threshold": scores[name] >= 0.9873,
        }
        for name in SCORED_FIELDS
    ]
    image = draw(_score)
    return fr.build_result(
        status="OK",
        fields=fields,
        forensics={
            "image_score": image,
            "heatmap_key": "heatmaps/chk_x.png",
            "image_key_field": draw(st.sampled_from(KEY_FIELD_GROUPS)),
            "image_threshold": 0.9873,
            "image_above_threshold": image >= 0.9873,
        },
        missing_key_fields=[],
        flags=[],
        image_meta=_META,
        model_version="soibill-forensics-v2",
        domain="soibill_vn_synthetic",
        timings_ms=fr.build_timings(total=1),
    )


@st.composite
def layer_statuses(draw) -> LayerStatus:
    return LayerStatus(
        **{name: draw(st.sampled_from(values)) for name, values in ALLOWED_LAYER_STATUS.items()}
    )


@st.composite
def evidence_sets(draw) -> EvidenceSet:
    return EvidenceSet(
        bill_reading=draw(bill_readings()),
        ledger=draw(ledger_results()),
        consistency=draw(consistency_results()),
        forensics=draw(forensics_results()),
        request_time="2026-11-28T10:00:00+07:00",
        layer_status=draw(layer_statuses()),
        ledger_linked=draw(st.booleans()),
    )


# Fast variant for the 10,000-example hard-rule properties. Hard rules read only the ledger, so
# the other layers are drawn from a few prebuilt fixtures.
def _light_reading(status: str, txn_read: bool) -> dict:
    fields = {
        k: {"value": "x", "line_id": 1, "bbox": [0.0, 0.0, 1.0, 1.0], "status": "READ"}
        for k in FIELD_KEYS
    }
    if not txn_read:
        fields["txn_id"] = {"value": None, "line_id": None, "bbox": None, "status": "UNREADABLE"}
    return {
        "fields": fields, "ocr_lines": [], "image_size": {"width": 1, "height": 1},
        "reader_status": status, "timings_ms": {"total": 1},
    }


# Readable and unreadable txn_id, with OK and failed reader status.
_READING_FIXTURES = [
    _light_reading(status, txn) for status in ("OK", "OCR_EMPTY") for txn in (True, False)
]
_CONSISTENCY_FIXTURES = [
    {
        "brand": "vi_mau",
        "rules": [{"rule": r, "passed": True, "applicable": True, "detail": "fixture"} for r in RULE_IDS],
        "violations": [], "violation_count": 0, "layout_distance": None,
        "timings_ms": {"rules": 0, "total": 0},
    }
]
_FORENSICS_FIXTURES = [
    fr.build_skipped_result(),
    fr.build_invalid_result(),
    fr.build_unavailable_result("RUNTIME_ERROR"),
]


def _light_ledger(status: str, matched_mask: int, mismatched_mask: int, reason: str,
                  candidates: int) -> dict:
    matched = [n for i, n in enumerate(COMPARED_FIELDS) if matched_mask >> i & 1]
    mismatched = [n for i, n in enumerate(COMPARED_FIELDS) if mismatched_mask >> i & 1]
    return {
        "ledger": {
            "status": status, "reason": reason, "txn_id": None, "matched_on": matched,
            "mismatched_fields": mismatched, "candidates_count": candidates, "detail": "fixture",
        },
        "fields": [],
        "timings_ms": {"lookup": 0, "match": 0, "total": 0},
    }


_LIGHT_LEDGERS = st.builds(
    _light_ledger,
    st.sampled_from(LEDGER_STATUSES),
    st.integers(0, 31),
    st.integers(0, 31),
    st.sampled_from(RECONCILE_REASONS),
    st.integers(0, 3),
)


@st.composite
def light_evidence_sets(draw) -> EvidenceSet:
    return EvidenceSet(
        bill_reading=draw(st.sampled_from(_READING_FIXTURES)),
        ledger=draw(_LIGHT_LEDGERS),
        consistency=_CONSISTENCY_FIXTURES[0],
        forensics=draw(st.sampled_from(_FORENSICS_FIXTURES)),
        request_time="2026-11-28T10:00:00+07:00",
    )
