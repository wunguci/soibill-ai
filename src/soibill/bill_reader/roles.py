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
_VOWELS = frozenset("aeiouy")
_MIN_SKELETON_WORD = 3


def _fold(text: str) -> str:
    """Lowercase, strip diacritics, collapse spaces, map the OCR misread ``ro`` to ``o``."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = _WS_RE.sub(" ", text).strip()
    return text.replace("ro", "o")


def _skeleton(word: str) -> str:
    """Consonant skeleton: ASCII letters without vowels (OCR drops or garbles vowels)."""
    return "".join(c for c in word if "a" <= c <= "z" and c not in _VOWELS)


# Multi-word labels as skeleton word tuples, e.g. "nguoi nhan" -> ("ng", "nhn").
_LABEL_SKELETONS: dict[str, tuple[str, ...]] = {
    label: tuple(_skeleton(w) for w in label.split())
    for label in _ALL_LABELS
    if " " in label
}


def _role_of(label: str) -> str | None:
    if label in _RECEIVER_LABELS:
        return "receiver"
    if label in _SENDER_LABELS:
        return "sender"
    return None


def _is_subsequence(small: str, big: str) -> bool:
    it = iter(big)
    return all(ch in it for ch in small)


def _word_matches(word: str, canon: str, canon_skel: str, last: bool) -> bool:
    """Skeleton equality; for the last label word allow one garbled consonant."""
    skel = _skeleton(word)
    if skel == canon_skel:
        return True
    return (
        last
        and len(canon_skel) >= _MIN_SKELETON_WORD
        and _is_subsequence(canon_skel, skel)
        and len(skel) <= len(canon_skel) + 1
    )


def _tolerant_roles(words: list[str], whole: bool) -> set[str]:
    """Roles of multi-word labels that the leading ``words`` match.

    ``whole`` means the words are the entire line, so a truncated label (a word
    prefix of a canonical label, at least 3 letters) is accepted as well.
    """
    roles: set[str] = set()
    for label, skels in _LABEL_SKELETONS.items():
        canon_words = label.split()
        n = len(words)
        if n > len(canon_words) or (not whole and n != len(canon_words)):
            continue
        if sum(len(w) for w in words) < _MIN_SKELETON_WORD:
            continue
        ok = True
        for idx, word in enumerate(words):
            last = idx == len(canon_words) - 1
            if not _word_matches(word, canon_words[idx], skels[idx], last):
                ok = False
                break
        if ok:
            role = _role_of(label)
            if role is not None:
                roles.add(role)
    return roles


def _label_role_of_line(text: str, value: str | None = None) -> str | None:
    """Role for a line that is a whole label (optional trailing colon), else None."""
    folded = _fold(text).rstrip(":").strip()
    role = _role_of(folded)
    if role is not None:
        return role
    words = folded.split()
    if len(words) < 2:
        return None
    roles = _tolerant_roles(words, whole=True)
    return next(iter(roles)) if len(roles) == 1 else None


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
    # Tolerant: label words (damaged by OCR) at the line start, then ":" or space, then a value.
    words = folded.replace(":", " : ").split()
    for n in (4, 3, 2):
        if len(words) <= n or ":" in words[:n]:
            continue
        if not any(w != ":" for w in words[n:]):
            continue
        roles = _tolerant_roles(words[:n], whole=False)
        if len(roles) == 1:
            return next(iter(roles))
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


def _is_read(field: VerifiedField | None) -> bool:
    return field is not None and field.status == FIELD_STATUS_READ


def check_roles(
    fields: dict[str, VerifiedField], lines: list[OcrLine]
) -> dict[str, VerifiedField]:
    """Fix sender/receiver names found under the opposite role's label.

    A name under the other role's label moves to that role when the target field is
    not READ or holds the same value; two READ names under swapped labels are
    swapped; a name that cannot move is set UNREADABLE. Values are never invented.
    """
    try:
        lines_by_id = {line.line_id: line for line in lines}
        sender = fields.get("sender_name")
        receiver = fields.get("receiver_name")
        s_read, r_read = _is_read(sender), _is_read(receiver)
        s_role = _field_label_role(sender, lines_by_id) if s_read else None
        r_role = _field_label_role(receiver, lines_by_id) if r_read else None
        sender_wrong = s_role == "receiver"
        receiver_wrong = r_role == "sender"
        same_value = s_read and r_read and sender.value == receiver.value
        out = dict(fields)
        if same_value:
            if "sender" in (s_role, r_role) and "receiver" not in (s_role, r_role):
                out["receiver_name"] = unreadable_field()
            elif "receiver" in (s_role, r_role) and "sender" not in (s_role, r_role):
                out["sender_name"] = unreadable_field()
            else:
                return fields
            return out
        if not sender_wrong and not receiver_wrong:
            return fields
        if sender_wrong and receiver_wrong:
            out["sender_name"], out["receiver_name"] = receiver, sender
        elif sender_wrong:
            if not r_read:
                out["receiver_name"] = sender
            out["sender_name"] = unreadable_field()
        else:
            if not s_read:
                out["sender_name"] = receiver
            out["receiver_name"] = unreadable_field()
        return out
    except Exception:
        return fields
