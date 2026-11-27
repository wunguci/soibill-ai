"""OCR_Rules_Baseline: OCR + regex/rules extraction, no Haiku (requirements 12.1, 12.10).

Returns the same nine-field structure as the Haiku extractor (``dict[str, ExtractedField]``),
so the output goes through ``verifier.verify_all`` and the baseline is measured with the
same Verifier as Bill_Reader. Rules only know the simulated brands: Ví Mẫu, Ngân hàng Sen,
Ngân hàng Lúa (labels and txn_id formats follow the notebook 02 templates).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from soibill.bill_reader.models import FIELD_KEYS, ExtractedField, OcrLine
from soibill.bill_reader.verifier import normalize_amount, normalize_datetime

__all__ = ["extract_baseline", "run_baseline"]

_EMPTY = ExtractedField(value=None, line_id=None)

APP_NAMES: tuple[str, ...] = ("Ví Mẫu", "Ngân hàng Sen", "Ngân hàng Lúa")
STATUS_TEXTS: tuple[str, ...] = (
    "Chuyển tiền thành công",
    "Giao dịch thành công",
    "Chuyển khoản thành công",
)

# Row labels per key, from the three brand templates.
LABELS: dict[str, tuple[str, ...]] = {
    "receiver_name": ("Người nhận", "Tên người thụ hưởng"),
    "receiver_account_last4": ("Tài khoản nhận", "Tài khoản thụ hưởng", "Số tài khoản"),
    "sender_name": ("Người gửi", "Người chuyển", "Từ"),
    "datetime": ("Thời gian giao dịch", "Thời gian"),
    "txn_id": ("Mã giao dịch", "Số tham chiếu"),
    "message": ("Nội dung chuyển khoản", "Nội dung", "Lời nhắn"),
}

TXN_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Ví Mẫu: VM + yyMMdd + 5 digits
    re.compile(r"(?<![A-Z0-9])VM\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{5}(?![A-Z0-9])"),
    # Ngân hàng Sen: FT + yy + day of year (001-366) + 6 digits
    re.compile(r"(?<![A-Z0-9])FT\d{2}(?:00[1-9]|0[1-9]\d|[12]\d{2}|3[0-5]\d|36[0-6])\d{6}(?![A-Z0-9])"),
    # Ngân hàng Lúa: NL + yyMMdd + 2 uppercase letters (no I, O) + 4 digits
    re.compile(
        r"(?<![A-Z0-9])NL\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[A-HJ-NP-Z]{2}\d{4}(?![A-Z0-9])"
    ),
)

_DATETIME_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<!\d)\d{2}:\d{2}(?::\d{2})?\s+\d{2}/\d{2}/\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}(?::\d{2})?(?!\d)"),
    re.compile(r"(?<!\d)\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(?::\d{2})?(?!\d)"),
)
_AMOUNT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(?:đ|₫|VND)", re.IGNORECASE)
_LAST4_RE = re.compile(r"(\d{4,})\s*$")
_LABEL_SEP = " :.-\t"


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _ordered(lines: list[OcrLine]) -> list[OcrLine]:
    return sorted(lines, key=lambda l: (l.bbox.y_min, l.bbox.x_min, l.line_id))


def _label_remainder(line: OcrLine, label: str) -> str | None:
    """Text after ``label`` when the line starts with it as a whole word; else None."""
    text = unicodedata.normalize("NFC", line.text).strip()
    if not _fold(text).startswith(_fold(label)):
        return None
    rest = text[len(label) :]
    if rest and rest[0] not in _LABEL_SEP:
        return None
    return rest.lstrip(_LABEL_SEP).strip()


def _is_label_line(line: OcrLine) -> bool:
    return any(_label_remainder(line, lb) is not None for labels in LABELS.values() for lb in labels)


def _value_line_for_label(label_line: OcrLine, ordered: list[OcrLine]) -> OcrLine | None:
    """Value on the label's row (to its right), else the next line below."""
    box = label_line.bbox
    centre = (box.y_min + box.y_max) / 2
    same_row = [
        l
        for l in ordered
        if l.line_id != label_line.line_id
        and l.bbox.x_min >= box.x_max
        and l.bbox.y_min <= centre <= l.bbox.y_max
    ]
    if same_row:
        return min(same_row, key=lambda l: l.bbox.x_min)
    below = [
        l
        for l in ordered
        if l.line_id != label_line.line_id and (l.bbox.y_min + l.bbox.y_max) / 2 > centre
    ]
    return below[0] if below else None


def _labelled(key: str, lines: list[OcrLine], ordered: list[OcrLine]) -> tuple[str, OcrLine] | None:
    """Raw value text and the OCR line it is written in, for a label-driven key."""
    for label in sorted(LABELS[key], key=len, reverse=True):
        for line in ordered:
            rest = _label_remainder(line, label)
            if rest is None:
                continue
            if rest:
                return rest, line
            value_line = _value_line_for_label(line, ordered)
            if value_line is not None and not _is_label_line(value_line):
                text = unicodedata.normalize("NFC", value_line.text).strip()
                if text:
                    return text, value_line
    return None


def _find_known(candidates: tuple[str, ...], ordered: list[OcrLine]) -> ExtractedField:
    for line in ordered:
        text = unicodedata.normalize("NFC", line.text)
        folded = _fold(text)
        for name in candidates:
            idx = folded.find(_fold(name))
            if idx >= 0 and len(folded) == len(text):
                return ExtractedField(value=text[idx : idx + len(name)], line_id=line.line_id)
    return _EMPTY


def _find_amount(ordered: list[OcrLine]) -> ExtractedField:
    for line in ordered:
        for match in _AMOUNT_RE.finditer(line.text):
            if normalize_amount(match.group(1)) is not None:
                return ExtractedField(value=normalize_amount(match.group(1)), line_id=line.line_id)
    return _EMPTY


def _find_datetime(ordered: list[OcrLine], preferred: OcrLine | None) -> ExtractedField:
    pool = ([preferred] if preferred is not None else []) + ordered
    for line in pool:
        for pattern in _DATETIME_RES:
            for match in pattern.finditer(line.text):
                iso = normalize_datetime(match.group(0))
                if iso is not None:
                    return ExtractedField(value=iso, line_id=line.line_id)
    return _EMPTY


def _find_txn(ordered: list[OcrLine], preferred: OcrLine | None) -> ExtractedField:
    pool = ([preferred] if preferred is not None else []) + ordered
    for line in pool:
        text = unicodedata.normalize("NFC", line.text)
        for pattern in TXN_PATTERNS:
            match = pattern.search(text)
            if match:
                return ExtractedField(value=match.group(0), line_id=line.line_id)
    return _EMPTY


def _find_last4(lines: list[OcrLine], ordered: list[OcrLine]) -> ExtractedField:
    hit = _labelled("receiver_account_last4", lines, ordered)
    if hit is None:
        return _EMPTY
    raw, line = hit
    match = _LAST4_RE.search(raw)
    if match is None:
        return _EMPTY
    return ExtractedField(value=match.group(1)[-4:], line_id=line.line_id)


def _text_field(key: str, lines: list[OcrLine], ordered: list[OcrLine]) -> ExtractedField:
    hit = _labelled(key, lines, ordered)
    if hit is None:
        return _EMPTY
    raw, line = hit
    return ExtractedField(value=raw, line_id=line.line_id)


def extract_baseline(lines: list[OcrLine]) -> dict[str, ExtractedField]:
    """Nine ExtractedField entries from OCR lines by rules only. Never raises."""
    result: dict[str, ExtractedField] = {key: _EMPTY for key in FIELD_KEYS}
    try:
        ordered = _ordered(list(lines))
        if not ordered:
            return result
        dt_hit = _labelled("datetime", lines, ordered)
        txn_hit = _labelled("txn_id", lines, ordered)
        result["app_name"] = _find_known(APP_NAMES, ordered)
        result["status_text"] = _find_known(STATUS_TEXTS, ordered)
        result["amount_vnd"] = _find_amount(ordered)
        result["datetime"] = _find_datetime(ordered, dt_hit[1] if dt_hit else None)
        result["txn_id"] = _find_txn(ordered, txn_hit[1] if txn_hit else None)
        result["receiver_account_last4"] = _find_last4(lines, ordered)
        for key in ("sender_name", "receiver_name", "message"):
            result[key] = _text_field(key, lines, ordered)
    except Exception:  # noqa: BLE001 - a baseline failure must not stop the evaluation run
        return {key: _EMPTY for key in FIELD_KEYS}
    return result


def run_baseline(prepared: Any) -> dict[str, ExtractedField]:
    """OCR a prepared image, then apply the rules. Empty fields when OCR fails."""
    from soibill.bill_reader import ocr

    lines = ocr.recognize(prepared)
    if isinstance(lines, ocr.OcrError):
        return {key: _EMPTY for key in FIELD_KEYS}
    return extract_baseline(lines)
