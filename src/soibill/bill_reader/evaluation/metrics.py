"""Field_Accuracy and Fabricated_Value_Rate reporting (requirement 12.1-12.3, 12.10).

Pure functions over BillReading objects and reference labels. A label is a
``dict[Field_Key, str | None]``; ``None`` means the field is absent from the bill,
so the reader is correct when it returns UNREADABLE.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Any, Mapping

from soibill.bill_reader.models import (
    FIELD_KEYS,
    FIELD_STATUS_READ,
    STRING_COMPARE_KEYS,
    BillReading,
)
from soibill.bill_reader.verifier import _check_value
from soibill.utils.text_fold import fold, strip_diacritics  # noqa: F401  (re-export)
from soibill.utils.text_mask import mask_long_digits

NOT_AVAILABLE = "NOT_AVAILABLE"

# Keys that also get a folded (diacritics-insensitive) accuracy next to the exact one.
FOLDED_KEYS: tuple[str, ...] = ("app_name", "status_text")
FOLDED_RATIO = 0.90

Labels = Mapping[str, "str | None"]


@dataclass(frozen=True)
class FabricationViolation:
    bill: str
    key: str
    value: str | None
    line_id: int | None

    def to_dict(self) -> dict[str, Any]:
        return {"bill": self.bill, "key": self.key, "value": self.value, "line_id": self.line_id}


def field_matches(reading: BillReading, key: str, label: Labels) -> bool:
    """True when the field equals the reference label (None label <=> UNREADABLE)."""
    f = reading.fields.get(key)
    expected = label.get(key)
    if f is None:
        return expected is None
    if f.status == FIELD_STATUS_READ:
        return expected is not None and f.value == expected
    return expected is None


def field_accuracy(
    readings: Mapping[str, BillReading], labels: Mapping[str, Labels]
) -> dict[str, float | None]:
    """Per-key accuracy in percent, rounded to one decimal; None if no bill is labelled."""
    bills = [b for b in labels if b in readings]
    result: dict[str, float | None] = {}
    for key in FIELD_KEYS:
        if not bills:
            result[key] = None
            continue
        ok = sum(field_matches(readings[b], key, labels[b]) for b in bills)
        result[key] = round(100.0 * ok / len(bills), 1)
    return result


def folded_equal(a: str, b: str, ratio: float = FOLDED_RATIO) -> bool:
    return difflib.SequenceMatcher(None, fold(a), fold(b)).ratio() >= ratio


def field_matches_folded(reading: BillReading, key: str, label: Labels) -> bool:
    """Like `field_matches` but a READ string only has to match the label after folding."""
    f = reading.fields.get(key)
    expected = label.get(key)
    if f is not None and f.status == FIELD_STATUS_READ and f.value is not None and expected is not None:
        return folded_equal(f.value, expected)
    return field_matches(reading, key, label)


def field_accuracy_folded(
    readings: Mapping[str, BillReading], labels: Mapping[str, Labels]
) -> dict[str, float | None]:
    """Folded accuracy (percent, one decimal) for `FOLDED_KEYS`; None if no bill is labelled."""
    bills = [b for b in labels if b in readings]
    result: dict[str, float | None] = {}
    for key in FOLDED_KEYS:
        if not bills:
            result[key] = None
            continue
        ok = sum(field_matches_folded(readings[b], key, labels[b]) for b in bills)
        result[key] = round(100.0 * ok / len(bills), 1)
    return result


def is_fabricated(reading: BillReading, key: str) -> bool:
    """A READ field whose value cannot be re-derived from its source OCR line."""
    f = reading.fields.get(key)
    if f is None or f.status != FIELD_STATUS_READ:
        return False
    if f.value is None or f.line_id is None:
        return True
    line = next((ln for ln in reading.ocr_lines if ln.line_id == f.line_id), None)
    if line is None:
        return True
    value = f.value
    if key in STRING_COMPARE_KEYS:
        # the Lambda returns OCR lines with 8+ digit runs masked (8.7); mask the value the same way
        value = mask_long_digits(value)
    return not _check_value(key, value, line.text)


def find_fabrications(readings: Mapping[str, BillReading]) -> list[FabricationViolation]:
    out: list[FabricationViolation] = []
    for bill, reading in readings.items():
        for key in FIELD_KEYS:
            if is_fabricated(reading, key):
                f = reading.fields[key]
                out.append(FabricationViolation(bill, key, f.value, f.line_id))
    return out


def fabricated_value_rate(readings: Mapping[str, BillReading]) -> tuple[float, int, int]:
    """Return (rate percent with two decimals, violations, READ fields). Rate 0.0 if no READ."""
    violations = len(find_fabrications(readings))
    read_total = sum(
        1
        for r in readings.values()
        for k in FIELD_KEYS
        if k in r.fields and r.fields[k].status == FIELD_STATUS_READ
    )
    rate = round(100.0 * violations / read_total, 2) if read_total else 0.0
    return rate, violations, read_total


def negative_results(
    reader_acc: Mapping[str, float | None], baseline_acc: Mapping[str, float | None]
) -> list[dict[str, Any]]:
    """Keys where Bill_Reader does not beat the baseline (not strictly higher, or unmeasured)."""
    out = []
    for key in FIELD_KEYS:
        r, b = reader_acc.get(key), baseline_acc.get(key)
        if r is None or b is None or r <= b:
            out.append({"key": key, "bill_reader": r, "baseline": b})
    return out


def build_report(
    reader_readings: Mapping[str, BillReading],
    baseline_readings: Mapping[str, BillReading],
    labels: Mapping[str, Labels],
    published_benchmark: Mapping[str, float] | float | None = None,
    published_benchmark_source: str | None = None,
) -> dict[str, Any]:
    """JSON-serializable report. ``published_benchmark`` is a per-key mapping or a single
    number; when absent it renders NOT_AVAILABLE (no value is invented)."""
    reader_acc = field_accuracy(reader_readings, labels)
    baseline_acc = field_accuracy(baseline_readings, labels)
    folded_acc = field_accuracy_folded(reader_readings, labels)

    def bench(key: str) -> float | str:
        if isinstance(published_benchmark, Mapping):
            v = published_benchmark.get(key)
            return NOT_AVAILABLE if v is None else v
        return NOT_AVAILABLE if published_benchmark is None else published_benchmark

    violations = find_fabrications(reader_readings)
    rate, n_viol, n_read = fabricated_value_rate(reader_readings)
    negatives = negative_results(reader_acc, baseline_acc)
    return {
        "n_bills": len([b for b in labels if b in reader_readings]),
        "field_accuracy": {
            key: {
                "bill_reader": reader_acc[key],
                "ocr_rules_baseline": baseline_acc[key],
                "published_benchmark": bench(key),
                **({"bill_reader_folded": folded_acc[key]} if key in folded_acc else {}),
            }
            for key in FIELD_KEYS
        },
        "published_benchmark_source": published_benchmark_source or NOT_AVAILABLE,
        "fabricated_value_rate": {
            "percent": rate,
            "violations": n_viol,
            "read_fields": n_read,
            "target": 0,
            "cases": [v.to_dict() for v in violations],
        },
        "negative_results": negatives,
        "run_failed": n_viol > 0,
    }


def _pct(v: Any, digits: int = 1, na: str = NOT_AVAILABLE) -> str:
    return f"{v:.{digits}f}%" if isinstance(v, (int, float)) else (str(v) if v else na)


def render_markdown(report: Mapping[str, Any]) -> str:
    """Markdown rendering of ``build_report`` output (non-accusatory wording)."""
    lines = [
        "# Bill_Reader evaluation",
        "",
        f"Bills: {report['n_bills']}. Run status: "
        + ("FAILED" if report["run_failed"] else "PASSED"),
        "",
        f"Published benchmark source: {report['published_benchmark_source']}",
        "",
        "## Field_Accuracy",
        "",
        "| Field_Key | Bill_Reader | Bill_Reader (folded) | OCR_Rules_Baseline | Published benchmark |",
        "|---|---|---|---|---|",
    ]
    for key, row in report["field_accuracy"].items():
        lines.append(
            f"| {key} | {_pct(row['bill_reader'])} | {_pct(row.get('bill_reader_folded'), na='')} "
            f"| {_pct(row['ocr_rules_baseline'])} "
            f"| {_pct(row['published_benchmark'])} |"
        )
    fv = report["fabricated_value_rate"]
    lines += [
        "",
        "## Fabricated_Value_Rate",
        "",
        f"{fv['percent']:.2f}% ({fv['violations']} of {fv['read_fields']} READ fields, target 0).",
    ]
    if fv["cases"]:
        lines += ["", "| Bill | Field_Key | value | line_id |", "|---|---|---|---|"]
        for c in fv["cases"]:
            lines.append(f"| {c['bill']} | {c['key']} | {c['value']} | {c['line_id']} |")
    lines += ["", "## Negative results", ""]
    if report["negative_results"]:
        lines.append("Keys where Bill_Reader is not higher than OCR_Rules_Baseline:")
        lines.append("")
        for n in report["negative_results"]:
            lines.append(
                f"- {n['key']}: Bill_Reader {_pct(n['bill_reader'])}, "
                f"baseline {_pct(n['baseline'])}"
            )
    else:
        lines.append("None: Bill_Reader is higher than the baseline on every key.")
    return "\n".join(lines) + "\n"
