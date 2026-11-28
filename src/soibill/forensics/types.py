"""Layer 4: fixed value sets shared by the forensics modules.

Plain tuples of strings, like the ledger layer. No I/O. Python 3.11 compatible.
"""
from __future__ import annotations

# Threshold domains (keys of thresholds.json).
DOMAINS = ("soibill_vn_synthetic", "real_phone_screenshot", "document_scan")

# Result statuses. SKIPPED_NOT_DEPLOYED means the forensics Lambda is not deployed, so the
# image was never checked. It is neutral: it says nothing about the image itself.
FORENSICS_STATUSES = (
    "OK",
    "PARTIAL",
    "NO_KEY_FIELDS",
    "INVALID_INPUT",
    "MODEL_UNAVAILABLE",
    "SKIPPED_NOT_DEPLOYED",
)

# The five scored fields, in the fixed order of the result `fields` list.
SCORED_FIELDS = (
    "amount_vnd",
    "datetime",
    "txn_id",
    "receiver_name",
    "receiver_account_last4",
)

# Key field groups; this order is also the tie-break order for `image_key_field`.
KEY_FIELD_GROUPS = ("amount_vnd", "datetime", "txn_id", "receiver")

# Per-field flags.
FIELD_BBOX_MISSING = "FIELD_BBOX_MISSING"
FIELD_BBOX_OUT_OF_IMAGE = "FIELD_BBOX_OUT_OF_IMAGE"
HEATMAP_NOT_STORED = "HEATMAP_NOT_STORED"

# Causes reported with MODEL_UNAVAILABLE.
LOAD_ERROR = "LOAD_ERROR"
RUNTIME_ERROR = "RUNTIME_ERROR"
INVALID_OUTPUT = "INVALID_OUTPUT"
TIMEOUT = "TIMEOUT"
THRESHOLDS_UNAVAILABLE = "THRESHOLDS_UNAVAILABLE"
UNAVAILABLE_CAUSES = (
    LOAD_ERROR,
    RUNTIME_ERROR,
    INVALID_OUTPUT,
    TIMEOUT,
    THRESHOLDS_UNAVAILABLE,
)
