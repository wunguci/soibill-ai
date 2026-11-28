"""Digit-run masking shared by the reader Lambda and the evaluation code (8.7)."""

from __future__ import annotations

import re

_LONG_DIGITS = re.compile(r"\d{8,}")


def mask_long_digits(text: str) -> str:
    """Keep the last 4 digits of any run of 8+ digits so no full account number leaves (8.7)."""
    return _LONG_DIGITS.sub(lambda m: "*" * (len(m.group()) - 4) + m.group()[-4:], text)
