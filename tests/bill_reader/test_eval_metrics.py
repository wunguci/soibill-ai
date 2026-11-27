import json

from soibill.bill_reader.evaluation.metrics import (
    NOT_AVAILABLE,
    build_report,
    render_markdown,
)
from soibill.bill_reader.models import (
    Bbox,
    BillReading,
    OcrLine,
    VerifiedField,
    all_unreadable_fields,
)

BB = Bbox(0, 0, 10, 10)


def _reading(fields: dict[str, tuple[str, int]], text: str) -> BillReading:
    f = all_unreadable_fields()
    for k, (v, i) in fields.items():
        f[k] = VerifiedField(v, i, BB, "READ")
    return BillReading(fields=f, ocr_lines=[OcrLine(0, text, BB, 0.9)])


def test_report_accuracy_fabrication_and_negatives():
    good = _reading({"amount_vnd": ("50000", 0)}, "So tien 50.000 VND")
    bad = _reading({"amount_vnd": ("90000", 0)}, "So tien 50.000 VND")
    base = _reading({}, "So tien 50.000 VND")
    labels = {"a": {"amount_vnd": "50000"}, "b": {"amount_vnd": "50000"}}
    rep = build_report({"a": good, "b": bad}, {"a": base, "b": base}, labels)
    assert rep["field_accuracy"]["amount_vnd"]["bill_reader"] == 50.0
    assert rep["field_accuracy"]["amount_vnd"]["published_benchmark"] == NOT_AVAILABLE
    fv = rep["fabricated_value_rate"]
    assert fv["percent"] == 50.0 and fv["cases"] == [
        {"bill": "b", "key": "amount_vnd", "value": "90000", "line_id": 0}
    ]
    assert rep["run_failed"] is True
    assert any(n["key"] == "app_name" for n in rep["negative_results"])
    assert not any(n["key"] == "amount_vnd" for n in rep["negative_results"])
    json.dumps(rep)
    assert "FAILED" in render_markdown(rep)
