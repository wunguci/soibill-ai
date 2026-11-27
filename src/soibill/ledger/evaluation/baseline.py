"""Baseline_TxnId_Only (yêu cầu 15.6): chỉ xét txn_id có trong sổ hay không.

``match`` khi txn_id (đã chuẩn hóa) có trong sổ của seller, ngược lại ``not_found``.
Không so sánh trường nào khác. txn_id UNREADABLE -> ``not_found``.
"""

from __future__ import annotations

from typing import Any, Iterable

from soibill.ledger.matcher import normalize_txn_id


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _bill_txn_id(reading: Any) -> str | None:
    fields = _get(reading, "fields")
    field = _get(fields, "txn_id")
    if field is None or _get(field, "status") != "READ":
        return None
    value = _get(field, "value")
    if not isinstance(value, str):
        return None
    return value


def baseline_txn_id_only(
    reading: Any,
    entries: Iterable[Any],
    seller_id: str | None = None,
) -> str:
    """Trả ``"match"`` hoặc ``"not_found"``.

    ``entries``: mục sổ (LedgerEntry hoặc dict). Nếu ``seller_id`` được cho, chỉ xét
    các mục của seller đó (dùng khi truyền cả ledger.json).
    """
    raw = _bill_txn_id(reading)
    if raw is None:
        return "not_found"
    wanted = normalize_txn_id(raw)
    if not wanted:
        return "not_found"
    for e in entries:
        if seller_id is not None and _get(e, "seller_id") != seller_id:
            continue
        tid = _get(e, "txn_id")
        if isinstance(tid, str) and normalize_txn_id(tid) == wanted:
            return "match"
    return "not_found"
