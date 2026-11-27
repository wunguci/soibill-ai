import json

from soibill.bill_reader.models import (
    FIELD_KEYS,
    BillReading,
    Bbox,
    ImageSize,
    OcrLine,
    VerifiedField,
    all_unreadable_fields,
)
from soibill.utils.json_utils import (
    deserialize,
    parse_extraction,
    serialize,
    strip_wrapper,
    validate_extraction,
)


def _good() -> dict:
    return {k: {"value": None, "line_id": None} for k in FIELD_KEYS}


def test_round_trip_preserves_order_and_types():
    fields = all_unreadable_fields()
    fields["amount_vnd"] = VerifiedField("150000", 2, Bbox(1, 2, 3, 4), "READ")
    lines = [
        OcrLine(3, "Ví Mẫu", Bbox(0, 0, 5, 5), 0.5),
        OcrLine(1, "150.000", Bbox(1, 2, 3, 4), 1.0),
    ]
    r = BillReading(fields, lines, ImageSize(10, 20), "OK", {"total": 7})
    assert deserialize(serialize(r)) == r


def test_strip_fence_and_prose():
    body = json.dumps(_good())
    assert json.loads(strip_wrapper(f"```json\n{body}\n```")) == _good()
    assert json.loads(strip_wrapper(f"Đây là kết quả: {body} xong.")) == _good()
    assert parse_extraction(f"ok ```\n{body}\n``` bye") is not None


def test_schema_invalid_cases():
    assert validate_extraction(_good()) is not None
    missing = _good(); del missing["txn_id"]
    unknown = _good(); unknown["extra"] = {"value": None, "line_id": None}
    bad_value = _good(); bad_value["message"]["value"] = 5
    bad_id = _good(); bad_id["message"]["line_id"] = "1"
    bool_id = _good(); bool_id["message"]["line_id"] = True
    for o in (missing, unknown, bad_value, bad_id, bool_id, [], None):
        assert validate_extraction(o) is None
    assert parse_extraction("not json") is None
