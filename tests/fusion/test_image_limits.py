"""Decoded-size limit of validate_and_prepare (review 30/11, bug 1)."""
from __future__ import annotations

import io

from PIL import Image

from soibill.utils.image_utils import MAX_PIXELS, ImageError, PreparedImage, validate_and_prepare


def _png(size: tuple[int, int], mode: str = "1") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, 1 if mode == "1" else 255).save(buf, format="PNG")
    return buf.getvalue()


def huge_png() -> bytes:
    """12000 x 12000 single-colour PNG: 144 Mpx, well under 1 MB on disk."""
    return _png((12000, 12000))


def test_huge_canvas_png_is_rejected_without_decoding():
    data = huge_png()
    assert len(data) < 1_000_000
    assert 12000 * 12000 > MAX_PIXELS
    assert validate_and_prepare(data) is ImageError.IMAGE_UNREADABLE


def test_just_over_the_limit_is_rejected():
    assert validate_and_prepare(_png((8000, 5001))) is ImageError.IMAGE_UNREADABLE


def test_tall_screenshot_still_passes_and_is_downscaled():
    out = validate_and_prepare(_png((2000, 4000), "L"))
    assert isinstance(out, PreparedImage)
    assert (out.width, out.height) == (1000, 2000)
