"""Layer 5: core types and constants of the fusion pipeline.

Frozen dataclasses and enums only, no I/O. Python 3.11 compatible (no PEP 695 syntax).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from soibill.forensics.types import FORENSICS_STATUSES


class Verdict(str, Enum):
    """The three verdicts. Severity: RECEIVED (0) < NOT_FOUND (1) < TAMPERED_SUSPECTED (2)."""

    RECEIVED = "RECEIVED"
    NOT_FOUND = "NOT_FOUND"
    TAMPERED_SUSPECTED = "TAMPERED_SUSPECTED"

    @property
    def severity(self) -> int:
        return VERDICT_SEVERITY[self.value]

    @property
    def verdict_vi(self) -> str:
        return VERDICT_VI[self.value]


# Fixed Vietnamese labels (glossary). Never computed.
VERDICT_VI = {
    "RECEIVED": "Đã nhận tiền",
    "NOT_FOUND": "Chưa thấy tiền, đừng giao hàng",
    "TAMPERED_SUSPECTED": "Ảnh có dấu hiệu chỉnh sửa",
}
VERDICT_SEVERITY = {"RECEIVED": 0, "NOT_FOUND": 1, "TAMPERED_SUSPECTED": 2}
VERDICTS = tuple(VERDICT_SEVERITY)

# No-ledger mode (`ledger.status` = `no_ledger`): there is no ledger to compare with, so a
# NOT_FOUND is shown as "not reconciled" instead of "money not seen" (docs/DECISIONS.md).
# The verdict and its Severity are unchanged; only the label differs.
VERDICT_VI_NO_LEDGER = {"NOT_FOUND": "Chưa đối chiếu được"}


def ledger_not_reconciled(ledger_status: str | None, reason: str | None = None) -> bool:
    """The ledger could not be compared with the bill: no ledger linked, ledger unavailable, or
    the ledger not consulted (`not_found` with reason INVALID_INPUT, flag LEDGER_NOT_CONSULTED)."""
    return ledger_status in ("no_ledger", "unavailable") or (
        ledger_status == "not_found" and reason == "INVALID_INPUT"
    )


def verdict_label(verdict: str, ledger_status: str | None, reason: str | None = None) -> str:
    """Fixed Vietnamese label for a verdict, given the ledger status and reason of the check.
    NOT_FOUND reads "Chưa đối chiếu được" whenever the ledger could not be compared (review
    30/11); the verdict and its Severity are unchanged."""
    if verdict in VERDICT_VI_NO_LEDGER and ledger_not_reconciled(ledger_status, reason):
        return VERDICT_VI_NO_LEDGER[verdict]
    return VERDICT_VI[verdict]


class Regime(str, Enum):
    LINKED = "linked"
    NO_LEDGER = "no_ledger"


class ForensicsState(str, Enum):
    PENDING = "PENDING"
    DONE = "DONE"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


FORENSICS_STATES = tuple(s.value for s in ForensicsState)

# Layer_Status values. `SKIPPED_NOT_DEPLOYED` means layer 4 is not deployed, so the image was
# not checked; it is neutral and not an accusation.
LAYER_OK = "OK"
LAYER_TIMEOUT = "TIMEOUT"
LAYER_ERROR = "ERROR"
LAYER_PENDING = "PENDING"
LAYER_SKIPPED_NO_SELLER = "SKIPPED_NO_SELLER"
LAYER_SKIPPED_CONFIRMED_MATCH = "SKIPPED_CONFIRMED_MATCH"
LAYER_SKIPPED_NOT_DEPLOYED = "SKIPPED_NOT_DEPLOYED"

LAYER_NAMES = ("reader", "ledger", "consistency", "forensics")
_COMMON = (LAYER_OK, LAYER_TIMEOUT, LAYER_ERROR)
ALLOWED_LAYER_STATUS = {
    "reader": _COMMON,
    "ledger": (*_COMMON, LAYER_SKIPPED_NO_SELLER),
    "consistency": _COMMON,
    "forensics": (
        *_COMMON,
        LAYER_PENDING,
        LAYER_SKIPPED_CONFIRMED_MATCH,
        LAYER_SKIPPED_NOT_DEPLOYED,
    ),
}
# Every SKIPPED_* status of `soibill.forensics.types.FORENSICS_STATUSES` must also be an allowed
# `layer_status.forensics` value; a test checks that the two sets stay in step.
FORENSICS_RESULT_STATUSES = FORENSICS_STATUSES


@dataclass(frozen=True)
class LayerStatus:
    reader: str = LAYER_OK
    ledger: str = LAYER_OK
    consistency: str = LAYER_OK
    forensics: str = LAYER_PENDING

    def __post_init__(self) -> None:
        for name in LAYER_NAMES:
            if getattr(self, name) not in ALLOWED_LAYER_STATUS[name]:
                raise ValueError(f"layer_status.{name} has a value outside the allowed set")

    def to_dict(self) -> dict:
        return {name: getattr(self, name) for name in LAYER_NAMES}


@dataclass(frozen=True)
class ThresholdEntry:
    risk_threshold: float
    medium_threshold: float

    def __post_init__(self) -> None:
        for value in (self.risk_threshold, self.medium_threshold):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("thresholds must be numbers")
            if value != value or not 0.0 <= value <= 1.0:
                raise ValueError("thresholds must be in 0.0 to 1.0")
        if self.medium_threshold > self.risk_threshold:
            raise ValueError("medium_threshold must not exceed risk_threshold")


@dataclass(frozen=True)
class EvidenceSet:
    """Input of Fusion_Service. The four layer results are plain JSON dicts of the layer
    interfaces; `layer_status` records how each one was obtained."""

    bill_reading: dict
    ledger: dict
    consistency: dict
    forensics: dict
    request_time: str
    layer_status: LayerStatus = field(default_factory=LayerStatus)
    ledger_linked: bool = True


@dataclass(frozen=True)
class DecisionOutcome:
    verdict: Verdict
    risk_level: str
    flags: frozenset[str] = frozenset()


# Neutral display text for a forensics status that carries no finding about the image.
FORENSICS_NOT_CHECKED_VI = "Chưa kiểm tra ảnh"
FORENSICS_STATUS_LABEL_VI = {"SKIPPED_NOT_DEPLOYED": FORENSICS_NOT_CHECKED_VI}

# Flags (upper-case codes).
FLAG_RETAKE_PHOTO = "RETAKE_PHOTO"
FLAG_NO_LEDGER_REDUCED_CONFIDENCE = "NO_LEDGER_REDUCED_CONFIDENCE"
FLAG_LEDGER_AMBIGUOUS = "LEDGER_AMBIGUOUS"
FLAG_LEDGER_UNAVAILABLE = "LEDGER_UNAVAILABLE"
FLAG_LEDGER_NOT_CONSULTED = "LEDGER_NOT_CONSULTED"
FLAG_LEDGER_MATCH_INCOMPLETE = "LEDGER_MATCH_INCOMPLETE"
FLAG_TXN_ID_NOT_COMPARED = "TXN_ID_NOT_COMPARED"
FLAG_FORENSICS_PENDING = "FORENSICS_PENDING"
FLAG_FORENSICS_UNAVAILABLE = "FORENSICS_UNAVAILABLE"
FLAG_IMAGE_SIGNALS_DISAGREE = "IMAGE_SIGNALS_DISAGREE"
FLAG_CONSISTENCY_VIOLATIONS_PRESENT = "CONSISTENCY_VIOLATIONS_PRESENT"
FLAG_EVIDENCE_OUT_OF_RANGE = "EVIDENCE_OUT_OF_RANGE"
FLAG_RISK_INVALID = "RISK_INVALID"
FLAG_FUSION_MODEL_UNAVAILABLE = "FUSION_MODEL_UNAVAILABLE"
FLAG_FUSION_ERROR = "FUSION_ERROR"
FLAG_EXPLANATION_REJECTED = "EXPLANATION_REJECTED"
FLAG_NOT_STORED = "NOT_STORED"
FLAG_VERDICT_KEPT_AFTER_FORENSICS = "VERDICT_KEPT_AFTER_FORENSICS"
# The same transaction code already matched the ledger in an earlier check (docs/DECISIONS.md).
# The Orchestrator detects it; fusion only records the flag and does not change the verdict.
FLAG_TXN_ALREADY_CHECKED = "TXN_ALREADY_CHECKED"

# API error codes.
ERROR_UNAUTHORIZED = "UNAUTHORIZED"
ERROR_OFFICER_UNAUTHORIZED = "OFFICER_UNAUTHORIZED"
ERROR_INVALID_REQUEST = "INVALID_REQUEST"
ERROR_UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
ERROR_IMAGE_TOO_LARGE = "IMAGE_TOO_LARGE"
ERROR_IMAGE_UNREADABLE = "IMAGE_UNREADABLE"
ERROR_RATE_LIMITED = "RATE_LIMITED"
ERROR_DAILY_CAPACITY = "DAILY_CAPACITY"
# The lifetime cap of a pool is reached; it never resets (docs/DECISIONS.md).
ERROR_LIFETIME_CAPACITY = "LIFETIME_CAPACITY"
# The daily cap of presigned uploads of a pool is reached (POST /uploads, review 29/11).
ERROR_UPLOAD_CAPACITY = "UPLOAD_CAPACITY"
ERROR_CHECK_NOT_FOUND = "CHECK_NOT_FOUND"
ERROR_DECISION_REQUIRED = "DECISION_REQUIRED"
ERROR_SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
ERROR_INTERNAL_ERROR = "INTERNAL_ERROR"
