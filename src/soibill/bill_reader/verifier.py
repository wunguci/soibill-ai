"""Layer 1: verify each value appears in its source OCR line."""

from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import datetime

from soibill.bill_reader.models import (
    FIELD_KEYS,
    FIELD_STATUS_READ,
    STRING_COMPARE_KEYS,
    ExtractedField,
    OcrLine,
    VerifiedField,
    unreadable_field,
)
from soibill.utils.text_fold import fold

# Fixed brand strings that OCR often damages (dropped or swapped diacritics). Only these two
# keys may pass on a folded similarity instead of an exact substring.
FUZZY_KEYS: frozenset[str] = frozenset({"app_name", "status_text"})
FUZZY_RATIO = 0.85

# --- Amount_Normalizer -------------------------------------------------------

_AMOUNT_MAX_INPUT_LEN = 32
_AMOUNT_MAX_VALUE = 999_999_999_999
_AMOUNT_STRIP_RE = re.compile(r"[.,\s]+|vnd|đ|₫", re.IGNORECASE)
_ASCII_DIGITS_RE = re.compile(r"[0-9]+")


def normalize_amount(s: str) -> str | None:
    """Return the amount as a plain digit string, or None if invalid."""
    try:
        if not isinstance(s, str) or not s or len(s) > _AMOUNT_MAX_INPUT_LEN:
            return None
        digits = _AMOUNT_STRIP_RE.sub("", s)
        if not _ASCII_DIGITS_RE.fullmatch(digits):
            return None
        if len(digits) > 1 and digits[0] == "0":
            return None
        if int(digits) > _AMOUNT_MAX_VALUE:
            return None
        return digits
    except Exception:
        return None


# --- Datetime_Normalizer -----------------------------------------------------

_TZ_SUFFIX = "+07:00"
_T = r"(?P<H>\d{2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"
_DATETIME_FORMS = (
    # HH:mm dd/MM/yyyy
    re.compile(rf"{_T}\s+(?P<d>\d{{2}})/(?P<m>\d{{2}})/(?P<y>\d{{4}})"),
    # dd/MM/yyyy HH:mm:ss
    re.compile(rf"(?P<d>\d{{2}})/(?P<m>\d{{2}})/(?P<y>\d{{4}})\s+{_T}"),
    # dd-MM-yyyy HH:mm
    re.compile(rf"(?P<d>\d{{2}})-(?P<m>\d{{2}})-(?P<y>\d{{4}})\s+{_T}"),
    # yyyy-MM-ddTHH:mm:ss (optionally already suffixed with +07:00)
    re.compile(
        rf"(?P<y>\d{{4}})-(?P<m>\d{{2}})-(?P<d>\d{{2}})T{_T}"
        rf"(?:{re.escape(_TZ_SUFFIX)})?"
    ),
)


def normalize_datetime(s: str) -> str | None:
    """Return ``yyyy-MM-ddTHH:mm:ss+07:00`` for a supported form, else None."""
    try:
        if not isinstance(s, str):
            return None
        text = s.strip()
        if not text:
            return None
        for form in _DATETIME_FORMS:
            m = form.fullmatch(text)
            if m is None:
                continue
            year = int(m["y"])
            if not 2000 <= year <= 2099:
                return None
            dt = datetime(
                year,
                int(m["m"]),
                int(m["d"]),
                int(m["H"]),
                int(m["M"]),
                int(m["S"] or 0),
            )
            return dt.strftime("%Y-%m-%dT%H:%M:%S") + _TZ_SUFFIX
        return None
    except Exception:
        return None


# --- Per-field checks --------------------------------------------------------

_AMOUNT_CANDIDATE_RE = re.compile(r"(?<![0-9])(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]+(?:[.,][0-9]+)*)(?![0-9])")
_DATETIME_CANDIDATE_RES = (
    re.compile(r"(?<![0-9])[0-9]{2}:[0-9]{2}(?::[0-9]{2})?\s+[0-9]{2}/[0-9]{2}/[0-9]{4}(?![0-9])"),
    re.compile(r"(?<![0-9])[0-9]{2}/[0-9]{2}/[0-9]{4}\s+[0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?![0-9])"),
    re.compile(r"(?<![0-9])[0-9]{2}-[0-9]{2}-[0-9]{4}\s+[0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?![0-9])"),
    re.compile(r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\+07:00)?(?![0-9])"),
)
_DIGIT_RUN_RE = re.compile(r"[0-9]{4,}")
_LAST4_RE = re.compile(r"[0-9]{4}")
_WS_RE = re.compile(r"\s+")


def _verify_amount(value: str, text: str) -> bool:
    """True if some amount-like substring of ``text`` normalizes to ``value``."""
    try:
        target = normalize_amount(value)
        if target is None:
            return False
        return any(
            normalize_amount(m.group(0)) == target for m in _AMOUNT_CANDIDATE_RE.finditer(text)
        )
    except Exception:
        return False


def _verify_datetime(value: str, text: str) -> bool:
    """True if some date-time substring of ``text`` normalizes to ``value``."""
    try:
        target = normalize_datetime(value)
        if target is None or target != value:
            return False
        return any(
            normalize_datetime(m.group(0)) == target
            for pattern in _DATETIME_CANDIDATE_RES
            for m in pattern.finditer(text)
        )
    except Exception:
        return False


def _verify_last4(value: str, text: str) -> bool:
    """``value`` is 4 ASCII digits equal to the tail of a digit run of 4+ digits."""
    try:
        if not _LAST4_RE.fullmatch(value):
            return False
        return any(run.group(0)[-4:] == value for run in _DIGIT_RUN_RE.finditer(text))
    except Exception:
        return False


def _normalize_string(s: str) -> str:
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", s))


def _verify_string_field(value: str, text: str) -> bool:
    """NFC + whitespace collapse, then case-sensitive substring."""
    try:
        needle = _normalize_string(value)
        if not needle.strip():
            return False
        return needle in _normalize_string(text)
    except Exception:
        return False


def _fuzzy_line_match(value: str, text: str) -> bool:
    """Folded (no diacritics, lower case) difflib ratio of value vs the whole OCR line."""
    try:
        a, b = fold(value), fold(text)
        if not a or not b:
            return False
        return difflib.SequenceMatcher(None, a, b).ratio() >= FUZZY_RATIO
    except Exception:
        return False


def _check_value(key: str, value: str, text: str) -> bool:
    if key == "amount_vnd":
        return _verify_amount(value, text)
    if key == "datetime":
        return _verify_datetime(value, text)
    if key == "receiver_account_last4":
        return _verify_last4(value, text)
    if key in STRING_COMPARE_KEYS:
        return _verify_string_field(value, text)
    return False


def verify_field(
    key: str, field: ExtractedField, lines_by_id: dict[int, OcrLine]
) -> VerifiedField:
    """Verify one field against its source OCR line. Never raises."""
    try:
        value = field.value
        line_id = field.line_id
        if not isinstance(value, str) or value == "":
            return unreadable_field()
        if not isinstance(line_id, int) or isinstance(line_id, bool):
            return unreadable_field()
        line = lines_by_id.get(line_id)
        if line is None:
            return unreadable_field()
        if not _check_value(key, value, line.text):
            if key in FUZZY_KEYS and _fuzzy_line_match(value, line.text):
                # Tolerant path: the READ value is the cited OCR line verbatim (never the
                # model's text), so the value is still a substring of its source line.
                value = line.text
            else:
                return unreadable_field()
        return VerifiedField(
            value=value, line_id=line.line_id, bbox=line.bbox, status=FIELD_STATUS_READ
        )
    except Exception:
        return unreadable_field()


def verify_all(
    fields: dict[str, ExtractedField], lines: list[OcrLine]
) -> dict[str, VerifiedField]:
    """Verify the nine fields independently; missing keys become UNREADABLE."""
    try:
        lines_by_id = {line.line_id: line for line in lines}
    except Exception:
        lines_by_id = {}
    result: dict[str, VerifiedField] = {}
    for key in FIELD_KEYS:
        try:
            extracted = fields.get(key) if isinstance(fields, dict) else None
            result[key] = (
                verify_field(key, extracted, lines_by_id)
                if extracted is not None
                else unreadable_field()
            )
        except Exception:
            result[key] = unreadable_field()
    try:
        from soibill.bill_reader.roles import check_roles

        result = check_roles(result, lines)
    except Exception:
        pass
    return result
