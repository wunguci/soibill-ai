"""Fixed Vietnamese explanation templates and stop points (requirement 9).

There is no language model in this path: the explanation is always one of these texts. The texts
are neutral. They never accuse anyone and never say or imply that an image is unedited, genuine
or verified. Python 3.11 compatible.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from soibill.fusion.result import SAFE_DEFAULT_EXPLANATION_VI, SAFE_DEFAULT_STOP_POINT_VI
from soibill.fusion.rules import bill_has_txn_id, retake_condition
from soibill.fusion.types import EvidenceSet, Verdict

# Conditions allowed for each verdict (review 29/11, docs/DECISIONS.md). The explanation and the
# stop point are always chosen from the pair (verdict, condition), so a condition of another
# verdict can never give a sentence that contradicts the verdict.
CONDITIONS_BY_VERDICT = {
    Verdict.RECEIVED: ("default", "no_txn"),
    Verdict.NOT_FOUND: ("default", "retake", "ledger_unavailable", "no_ledger", "clean_image"),
    Verdict.TAMPERED_SUSPECTED: ("ledger_mismatch", "signals"),
}
CONDITIONS = tuple(dict.fromkeys(c for cs in CONDITIONS_BY_VERDICT.values() for c in cs))
# "default" of TAMPERED_SUSPECTED is the more cautious of its two texts.
_DEFAULT_ALIAS = {Verdict.TAMPERED_SUSPECTED: "signals"}

# English reference text of requirement 9.6 in the comment, Vietnamese text as the value.
EXPLANATIONS = {
    Verdict.RECEIVED: {
        # "The ledger shows this payment, and the amount and transaction code match."
        "default": "Sổ ghi nhận khoản thanh toán này, số tiền và mã giao dịch khớp.",
        # Bill without a readable txn_id: amount, time and sender matched with a single ledger
        # candidate (Confirmed_Match), so the text does not mention the code.
        "no_txn": "Sổ ghi nhận khoản thanh toán này, số tiền, thời gian và người gửi khớp.",
    },
    Verdict.NOT_FOUND: {
        # "No matching payment is in the ledger yet, so the money has not been seen."
        "default": SAFE_DEFAULT_EXPLANATION_VI,
        # "The amount or transaction code could not be read from the image."
        "retake": "Chưa đọc được số tiền hoặc mã giao dịch từ ảnh.",
        # "The ledger could not be read just now, so the payment could not be confirmed."
        "ledger_unavailable": "Chưa đọc được sổ lúc này nên chưa xác nhận được khoản thanh toán.",
        # "No ledger is linked, so the money could not be confirmed."
        "no_ledger": "Chưa liên kết sổ nên chưa xác nhận được tiền.",
        # "No matching payment is in the ledger yet. A clean image is not enough without a ledger
        # entry." The text says an image alone is not enough; it does not call the image clean.
        "clean_image": (
            "Chưa thấy khoản thanh toán khớp trong sổ. Chỉ có ảnh thì chưa đủ, cần có dòng ghi trong sổ."
        ),
    },
    Verdict.TAMPERED_SUSPECTED: {
        # (i) ledger.status = mismatch: a ledger row was found and differs from the bill.
        "ledger_mismatch": "Số tiền hoặc thông tin trên bill khác với giao dịch tương ứng trong sổ.",
        # (ii) high risk from layout or content signals while the ledger did not confirm the
        # payment (no ledger, no row, ledger unavailable, ambiguous or incomplete match). Neutral:
        # it does not say the image was edited.
        "signals": (
            "Bố cục hoặc nội dung bill có điểm bất thường so với mẫu, và sổ chưa xác nhận được khoản này."
        ),
    },
}

STOP_POINTS = {
    Verdict.RECEIVED: {
        # "The ledger number is the amount you received."
        "default": "Con số trong sổ là số tiền bạn đã nhận.",
        "no_txn": "Con số trong sổ là số tiền bạn đã nhận.",
    },
    Verdict.NOT_FOUND: {
        # "Not in the ledger yet means do not deliver yet."
        "default": SAFE_DEFAULT_STOP_POINT_VI,
        "clean_image": SAFE_DEFAULT_STOP_POINT_VI,
        # "Retake the photo so the amount and transaction code are readable."
        "retake": "Hãy chụp lại ảnh để thấy rõ số tiền và mã giao dịch.",
        # "Try again in a moment before delivering."
        "ledger_unavailable": "Hãy thử lại sau ít phút trước khi giao hàng.",
        # "Link a ledger or check your payment app before delivering."
        "no_ledger": "Hãy liên kết sổ hoặc kiểm tra ứng dụng thanh toán trước khi giao hàng.",
    },
    Verdict.TAMPERED_SUSPECTED: {
        # "Do not deliver. Compare the ledger amount with the amount on the image."
        "ledger_mismatch": "Đừng giao hàng. Hãy so số tiền trong sổ với số tiền trên ảnh.",
        "signals": "Đừng giao hàng cho tới khi thấy khoản này trong sổ hoặc ứng dụng thanh toán.",
    },
}


def _verdict(value: Verdict | str) -> Verdict:
    return value if isinstance(value, Verdict) else Verdict(value)


def _condition(v: Verdict, condition: str) -> str:
    if condition == "default":
        condition = _DEFAULT_ALIAS.get(v, "default")
    if condition not in CONDITIONS_BY_VERDICT[v]:
        raise ValueError(f"condition {condition!r} does not apply to {v.value}")
    return condition


def explanation_template(verdict: Verdict | str, condition: str = "default") -> str:
    """Explanation for one (verdict, condition) pair; an unknown pair raises ValueError."""
    v = _verdict(verdict)
    return EXPLANATIONS[v][_condition(v, condition)]


def stop_point(verdict: Verdict | str, condition: str = "default") -> str:
    """Stop point for one (verdict, condition) pair. Every TAMPERED_SUSPECTED stop point says
    "đừng giao hàng"."""
    v = _verdict(verdict)
    return STOP_POINTS[v][_condition(v, condition)]


_VN_TZ = timezone(timedelta(hours=7))


def txn_reuse_warning(first_checked_at: str | None, request_time: str | None) -> str:
    """Warning put in front of the stop point when the transaction code already matched in an
    earlier check (flag TXN_ALREADY_CHECKED). The verdict is not changed. The time is shown in
    +07:00 as HH:MM, with the date added when it is not the day of the request."""
    tail = "Nếu đây là đơn khác, đừng giao hàng."
    try:
        first = datetime.fromisoformat(first_checked_at).astimezone(_VN_TZ) if first_checked_at else None
    except (TypeError, ValueError):
        first = None
    if first is None:
        return f"Mã giao dịch này đã được soi trước đó. {tail}"
    when = f"{first:%H:%M}"
    try:
        today = datetime.fromisoformat(request_time).astimezone(_VN_TZ).date() if request_time else None
    except (TypeError, ValueError):
        today = None
    if today is not None and first.date() != today:
        when += f" ngày {first:%d/%m}"
    return f"Mã giao dịch này đã được soi lúc {when}. {tail}"


def template_condition(
    evidence: EvidenceSet, verdict: Verdict | str, *, clean_image: bool = False
) -> str:
    """Condition of the verdict, used for both the explanation and the stop point.

    - RECEIVED: `no_txn` when the bill has no readable txn_id, otherwise `default`.
    - NOT_FOUND: `retake`, then `ledger_unavailable`, then `no_ledger`, then `clean_image`
      (forensics available and image score below its threshold), then `default`.
    - TAMPERED_SUSPECTED: `ledger_mismatch` when `ledger.status` = mismatch, otherwise `signals`,
      whatever the reader or ledger condition is.
    """
    v = _verdict(verdict)
    ledger = evidence.ledger.get("ledger", {}) if isinstance(evidence.ledger, dict) else {}
    status = ledger.get("status") if isinstance(ledger, dict) else None
    if v is Verdict.RECEIVED:
        return "default" if bill_has_txn_id(evidence) else "no_txn"
    if v is Verdict.TAMPERED_SUSPECTED:
        return "ledger_mismatch" if status == "mismatch" else "signals"
    if retake_condition(evidence):
        return "retake"
    if status == "unavailable":
        return "ledger_unavailable"
    if status == "no_ledger":
        return "no_ledger"
    if clean_image:
        return "clean_image"
    return "default"


def stop_point_for(evidence: EvidenceSet, verdict: Verdict | str) -> str:
    """Stop point of the evidence, from the same (verdict, condition) pair as the explanation."""
    return stop_point(verdict, template_condition(evidence, verdict))
