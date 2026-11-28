"""Check sender/receiver roles against the label line printed before each name."""

from __future__ import annotations

import re
import unicodedata

from soibill.bill_reader.models import (
    FIELD_STATUS_READ,
    OcrLine,
    VerifiedField,
    unreadable_field,
)

_RECEIVER_LABELS = frozenset({"nguoi nhan", "ten nguoi thu huong", "nguoi thu huong", "den"})
_SENDER_LABELS = frozenset({"nguoi chuyen", "tu", "ten nguoi chuyen"})
_ALL_LABELS = tuple(sorted(_RECEIVER_LABELS | _SENDER_LABELS, key=len, reverse=True))
_WS_RE = re.compile(r"\s+")


def _fold(text: str) -> str:
    """Lowercase, strip diacritics, collapse spaces, map the OCR misread ``ro`` to ``o``."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = _WS_RE.sub(" ", text).strip()
    return text.replace("ro", "o")


def _role_of(label: str) -> str | None:
    if label in _RECEIVER_LABELS:
        return "receiver"
    if label in _SENDER_LABELS:
        return "sender"
    return None


def _label_role_of_line(text: str, value: str | None = None) -> str | None:
    """Role for a line that is a whole label (optional trailing colon), else None."""
    folded = _fold(text).rstrip(":").strip()
    return _role_of(folded)


def _same_line_role(text: str, value: str) -> str | None:
    """Role for a label prefix followed by ``:`` or whitespace before the value."""
    stripped = unicodedata.normalize("NFC", text).strip()
    if stripped.startswith(unicodedata.normalize("NFC", value)):
        return None
    folded = _fold(stripped)
    for label in _ALL_LABELS:
        if folded.startswith(label) and len(folded) > len(label):
            nxt = folded[len(label)]
            if nxt == ":" or nxt == " ":
                return _role_of(label)
    return None


def _field_label_role(
    field: VerifiedField, lines_by_id: dict[int, OcrLine]
) -> str | None:
    if field.line_id is None or field.value is None:
        return None
    line = lines_by_id.get(field.line_id)
    if line is not None:
        role = _same_line_role(line.text, field.value)
        if role is not None:
            return role
    prev = lines_by_id.get(field.line_id - 1)
    if prev is not None:
        return _label_role_of_line(prev.text)
    return None


def check_roles(
    fields: dict[str, VerifiedField], lines: list[OcrLine]
) -> dict[str, VerifiedField]:
    """Swap or drop sender/receiver names found under the opposite role's label."""
    try:
        lines_by_id = {line.line_id: line for line in lines}
        sender = fields.get("sender_name")
        receiver = fields.get("receiver_name")
        sender_wrong = receiver_wrong = False
        if sender is not None and sender.status == FIELD_STATUS_READ:
            sender_wrong = _field_label_role(sender, lines_by_id) == "receiver"
        if receiver is not None and receiver.status == FIELD_STATUS_READ:
            receiver_wrong = _field_label_role(receiver, lines_by_id) == "sender"
        if not sender_wrong and not receiver_wrong:
            return fields
        out = dict(fields)
        if sender_wrong and receiver_wrong:
            out["sender_name"], out["receiver_name"] = receiver, sender
        elif sender_wrong:
            out["sender_name"] = unreadable_field()
        else:
            out["receiver_name"] = unreadable_field()
        return out
    except Exception:
        return fields
