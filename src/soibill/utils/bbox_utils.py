"""Bounding box helpers: clipping, validity, row grouping and reading order.

Pure functions, no I/O. Used by the OCR_Engine to drop invalid boxes and to
assign consecutive ``line_id`` values (requirements 3.2, 3.3, 3.4).
"""

from __future__ import annotations

from typing import Sequence

from soibill.bill_reader.models import Bbox


def clip_bbox(bbox: Bbox, width: int, height: int) -> Bbox:
    """Clamp each coordinate into ``[0, width]`` / ``[0, height]``.

    The result may be degenerate (zero or negative extent); check it with
    :func:`is_valid_bbox`.
    """
    return Bbox(
        min(max(bbox.x_min, 0), width),
        min(max(bbox.y_min, 0), height),
        min(max(bbox.x_max, 0), width),
        min(max(bbox.y_max, 0), height),
    )


def is_valid_bbox(bbox: Bbox, width: int, height: int) -> bool:
    """``0 <= x_min < x_max <= width`` and ``0 <= y_min < y_max <= height``."""
    return (
        0 <= bbox.x_min < bbox.x_max <= width
        and 0 <= bbox.y_min < bbox.y_max <= height
    )


def clip_and_validate(bbox: Bbox, width: int, height: int) -> Bbox | None:
    """Clip to the image bounds; return ``None`` when the result is invalid."""
    clipped = clip_bbox(bbox, width, height)
    return clipped if is_valid_bbox(clipped, width, height) else None


def bbox_height(bbox: Bbox) -> int:
    return bbox.y_max - bbox.y_min


def same_row(a: Bbox, b: Bbox) -> bool:
    """True when the vertical distance between centers is at most 50% of the
    shorter box height. Computed in integers: |cy_a - cy_b| <= h/2 is
    |(ya_min + ya_max) - (yb_min + yb_max)| <= h.
    """
    shorter = min(bbox_height(a), bbox_height(b))
    center_diff_x2 = abs((a.y_min + a.y_max) - (b.y_min + b.y_max))
    return center_diff_x2 <= shorter


def group_rows(boxes: Sequence[Bbox]) -> list[list[int]]:
    """Group box indices into rows, ordered top to bottom, each row left to right.

    Boxes are visited in order of vertical center; a box joins the current row
    when it is on the same row as the row's first (anchor) box, otherwise it
    starts a new row. Using the anchor avoids chained drift across rows.
    Ties are broken by x_min and then by input index, so the result is
    deterministic.
    """
    order = sorted(
        range(len(boxes)),
        key=lambda i: (boxes[i].y_min + boxes[i].y_max, boxes[i].x_min, i),
    )
    rows: list[list[int]] = []
    anchor: Bbox | None = None
    for i in order:
        if anchor is not None and same_row(anchor, boxes[i]):
            rows[-1].append(i)
        else:
            rows.append([i])
            anchor = boxes[i]
    for row in rows:
        row.sort(key=lambda i: (boxes[i].x_min, boxes[i].x_max, i))
    return rows


def reading_order(boxes: Sequence[Bbox]) -> list[int]:
    """Indices of ``boxes`` in top-to-bottom, then left-to-right order."""
    return [i for row in group_rows(boxes) for i in row]
