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

CONDITIONS = ("default", "no_ledger", "retake", "ledger_unavailable", "clean_image", "no_txn")

# English reference text of requirement 9.6 in the comment, Vietnamese text as the value.
_VERDICT_TEMPLATES = {
    # "The ledger shows this payment, and the amount and transaction code match."
    Verdict.RECEIVED: "Sổ ghi nhận khoản thanh toán này, số tiền và mã giao dịch khớp.",
    # "No matching payment is in the ledger yet, so the money has not been seen."
    Verdict.NOT_FOUND: SAFE_DEFAULT_EXPLANATION_VI,
    # "The amount or details on the image differ from the ledger, or the image shows signs of editing."
    Verdict.TAMPERED_SUSPECTED: (
        "Số tiền hoặc thông tin trên ảnh khác với sổ, hoặc ảnh có dấu hiệu bị sửa."
    ),
}
_CONDITION_TEMPLATES = {
    # "No ledger is linked, so the money could not be confirmed."
    "no_ledger": "Chưa liên kết sổ nên chưa xác nhận được tiền.",
    # "The amount or transaction code could not be read from the image."
    "retake": "Chưa đọc được số tiền hoặc mã giao dịch từ ảnh.",
    # "The ledger could not be read just now, so the payment could not be confirmed."
    "ledger_unavailable": "Chưa đọc được sổ lúc này nên chưa xác nhận được khoản thanh toán.",
}
# RECEIVED without a readable txn_id: the match rests on amount, time and sender with a single
# ledger candidate (Confirmed_Match, docs/DECISIONS.md), so the text must not mention the code.
_NO_TXN_RECEIVED = "Sổ ghi nhận khoản thanh toán này, số tiền, thời gian và người gửi khớp."
# NOT_FOUND with a clean image. "No matching payment is in the ledger yet. A clean image is not
# enough without a ledger entry." The Vietnamese text says an image alone is not enough, and does
# not call the image clean or unedited.
_CLEAN_IMAGE_NOT_FOUND = (
    "Chưa thấy khoản thanh toán khớp trong sổ. Chỉ có ảnh thì chưa đủ, cần có dòng ghi trong sổ."
)

_VERDICT_STOP_POINTS = {
    # "The ledger number is the amount you received."
    Verdict.RECEIVED: "Con số trong sổ là số tiền bạn đã nhận.",
    # "Not in the ledger yet means do not deliver yet."
    Verdict.NOT_FOUND: SAFE_DEFAULT_STOP_POINT_VI,
    # "Do not deliver. Compare the ledger amount with the amount on the image."
    Verdict.TAMPERED_SUSPECTED: "Đừng giao hàng. Hãy so số tiền trong sổ với số tiền trên ảnh.",
}
_CONDITION_STOP_POINTS = {
    # "Link a ledger or check your payment app before delivering."
    "no_ledger": "Hãy liên kết sổ hoặc kiểm tra ứng dụng thanh toán trước khi giao hàng.",
    # "Retake the photo so the amount and transaction code are readable."
    "retake": "Hãy chụp lại ảnh để thấy rõ số tiền và mã giao dịch.",
    # "Try again in a moment before delivering."
    "ledger_unavailable": "Hãy thử lại sau ít phút trước khi giao hàng.",
}


def _verdict(value: Verdict | str) -> Verdict:
    return value if isinstance(value, Verdict) else Verdict(value)


def explanation_template(verdict: Verdict | str, condition: str = "default") -> str:
    """Template for a verdict and a condition. `clean_image` applies to NOT_FOUND only and `no_txn`
    to RECEIVED only; any other verdict falls back to its default text."""
    if condition not in CONDITIONS:
        raise ValueError("unknown template condition")
    v = _verdict(verdict)
    if condition == "no_txn":
        return _NO_TXN_RECEIVED if v is Verdict.RECEIVED else _VERDICT_TEMPLATES[v]
    if condition in _CONDITION_TEMPLATES:
        return _CONDITION_TEMPLATES[condition]
    if condition == "clean_image" and v is Verdict.NOT_FOUND:
        return _CLEAN_IMAGE_NOT_FOUND
    return _VERDICT_TEMPLATES[v]


def stop_point(
    verdict: Verdict | str,
    *,
    retake: bool = False,
    ledger_unavailable: bool = False,
    no_ledger: bool = False,
) -> str:
    """Stop point with precedence: retake, then ledger unavailable, then no ledger, then the
    verdict default."""
    if retake:
        return _CONDITION_STOP_POINTS["retake"]
    if ledger_unavailable:
        return _CONDITION_STOP_POINTS["ledger_unavailable"]
    if no_ledger:
        return _CONDITION_STOP_POINTS["no_ledger"]
    return _VERDICT_STOP_POINTS[_verdict(verdict)]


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
    """Condition for the explanation, with the same precedence as the stop point. `clean_image`
    (NOT_FOUND, forensics available, image score below its threshold) is chosen last."""
    ledger = evidence.ledger.get("ledger", {}) if isinstance(evidence.ledger, dict) else {}
    status = ledger.get("status") if isinstance(ledger, dict) else None
    if _verdict(verdict) is Verdict.RECEIVED and not bill_has_txn_id(evidence):
        return "no_txn"
    if retake_condition(evidence):
        return "retake"
    if status == "unavailable":
        return "ledger_unavailable"
    if status == "no_ledger":
        return "no_ledger"
    if clean_image and _verdict(verdict) is Verdict.NOT_FOUND:
        return "clean_image"
    return "default"


def stop_point_for(evidence: EvidenceSet, verdict: Verdict | str) -> str:
    """Stop point chosen from the evidence with the documented precedence."""
    ledger = evidence.ledger.get("ledger", {}) if isinstance(evidence.ledger, dict) else {}
    status = ledger.get("status") if isinstance(ledger, dict) else None
    return stop_point(
        verdict,
        retake=retake_condition(evidence),
        ledger_unavailable=status == "unavailable",
        no_ledger=status == "no_ledger",
    )
