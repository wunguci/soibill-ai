"""JSON helpers: BillReading (de)serialization, Haiku wrapper stripping, schema validation."""

from __future__ import annotations

import json
import re
from typing import Any

from soibill.bill_reader.models import (
    FIELD_KEYS,
    BillReading,
    Bbox,
    ExtractedField,
    ImageSize,
    OcrLine,
    VerifiedField,
)

_FENCE_RE = re.compile(r"```[ \t]*(?:json|JSON)?[ \t]*\r?\n?(.*?)```", re.DOTALL)


# --- BillReading round-trip (yêu cầu 8.9) -------------------------------------------------


def _field_to_dict(f: VerifiedField) -> dict[str, Any]:
    return {
        "value": f.value,
        "line_id": f.line_id,
        "bbox": f.bbox.to_list() if f.bbox is not None else None,
        "status": f.status,
    }


def _line_to_dict(line: OcrLine) -> dict[str, Any]:
    return {
        "line_id": line.line_id,
        "text": line.text,
        "bbox": line.bbox.to_list(),
        "confidence": line.confidence,
    }


def reading_to_dict(reading: BillReading) -> dict[str, Any]:
    """Convert a BillReading into a JSON-ready dict with exactly five top-level keys."""
    return {
        "fields": {k: _field_to_dict(v) for k, v in reading.fields.items()},
        "ocr_lines": [_line_to_dict(line) for line in reading.ocr_lines],
        "image_size": {
            "width": reading.image_size.width,
            "height": reading.image_size.height,
        },
        "reader_status": reading.reader_status,
        "timings_ms": dict(reading.timings_ms),
    }


def reading_from_dict(data: dict[str, Any]) -> BillReading:
    """Inverse of reading_to_dict. Raises ValueError/KeyError/TypeError on malformed input."""
    fields = {}
    for key, raw in data["fields"].items():
        bbox = raw["bbox"]
        fields[key] = VerifiedField(
            value=raw["value"],
            line_id=raw["line_id"],
            bbox=Bbox.from_list(bbox) if bbox is not None else None,
            status=raw["status"],
        )
    lines = [
        OcrLine(
            line_id=raw["line_id"],
            text=raw["text"],
            bbox=Bbox.from_list(raw["bbox"]),
            confidence=float(raw["confidence"]),
        )
        for raw in data["ocr_lines"]
    ]
    size = data["image_size"]
    return BillReading(
        fields=fields,
        ocr_lines=lines,
        image_size=ImageSize(int(size["width"]), int(size["height"])),
        reader_status=data["reader_status"],
        timings_ms={k: int(v) for k, v in data["timings_ms"].items()},
    )


def serialize(reading: BillReading) -> str:
    """BillReading -> JSON text (non-ASCII kept, ocr_lines order preserved)."""
    return json.dumps(reading_to_dict(reading), ensure_ascii=False)


def deserialize(text: str) -> BillReading:
    """JSON text -> BillReading; deserialize(serialize(r)) == r."""
    return reading_from_dict(json.loads(text))


# --- Haiku output wrapper (yêu cầu 4.11, 5.1) ---------------------------------------------


def strip_wrapper(raw_text: str) -> str:
    """Return the JSON object text inside Haiku output, removing ``` fences and prose.

    Prefers a fenced block; otherwise the first balanced-parse JSON object found
    from the first '{'. If nothing parses, returns the stripped input so the
    caller's json.loads fails and the response counts as schema-invalid.
    """
    text = raw_text.strip()
    match = _FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            _, end = decoder.raw_decode(text, start)
            return text[start:end]
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
    return text


# --- Schema validation of the nine-key extraction object ----------------------------------


def validate_extraction(obj: Any) -> dict[str, ExtractedField] | None:
    """Validate the Haiku object; return nine ExtractedField entries or None if invalid.

    Invalid: not a dict, missing key, unknown key, `value` not str/None,
    `line_id` not int/None (bool is not an int), entry not an object with
    exactly `value` and `line_id`.
    """
    if not isinstance(obj, dict) or set(obj.keys()) != set(FIELD_KEYS):
        return None
    result: dict[str, ExtractedField] = {}
    for key in FIELD_KEYS:
        entry = obj[key]
        if not isinstance(entry, dict) or set(entry.keys()) != {"value", "line_id"}:
            return None
        value, line_id = entry["value"], entry["line_id"]
        if value is not None and not isinstance(value, str):
            return None
        if line_id is not None and (isinstance(line_id, bool) or not isinstance(line_id, int)):
            return None
        result[key] = ExtractedField(value=value, line_id=line_id)
    return result


def parse_extraction(raw_text: str) -> dict[str, ExtractedField] | None:
    """strip_wrapper + json.loads + validate_extraction; None on any failure."""
    try:
        obj = json.loads(strip_wrapper(raw_text))
    except (json.JSONDecodeError, ValueError):
        return None
    return validate_extraction(obj)
