"""Mô hình dữ liệu của Bill_Reader (giao diện BillReading, yêu cầu 8)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FIELD_KEYS: tuple[str, ...] = (
    "app_name",
    "status_text",
    "amount_vnd",
    "datetime",
    "sender_name",
    "receiver_name",
    "receiver_account_last4",
    "txn_id",
    "message",
)

STRING_COMPARE_KEYS: frozenset[str] = frozenset(
    {"app_name", "status_text", "sender_name", "receiver_name", "txn_id", "message"}
)

# Giá trị reader_status hợp lệ (yêu cầu 8.2).
READER_STATUS_OK = "OK"
READER_STATUS_OCR_EMPTY = "OCR_EMPTY"
READER_STATUS_OCR_FAILED = "OCR_FAILED"
READER_STATUS_SCHEMA_INVALID = "SCHEMA_INVALID"
READER_STATUS_EXTRACTOR_UNAVAILABLE = "EXTRACTOR_UNAVAILABLE"

READER_STATUSES: frozenset[str] = frozenset(
    {
        READER_STATUS_OK,
        READER_STATUS_OCR_EMPTY,
        READER_STATUS_OCR_FAILED,
        READER_STATUS_SCHEMA_INVALID,
        READER_STATUS_EXTRACTOR_UNAVAILABLE,
    }
)

FIELD_STATUS_READ = "READ"
FIELD_STATUS_UNREADABLE = "UNREADABLE"
FIELD_STATUSES: frozenset[str] = frozenset({FIELD_STATUS_READ, FIELD_STATUS_UNREADABLE})

FieldStatus = Literal["READ", "UNREADABLE"]

TIMING_KEYS: tuple[str, ...] = ("validate", "store", "ocr_wait", "ocr", "extract", "verify", "total")


@dataclass(frozen=True)
class Bbox:
    """Hộp bao theo pixel của ảnh đã chuẩn bị: (x_min, y_min, x_max, y_max)."""

    x_min: int
    y_min: int
    x_max: int
    y_max: int

    def to_list(self) -> list[int]:
        return [self.x_min, self.y_min, self.x_max, self.y_max]

    @classmethod
    def from_list(cls, values: list[int] | tuple[int, int, int, int]) -> "Bbox":
        x_min, y_min, x_max, y_max = values
        return cls(int(x_min), int(y_min), int(x_max), int(y_max))


@dataclass(frozen=True)
class OcrLine:
    line_id: int
    text: str
    bbox: Bbox
    confidence: float


@dataclass(frozen=True)
class ExtractedField:
    """Đề xuất của Nova: giá trị và dòng OCR nguồn (cả hai có thể là None)."""

    value: str | None
    line_id: int | None


@dataclass(frozen=True)
class VerifiedField:
    value: str | None
    line_id: int | None
    bbox: Bbox | None
    status: FieldStatus


@dataclass(frozen=True)
class ImageSize:
    width: int
    height: int


@dataclass(frozen=True)
class BillReading:
    """Đúng năm khóa cấp cao: fields, ocr_lines, image_size, reader_status, timings_ms."""

    fields: dict[str, VerifiedField]
    ocr_lines: list[OcrLine] = field(default_factory=list)
    image_size: ImageSize = ImageSize(0, 0)
    reader_status: str = READER_STATUS_OK
    timings_ms: dict[str, int] = field(default_factory=dict)


def unreadable_field() -> VerifiedField:
    return VerifiedField(value=None, line_id=None, bbox=None, status=FIELD_STATUS_UNREADABLE)


def all_unreadable_fields() -> dict[str, VerifiedField]:
    return {key: unreadable_field() for key in FIELD_KEYS}
