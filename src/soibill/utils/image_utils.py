"""Image validation, downscaling and post-processing helpers.

Pure functions of bytes: no storage or network access. On rejection only the
error code and the file size are logged, never image content.

Downscale rule (shared with forensics-service): when the long side is greater
than ``MAX_LONG_SIDE`` (2000 px) the long side becomes exactly 2000 and the
short side is ``round(short * 2000 / long)`` (at least 1), so the ratio is kept
within 1 px. Resampling is fixed to ``Image.Resampling.LANCZOS`` so the output
is deterministic for the same input and Pillow version. Re-encoding uses the
source format: PNG lossless (compress_level 6), JPEG quality 95, 4:4:4
subsampling.
"""

from __future__ import annotations

import io
import logging
import warnings
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from PIL import Image

logger = logging.getLogger(__name__)

MAX_BYTES = 10_485_760
MAX_LONG_SIDE = 2000
# Decoded size limit (review 30/11): a small PNG can declare a huge canvas and exhaust Lambda
# memory on load(). 40 Mpx is 160 MB as RGBA, far above any phone screenshot or scan.
MAX_PIXELS = 40_000_000
DOWNSCALE_RESAMPLING = Image.Resampling.LANCZOS
JPEG_QUALITY = 95

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


@dataclass(frozen=True)
class PreparedImage:
    data: bytes  # re-encoded if downscaled, else original bytes
    width: int
    height: int
    format: Literal["PNG", "JPEG"]


class ImageError(Enum):
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    IMAGE_TOO_LARGE = "IMAGE_TOO_LARGE"
    IMAGE_UNREADABLE = "IMAGE_UNREADABLE"


def sniff_format(raw: bytes) -> Literal["PNG", "JPEG"] | None:
    """Return the format from magic bytes only (never from name or MIME)."""
    if raw.startswith(_PNG_MAGIC):
        return "PNG"
    if raw.startswith(_JPEG_MAGIC):
        return "JPEG"
    return None


def downscaled_size(width: int, height: int, max_long_side: int = MAX_LONG_SIDE) -> tuple[int, int]:
    """Target size: unchanged if long side <= max, else long side == max."""
    long_side = max(width, height)
    if long_side <= max_long_side:
        return width, height
    scale = max_long_side / long_side
    if width >= height:
        return max_long_side, max(1, round(height * scale))
    return max(1, round(width * scale)), max_long_side


def downscale_to_long_side(img: Image.Image, max_long_side: int = MAX_LONG_SIDE) -> Image.Image:
    """Downscale a PIL image only if its long side exceeds ``max_long_side``."""
    size = downscaled_size(img.width, img.height, max_long_side)
    if size == (img.width, img.height):
        return img
    return img.resize(size, resample=DOWNSCALE_RESAMPLING)


def _encode(img: Image.Image, fmt: str) -> bytes:
    buf = io.BytesIO()
    if fmt == "JPEG":
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(buf, format="JPEG", quality=JPEG_QUALITY, subsampling=0)
    else:
        img.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def _reject(error: ImageError, size: int) -> ImageError:
    logger.warning("image rejected code=%s size=%d", error.value, size)
    return error


def validate_and_prepare(raw: bytes) -> PreparedImage | ImageError:
    size = len(raw)
    if size == 0:
        return _reject(ImageError.IMAGE_UNREADABLE, size)
    if size > MAX_BYTES:
        return _reject(ImageError.IMAGE_TOO_LARGE, size)
    fmt = sniff_format(raw)
    if fmt is None:
        return _reject(ImageError.UNSUPPORTED_FORMAT, size)
    try:
        with warnings.catch_warnings():
            # Pillow's own bomb check warns (or raises) at open; treat both as unreadable.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(raw))  # lazy: reads the header only
    except Exception:  # noqa: BLE001 - includes DecompressionBombError and the warning above
        return _reject(ImageError.IMAGE_UNREADABLE, size)
    try:
        with img:
            if img.width < 1 or img.height < 1 or img.width * img.height > MAX_PIXELS:
                return _reject(ImageError.IMAGE_UNREADABLE, size)
            img.load()
            if img.format != fmt:
                return _reject(ImageError.IMAGE_UNREADABLE, size)
            width, height = img.width, img.height
            if max(width, height) <= MAX_LONG_SIDE:
                return PreparedImage(data=raw, width=width, height=height, format=fmt)
            small = downscale_to_long_side(img)
            data = _encode(small, fmt)
            return PreparedImage(data=data, width=small.width, height=small.height, format=fmt)
    except Exception:  # noqa: BLE001 - any decode failure is IMAGE_UNREADABLE
        return _reject(ImageError.IMAGE_UNREADABLE, size)
