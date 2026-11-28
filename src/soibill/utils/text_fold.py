"""Pure text folding helpers (no project imports, safe to use from any layer)."""

from __future__ import annotations

import unicodedata


def strip_diacritics(text: str) -> str:
    """NFD, bỏ dấu kết hợp, đ/Đ thành d/D. Dùng để chịu lỗi mất dấu của OCR."""
    nfd = unicodedata.normalize("NFD", text)
    kept = "".join(c for c in nfd if not unicodedata.combining(c))
    return kept.replace("\u0111", "d").replace("\u0110", "D")


def fold(text: str) -> str:
    """Diacritics removed, lower case, whitespace collapsed."""
    return " ".join(strip_diacritics(text).lower().split())
