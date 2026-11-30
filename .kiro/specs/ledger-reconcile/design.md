# Design Document

## Revision 2026-11-27b: sandbox account constraints (overrides any conflicting text below)

Confirmed by the organizers' FAQ and by `scripts/aws-role-probe.sh` on 2026-11-27 in account <ACCOUNT_ID>, us-east-1:
- Only Amazon Nova models are usable (no Claude, no Marketplace). Reader: `us.amazon.nova-lite-v1:0` (Nova 2 Lite `us.amazon.nova-2-lite-v1:0` is compared on Regression_Set_20). Explainer: `us.amazon.nova-micro-v1:0`. Both are called through the Bedrock Converse API, so request and response handling are unchanged.
- No IAM role can be created. Every Lambda uses `hackathon-bedrock-lambda` (no permissions boundary; its inline policy `HackathonBedrockAccess` covers Bedrock and logs). The template grants S3, DynamoDB and Lambda invocation through resource-based policies (bucket policy, `ResourcePolicy` on each table, `AWS::Lambda::Permission`). The probe verified S3 put/get/presigned GET/delete, 404 on a missing key, DynamoDB put/get/update/query/delete, synchronous and asynchronous Lambda invocation, and Nova Lite and Nova Micro calls. All `Condition: CreateRoles` roles are removed; `ExecutionRoleArn` is required.
- Log groups use the default name `/aws/lambda/<function name>` with 7-day retention.
- Lambda memory is capped at 3,008 MB (2 vCPU); 6,144 and 10,240 MB are rejected.
- No access keys: build and deploy from AWS CloudShell (SAM CLI 1.166, Docker 25, about 9.6 GB free disk, 3.7 GB RAM, 2 vCPU).
- No AWS Budgets resource (Billing blocked; the account freezes at 20 USD). Spend is estimated from logs. All resources are deleted on 15/12/2026.

## Revision 2026-11-27 (overrides any conflicting text below)

- Region `us-east-1`, read from `AWS_REGION`.
- The Ledger_Handler and Consistency_Handler roles stay least-privilege as stated below. WHERE the stack parameter `ExecutionRoleArn` is set, both functions use that role and the template creates no IAM resource (fusion-and-ui Requirement 16.11).
- Layers 2 and 3 now run in parallel without layer 4 in the first phase of `POST /check`; their interfaces and deadlines are unchanged.

## Overview

This spec covers layer 2 (Ledger_Reconciler) and layer 3 (Consistency_Checker) of SoiBill. Both layers are pure Python, code-only decision logic that consumes the `BillReading` produced by layer 1 (bill-reader) and run in parallel with layer 4 (forensics-service). Neither layer calls Bedrock or any model endpoint, and neither layer concludes RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED — that decision belongs entirely to layer 5 (fusion-and-ui), which applies the product's hard rules on top of `ReconcileResult` and `ConsistencyResult`.

- **Ledger_Reconciler** answers "does a transaction matching this bill exist in the seller's ledger, and does every field agree?" by querying the `Ledger_Table` (DynamoDB, TTL 7 days) with an exact lookup on `txn_id` and a fuzzy fallback on amount/time/sender/receiver.
- **Consistency_Checker** answers "does the bill's content and layout match the reference template of the brand it claims to be?" by running eleven deterministic rules against a `Brand_Template`. It makes no network or storage call at all.

Both layers are designed around the same failure-containment principle as bill-reader: every input, valid or not, and every internal failure (DynamoDB error, missing template, bad environment variable) resolves to a **structurally valid** result object with an explicit status/reason — never an exception out of the Lambda handler, and never a guessed `match`.

Code layout (per `tech.md`):

- `src/soibill/ledger/ledger_client.py` — Ledger_Client (DynamoDB I/O, retry, Linked_Ledger / Exact_Lookup / Fuzzy_Lookup queries)
- `src/soibill/ledger/matcher.py` — Matcher (pure comparison logic: normalization, candidate filtering, Ledger_Check decisions)
- `src/soibill/consistency/rules.py` — Rule_Engine (evaluates the eleven Rule_Id values, builds ConsistencyResult)
- `src/soibill/consistency/validators.py` — Validators (pure per-rule predicate functions used by Rule_Engine)
- `src/soibill/consistency/templates/` — the three Brand_Template files (`vi_mau.yaml`, `ngan_hang_sen.yaml`, `ngan_hang_lua.yaml`)
- `src/soibill/utils/logger.py` — shared Log_Masker (from bill-reader spec), reused unchanged here
- `src/soibill/config.py` — shared config module; adds `LEDGER_FUZZY_WINDOW_S`, `LEDGER_TXN_TIME_TOLERANCE_S`, `LAYOUT_DISTANCE_LIMIT`
- `aws/lambda/handler_ledger.py` — Ledger_Handler (Lambda entry point, orchestration only)
- `aws/lambda/handler_consistency.py` — Consistency_Handler (Lambda entry point, orchestration only)
- `aws/template.yaml` — SAM: adds the `Ledger_Table` resource, the two Lambda functions and their scoped IAM roles
- `data/soibill-vn/ledger-mock/ledger.json` — the mock ledger loaded into `Ledger_Table` for demo/evaluation

## Architecture

### Request flow — Ledger_Reconciler

```mermaid
sequenceDiagram
    participant Orchestrator
    participant Handler as Ledger_Handler
    participant Client as Ledger_Client
    participant Table as Ledger_Table (DynamoDB)
    participant Matcher

    Orchestrator->>Handler: BillReading + seller_id + request_time
    alt invalid BillReading or seller_id
        Handler-->>Orchestrator: ReconcileResult (not_found / INVALID_INPUT)
    else env vars missing
        Handler-->>Orchestrator: ReconcileResult (unavailable / LEDGER_ERROR)
    else valid input
        Handler->>Client: exact_lookup(seller_id, normalized txn_id) [if txn_id READ]
        Client->>Table: GetItem (+1 retry on error/200ms timeout)
        Table-->>Client: item or not-found or error
        alt DynamoDB error after retry, or total elapsed >= 500ms
            Client-->>Handler: unavailable
            Handler-->>Orchestrator: ReconcileResult (unavailable / LEDGER_ERROR)
        else exact hit
            Client-->>Handler: Ledger_Entry
            Handler->>Matcher: compare_fields(BillReading, entry)
            Matcher-->>Handler: field comparisons, status (match/mismatch)
            Handler-->>Orchestrator: ReconcileResult
        else exact miss or txn_id UNREADABLE
            Handler->>Client: query_seller(seller_id) [Linked_Ledger + Fuzzy_Lookup candidates]
            Client->>Table: Query by seller_id (+1 retry)
            Table-->>Client: items or error
            Client-->>Handler: non-expired entries (reused for both checks)
            Handler->>Matcher: select_candidates(BillReading, entries)
            Matcher-->>Handler: 0, 1, or 2+ candidates
            Handler-->>Orchestrator: ReconcileResult (not_found / no_ledger / match / mismatch / ambiguous)
        end
    end
```

### Request flow — Consistency_Checker

```mermaid
sequenceDiagram
    participant Orchestrator
    participant Handler as Consistency_Handler
    participant Detector as Brand_Detector
    participant Engine as Rule_Engine
    participant Templates as Brand_Template files

    Orchestrator->>Handler: BillReading + request_time + optional expected_receiver/font_features
    alt invalid BillReading
        Handler-->>Orchestrator: ConsistencyResult (all rules INVALID_INPUT)
    else valid input
        Handler->>Detector: detect(app_name field)
        Detector-->>Handler: Brand or UNKNOWN
        Handler->>Engine: evaluate(BillReading, brand, request_time, expected_receiver, font_features)
        Engine->>Templates: load (cached per execution environment)
        Templates-->>Engine: Brand_Template or missing/invalid
        Engine-->>Handler: 11 Rule_Result + violations + layout_distance
        Handler-->>Orchestrator: ConsistencyResult
    end
```

### Process boundaries and ownership

- **Ledger_Handler** (`aws/lambda/handler_ledger.py`): env var check, request validation, elapsed-time budget tracking (500 ms), exception containment, assembly of `ReconcileResult` from `Ledger_Client`/`Matcher` outputs. No DynamoDB or comparison logic lives here.
- **Ledger_Client** (`ledger/ledger_client.py`): all DynamoDB I/O — `GetItem` for Exact_Lookup, `Query` for Linked_Ledger/Fuzzy_Lookup (one `Query` call serves both, per Requirement 6.2 and 14.3), retry-once-at-200ms policy, per-entry attribute validation and discard, error-class-only logging. Owns no comparison logic.
- **Matcher** (`ledger/matcher.py`): pure functions — Txn_Id_Normalizer, Name_Normalizer, Name_Compatible, per-field comparison, candidate filtering/selection, Matched_On/Mismatched_Fields derivation. No I/O, no logging, no exceptions escape (returns deterministic results for any well-typed input).
- **Consistency_Handler** (`aws/lambda/handler_consistency.py`): request validation, optional-field sanitization (`expected_receiver`/`font_features` must be JSON objects or are ignored), exception containment, assembly of `ConsistencyResult`. No rule logic.
- **Brand_Detector** (`consistency/rules.py` or a small `brand_detector.py` helper used by `rules.py`): maps a normalized `app_name` to a Brand or `UNKNOWN`, by whole-word matching against the three normalized brand names.
- **Rule_Engine** (`consistency/rules.py`): evaluates all eleven `Rule_Id` values in fixed order, loads/caches `Brand_Template` files, computes `Layout_Distance`, builds the `violations`/`violation_count` summary. Delegates each rule's predicate to `Validators`.
- **Validators** (`consistency/validators.py`): pure predicate functions — one per rule family (format matching, date decoding, time comparison, layout distance, footer-zone membership, font-ratio comparison). No I/O.

### Why this split

Both layers follow the same "thin handler, pure core, isolated I/O" shape as bill-reader. `Matcher` and `Validators` contain 100% of the business logic and are fully testable with Hypothesis without touching AWS; `Ledger_Client` is the only component that talks to DynamoDB and is the only place that needs mocking for integration tests; `Ledger_Handler`/`Consistency_Handler` only sequence calls and translate failures into the fixed result shapes of Requirement 8 and Requirement 12. This mirrors Requirement 13.2 directly: scanning imports in these packages for a model-endpoint client must return zero results, which is trivial to verify when only `Ledger_Client` imports `boto3` and nothing imports a Bedrock client.

Running both lookups (Exact_Lookup then, on miss, a single combined Linked_Ledger/Fuzzy_Lookup `Query`) from one `Query` call — rather than one call for "does this seller have a ledger" and a second for "find fuzzy candidates" — is what keeps the DynamoDB call budget at 2 calls per request (Requirement 14.3) while still letting `no_ledger` be decided from a real, successful query result (Requirement 6.5), never inferred from the BillReading.

## Components and Interfaces

### `Ledger_Client` (`ledger/ledger_client.py`)

```python
@dataclass(frozen=True)
class LedgerEntry:
    seller_id: str
    txn_id: str
    amount_vnd: int
    datetime: str              # ISO 8601 with offset
    sender_name: str
    receiver_account_last4: str  # exactly 4 digits
    brand: str                   # vi_mau | ngan_hang_sen | ngan_hang_lua
    expires_at: int               # unix seconds

class LedgerClientError(Enum):
    DYNAMODB_UNAVAILABLE = "DYNAMODB_UNAVAILABLE"   # error after retry, or 500ms budget exceeded
    ENTRY_INVALID = "ENTRY_INVALID"                  # a read item failed attribute validation

def exact_lookup(seller_id: str, normalized_txn_id: str, now: datetime, *, budget_ms: Budget) \
        -> LedgerEntry | None | LedgerClientError: ...

def query_seller(seller_id: str, now: datetime, *, budget_ms: Budget) \
        -> list[LedgerEntry] | LedgerClientError: ...
    # one Query call; filters out Expired_Entry items (expires_at <= now) and
    # discards structurally invalid items (logs txn_id hash only), per entry

def _get_item_with_retry(key: dict, *, budget_ms: Budget) -> dict | None | LedgerClientError: ...
def _query_with_retry(seller_id: str, *, budget_ms: Budget) -> list[dict] | LedgerClientError: ...
def _validate_entry(item: dict) -> LedgerEntry | None: ...   # None => discard, log txn_id hash
def _hash_txn_id(txn_id: str) -> str: ...                     # one-way hash for logging only
```

`Budget` is a small helper (`start_ms`, `limit_ms=500`) shared across both calls of one request, so the second call can see how much of the 500 ms window remains and skip itself if the window is already exhausted (Requirement 7.2). Each individual DynamoDB call gets its own 200 ms sub-timeout with exactly one retry (Requirement 7.1); the retry still counts against the shared 500 ms budget and the 4-call cap (Requirement 14.3).

`query_seller` is the single `Query` whose result is reused for both the Linked_Ledger check (Requirement 6.2) and Fuzzy_Lookup candidate selection (Requirement 5.1–5.2) — `Ledger_Handler` never issues a second `Query` for the same request.

### `Matcher` (`ledger/matcher.py`)

```python
COMPARED_FIELDS = ("txn_id", "amount_vnd", "datetime", "sender_name", "receiver_account_last4")

@dataclass(frozen=True)
class FieldComparison:
    name: str
    value: str | None
    line_id: int | None
    bbox: list[float] | None
    ledger_value: str | None
    ledger_check: Literal["match", "mismatch", "not_compared"]

def normalize_txn_id(s: str) -> str: ...     # Txn_Id_Normalizer: strip whitespace, upper-case
def normalize_name(s: str) -> str: ...        # Name_Normalizer: NFC -> đ/Đ -> NFD strip marks -> upper -> keep L*/Nd/space -> collapse ws
def names_compatible(a: str, b: str) -> bool: ...   # word-count equal, each pair is mutual prefix

def compare_amount(bill_value: str | None, ledger_amount: int) -> Literal["match", "mismatch", "not_compared"]: ...
def compare_datetime(bill_value: str | None, ledger_dt: str, tolerance_s: int) -> Literal["match", "mismatch", "not_compared"]: ...
def compare_sender_name(bill_value: str | None, ledger_name: str) -> Literal["match", "mismatch", "not_compared"]: ...
def compare_last4(bill_value: str | None, ledger_last4: str) -> Literal["match", "mismatch", "not_compared"]: ...

def build_field_comparisons(bill_fields: dict, entry: LedgerEntry | None) -> list[FieldComparison]: ...
def select_fuzzy_candidates(bill_fields: dict, entries: list[LedgerEntry], window_s: int) -> list[LedgerEntry]: ...
def matched_on(comparisons: list[FieldComparison]) -> list[str]: ...
def mismatched_fields(comparisons: list[FieldComparison]) -> list[str]: ...
def decide_status(txn_id_status: Literal["read", "unreadable"], exact_hit: LedgerEntry | None,
                   candidates: list[LedgerEntry], linked_ledger: bool,
                   insufficient_fields: bool, comparisons: list[FieldComparison]) \
        -> tuple[Ledger_Status, Reconcile_Reason]: ...
```

`decide_status` is the single decision function that encodes the branching of Requirements 4, 5 and 6 (`match` / `mismatch` / `not_found` / `no_ledger` / `ambiguous`) as a pure function of its inputs, so it is the natural unit for property-based testing: every branch in Requirements 4.8–4.11, 5.6–5.8, 6.1–6.3 is a distinct return value of this function, decided only from facts already gathered by `Ledger_Client` and `build_field_comparisons`/`select_fuzzy_candidates` — never from a new I/O call.

`select_fuzzy_candidates` applies the amount filter (exact integer equality) and time filter (`|Δt| <= window_s`, boundary included) unconditionally, then the `sender_name` filter only when the bill's normalized sender name is non-empty, and the `receiver_account_last4` filter only when that field is READ (Requirement 5.3–5.5).

### `Brand_Detector` and `Rule_Engine` (`consistency/rules.py`)

```python
BRAND_NAMES = {"vi_mau": "VI MAU", "ngan_hang_sen": "NGAN HANG SEN", "ngan_hang_lua": "NGAN HANG LUA"}
RULE_IDS = (
    "brand_known", "txn_id_format", "txn_id_date_matches_datetime", "status_text_expected",
    "status_bar_time_after_txn_time", "amount_format", "datetime_plausible",
    "receiver_consistency", "layout_distance_within_limit", "footer_odd_lines", "font_anomaly",
)

@dataclass(frozen=True)
class RuleResult:
    rule: str
    passed: bool | None
    applicable: bool
    detail: str

def detect_brand(app_name_field: VerifiedField) -> str: ...   # one of BRAND_NAMES keys or "UNKNOWN"

def evaluate(bill: dict, *, request_time: datetime,
             expected_receiver: dict | None, font_features: dict | None) \
        -> dict: ...   # returns the full ConsistencyResult dict

def _load_template(brand: str) -> BrandTemplate | None: ...   # cached per execution environment
def _find_status_bar_time(ocr_lines: list[dict], image_height: float) -> str | None: ...
def _compute_layout_distance(bill_fields: dict, template: BrandTemplate, image_size: dict) -> float | None: ...
def _find_odd_lines(ocr_lines: list[dict], template: BrandTemplate, image_size: dict) -> list[int]: ...
```

### `Validators` (`consistency/validators.py`)

```python
@dataclass(frozen=True)
class BrandTemplate:
    txn_id_pattern: re.Pattern
    txn_id_date_extractor: Callable[[str], date | None]
    status_text_phrases: list[str]          # normalized
    amount_thousands_sep: str
    amount_currency_suffix: str
    anchors: dict[str, tuple[float, float]]  # Field_Key -> normalized (x, y) center
    zones: list[tuple[float, float, float, float]]  # normalized boxes for footer_odd_lines
    footer_top: float
    footer_line_patterns: list[re.Pattern]
    font_expected_ratio: dict[str, float]
    font_tolerance: float

def txn_id_matches(normalized_txn_id: str, template: BrandTemplate) -> bool: ...
def decode_txn_id_date(normalized_txn_id: str, template: BrandTemplate) -> date | None: ...
def amount_matches_display_style(amount_value: str, ocr_text: str, template: BrandTemplate) -> bool: ...
def is_plausible_datetime(value: str, request_time: datetime) -> bool: ...
def layout_distance(field_centers: dict[str, tuple[float, float]], anchors: dict[str, tuple[float, float]]) -> float: ...
def is_in_any_zone(point: tuple[float, float], zones: list[tuple]) -> bool: ...
def font_ratio_within_tolerance(ratio: float, expected: float, tolerance: float) -> bool: ...
```

`layout_distance` is a pure geometric function (mean clipped Euclidean distance over the READ fields with an anchor) and is the direct target of Property 9 and Property 10 below (zero-distance invariant, scale invariance).

### `Ledger_Handler` (`aws/lambda/handler_ledger.py`)

```python
def handler(event, context) -> dict: ...

def _check_required_env() -> list[str]: ...          # LEDGER_TABLE, AWS_REGION
def _validate_request(body: dict) -> ValidationError | ValidatedRequest: ...
def _build_result(status: str, reason: str, *, comparisons=None, txn_id=None,
                   candidates_count=0, detail="", timings_ms=None) -> dict: ...
```

### `Consistency_Handler` (`aws/lambda/handler_consistency.py`)

```python
def handler(event, context) -> dict: ...

def _validate_request(body: dict) -> ValidationError | ValidatedRequest: ...
def _sanitize_optional_object(value) -> dict | None: ...   # non-dict -> None, per criterion 1.10
def _build_invalid_result(prefix: str) -> dict: ...          # all 11 rules applicable=false, detail prefix
```

Both handlers are a straight-line try/except sequence per stage, mirroring `Reader_Handler`'s shape: validate request -> check env (Ledger_Handler only) -> call the pure core -> catch-all exception guard that still returns a structurally valid result (Requirement 1.8).

## Data Models

### `ReconcileResult` (JSON, the Requirement 8 interface)

```json
{
  "ledger": {
    "status": "mismatch",
    "reason": "NONE",
    "txn_id": "VM26112900417",
    "matched_on": ["txn_id", "datetime", "sender_name", "receiver_account_last4"],
    "mismatched_fields": ["amount_vnd"],
    "candidates_count": 0,
    "detail": "Amount on the bill does not match the linked ledger."
  },
  "fields": [
    {"name": "txn_id", "value": "VM26112900417", "line_id": 8, "bbox": [10, 180, 140, 200], "ledger_value": "VM26112900417", "ledger_check": "match"},
    {"name": "amount_vnd", "value": "500000", "line_id": 5, "bbox": [10, 90, 150, 110], "ledger_value": "50000", "ledger_check": "mismatch"},
    {"name": "datetime", "value": "2024-05-01T10:30:00+07:00", "line_id": 1, "bbox": [10, 10, 180, 30], "ledger_value": "2024-05-01T10:28:12+07:00", "ledger_check": "match"},
    {"name": "sender_name", "value": null, "line_id": null, "bbox": null, "ledger_value": "NGUYEN VAN A", "ledger_check": "not_compared"},
    {"name": "receiver_account_last4", "value": "6789", "line_id": 7, "bbox": [10, 150, 100, 170], "ledger_value": "6789", "ledger_check": "match"}
  ],
  "timings_ms": {"lookup": 42, "match": 1, "total": 48}
}
```

Notes tying this to Requirement 8:

- Exactly three top-level keys: `ledger`, `fields`, `timings_ms` (8.1).
- `fields` always has exactly 5 entries, in the fixed order `txn_id`, `amount_vnd`, `datetime`, `sender_name`, `receiver_account_last4` (8.3), independent of `ledger.status`.
- `ledger_value` is non-null for every `FieldComparison` whenever a `LedgerEntry` was selected (Exact_Lookup hit or a single Fuzzy_Lookup candidate), even for fields whose `ledger_check` is `not_compared` (8.7) — `build_field_comparisons` always copies all five values from the selected entry first, then overwrites `value`/`ledger_check` per field based on BillReading readability.
- `txn_id` at the top of `ledger` is the `txn_id` of the single selected entry, or `null` when none was selected uniquely (ambiguous, not_found, no_ledger, unavailable) — distinct from `fields[0].ledger_value`, which follows the same rule.
- `candidates_count` is 0 for an Exact_Lookup-only decision, 1 for a single Fuzzy_Lookup candidate, and >=2 only for `ambiguous`, capped at 10 (8.13).
- No key or string value contains RECEIVED/NOT_FOUND/TAMPERED_SUSPECTED or a run of 5+ digits outside the `txn_id`/`amount_vnd`/`datetime` value/ledger_value exception (8.9, 16.18).
- JSON round-trip is a property obligation on the serializer, preserving the `fields` list's order and types (8.12).

### `ConsistencyResult` (JSON, the Requirement 12 interface)

```json
{
  "brand": "vi_mau",
  "rules": [
    {"rule": "brand_known", "passed": true, "applicable": true, "detail": "Brand detected as vi_mau."},
    {"rule": "txn_id_format", "passed": true, "applicable": true, "detail": "txn_id matches the vi_mau pattern."},
    {"rule": "txn_id_date_matches_datetime", "passed": true, "applicable": true, "detail": "Decoded date matches datetime."},
    {"rule": "status_text_expected", "passed": false, "applicable": true, "detail": "status_text not among accepted phrases."},
    {"rule": "status_bar_time_after_txn_time", "passed": null, "applicable": false, "detail": "No status bar time found."},
    {"rule": "amount_format", "passed": true, "applicable": true, "detail": "Amount matches expected display style."},
    {"rule": "datetime_plausible", "passed": true, "applicable": true, "detail": "datetime is a plausible calendar value."},
    {"rule": "receiver_consistency", "passed": null, "applicable": false, "detail": "No expected_receiver supplied."},
    {"rule": "layout_distance_within_limit", "passed": true, "applicable": true, "detail": "layout_distance within limit."},
    {"rule": "footer_odd_lines", "passed": true, "applicable": true, "detail": "No odd footer lines found."},
    {"rule": "font_anomaly", "passed": null, "applicable": false, "detail": "No font_features supplied."}
  ],
  "violations": ["status_text_expected"],
  "violation_count": 1,
  "layout_distance": 0.012,
  "timings_ms": {"rules": 4, "total": 5}
}
```

Notes tying this to Requirement 12:

- Exactly six top-level keys, `rules` always has 11 entries in the fixed `Rule_Id` order (12.1, 12.3).
- `applicable = false` implies `passed = null`; `applicable = true` implies `passed` is boolean (12.3) — enforced structurally by `RuleResult` construction helpers in `rules.py`, not by post-hoc validation.
- `violations`/`violation_count` are derived, never independently set, from the `rules` list (12.4) — `violation_count == len(violations) == count(r.applicable and r.passed is False for r in rules)`.
- `layout_distance` is `None` unless the Brand is known and at least 3 READ fields have a template anchor (Requirement 11.1–11.2).

### Internal types (not serialized directly, map onto the two result objects)

| Type | Fields | Produced by | Consumed by |
|---|---|---|---|
| `LedgerEntry` | `seller_id, txn_id, amount_vnd, datetime, sender_name, receiver_account_last4, brand, expires_at` | `Ledger_Client` | `Matcher` |
| `FieldComparison` | `name, value, line_id, bbox, ledger_value, ledger_check` | `Matcher` | output `fields[*]` |
| `BrandTemplate` | `txn_id_pattern, status_text_phrases, amount_*, anchors, zones, footer_*, font_*` | `Rule_Engine._load_template` | `Validators` |
| `RuleResult` | `rule, passed, applicable, detail` | `Rule_Engine` / `Validators` | output `rules[*]` |

### Configuration (`src/soibill/config.py`)

Adds to the existing module: `LEDGER_TABLE`, `LEDGER_FUZZY_WINDOW_S` (default 1800), `LEDGER_TXN_TIME_TOLERANCE_S` (default 300), `LAYOUT_DISTANCE_LIMIT` (locked on the validation split per Requirement 11.4, stored alongside the value in `data/metrics/evaluation-results.json`). `_check_required_env` in `handler_ledger.py` validates `LEDGER_TABLE` and `AWS_REGION` are present and non-empty (Requirement 2.4), logging only the missing variable names.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: No match without a genuine ledger transaction

For all ledgers (0 to 200 `LedgerEntry` items) and all `BillReading` objects in which no non-expired entry's normalized `txn_id` matches and no entry satisfies the Fuzzy_Lookup candidate conditions, `decide_status` never returns `match`.

**Validates: Requirements 16.1, 6.1**

### Property 2: Amount change is always caught

For all non-expired `LedgerEntry` items `e` of the requesting seller and all `BillReading` objects with a READ `txn_id` whose normalized value equals `e.txn_id` and a READ `amount_vnd` whose integer value differs from `e.amount_vnd`, the result is `status = mismatch` with `amount_vnd` in `mismatched_fields`, regardless of every other field's comparison outcome.

**Validates: Requirements 16.2, 4.10**

### Property 3: Full agreement yields match with complete Matched_On

For all non-expired `LedgerEntry` items `e` and all `BillReading` objects whose `txn_id`, `amount_vnd`, `datetime`, `sender_name` and `receiver_account_last4` are all READ and equal to (or, for `sender_name`, Name_Compatible with) those of `e`, the result is `status = match`, `reason = NONE`, and `matched_on` contains all five Compared_Field names in the fixed order.

**Validates: Requirements 16.3, 4.8**

### Property 4: Expired entries never participate

For all ledgers and all `Expired_Entry` items added to them (`expires_at <= request_time`), the `ReconcileResult` (excluding `timings_ms`) is identical to the result computed on the ledger without those items, including `no_ledger` when only expired items remain for the seller.

**Validates: Requirements 16.4, 3.1, 6.5**

### Property 5: DynamoDB failures never produce a false match

For all `BillReading` objects, all ledgers and all error injections into the DynamoDB mock (throttling, service error, access denied, network error, no response within 200 ms), `decide_status` never returns `match` unless a non-expired entry was read successfully in the same request; when every call fails, the result is `status = unavailable`, `reason = LEDGER_ERROR`, never `not_found` or `no_ledger`.

**Validates: Requirements 16.5, 7.2, 7.3, 7.5**

### Property 6: Normalizers are idempotent

For all strings `s` of 0 to 200 Unicode characters, `normalize_txn_id(normalize_txn_id(s)) == normalize_txn_id(s)` and `normalize_name(normalize_name(s)) == normalize_name(s)`.

**Validates: Requirements 16.6, 3.8**

### Property 7: Name normalization is invariant under case, diacritics and whitespace variation

For all strings `n` of 0 to 200 Unicode characters and all variants obtained by upper/lower-casing, stripping or adding diacritics, switching NFC/NFD, and adding/removing/repeating whitespace, `normalize_name` returns the same result as for `n`.

**Validates: Requirements 16.7, 3.2**

### Property 8: Initial-prefix truncation is name-compatible

For all full names `n` whose normalized form has at least 2 words, and all truncations of the last word of `n` to its first character plus a period, `names_compatible` returns true for the pair.

**Validates: Requirements 16.8, 3.3**

### Property 9: Name compatibility is symmetric

For all pairs of normalized names `a` and `b`, `names_compatible(a, b) == names_compatible(b, a)`.

**Validates: Requirements 16.9, 3.9**

### Property 10: Fuzzy candidacy is monotonic in the time window

For all bills, ledgers and `Fuzzy_Window` values `t1 <= t2`, the candidate set computed with `t1` is a subset of the candidate set computed with `t2`.

**Validates: Requirements 16.10, 5.9**

### Property 11: Fuzzy candidacy is symmetric in time offset

For all bills, ledgers and offsets `d` seconds, a `LedgerEntry` whose time is `d` seconds after the bill time is a candidate if and only if an otherwise-identical entry whose time is `d` seconds before the bill time is a candidate.

**Validates: Requirements 16.24, 5.10**

### Property 12: Two or more fuzzy candidates always yield ambiguous

For all ledgers with 2 or more non-expired candidate entries of the requesting seller, and all `BillReading` objects with `reader_status = OK`, READ `amount_vnd` and `datetime`, and either an UNREADABLE `txn_id` or a READ `txn_id` not found by Exact_Lookup, the result is `status = ambiguous`, `reason = MULTIPLE_CANDIDATES`, `candidates_count` equal to the candidate count capped at 10, never `match`.

**Validates: Requirements 16.11, 6.1**

### Property 13: Ledger entry order never affects the result (confluence)

For all permutations of the `LedgerEntry` order returned by the mock table, the `ReconcileResult` (excluding `timings_ms`) is identical.

**Validates: Requirements 16.12, 7.6**

### Property 14: ReconcileResult and ConsistencyResult JSON round-trip

For all valid `ReconcileResult` and `ConsistencyResult` objects constructed by the generator, `deserialize(serialize(r)) == r`, including the order and types of the `fields`/`rules` lists.

**Validates: Requirements 16.13, 8.12, 12.10**

### Property 15: Rule_Engine is deterministic and total

For all `BillReading` objects, running `Rule_Engine.evaluate` twice on the same input (same `request_time`, `expected_receiver`, `font_features`, template files) returns the same `ConsistencyResult` except `timings_ms`, and always returns exactly 11 `RuleResult` entries.

**Validates: Requirements 16.14, 10.14**

### Property 16: Unknown brand disables every brand-dependent rule

For all `BillReading` objects whose detected brand is `UNKNOWN`, `brand_known` is returned with `applicable = true, passed = false`, each of the seven brand-dependent rules is returned with `applicable = false, passed = null`, and `violation_count` excludes all of them.

**Validates: Requirements 16.15, 10.2**

### Property 17: txn_id format round-trips with the owning brand and rejects foreign prefixes

For all `txn_id` values generated from brand `B`'s pattern (valid calendar dates / day-of-year included), `txn_id_format` passes when evaluated against `B`'s template. For all such values with the two-letter prefix swapped for a different brand's prefix, `txn_id_format` fails against `B`'s template.

**Validates: Requirements 16.16, 9.5, 9.6, 9.7**

### Property 18: violation_count is exactly the count of failed applicable rules (invariant)

For all `BillReading` objects and all `Rule_Engine` results, `violation_count` equals the number of `RuleResult` entries with `applicable = true` and `passed = false`.

**Validates: Requirements 16.17, 12.4**

### Property 19: No long digit runs leak into result strings

For all `ReconcileResult`/`ConsistencyResult` objects generated from `BillReading` objects conforming to the bill-reader field formats, no string value contains a run of 5 or more consecutive digits, except the `value`/`ledger_value` of `txn_id`, `amount_vnd`, `datetime` and `ledger.txn_id`.

**Validates: Requirements 16.18, 13.6**

### Property 20: Layout distance is zero at perfect alignment and scale-invariant (invariant + metamorphic)

For all `BillReading` objects, `layout_distance` is in `[0.0, 1.0]` and equals `0.0` when every compared field's center coincides with its template anchor; for all uniform positive-factor scalings of the image size and every `bbox`, `layout_distance` is unchanged within `1e-9`.

**Validates: Requirements 11.9, 11.10**

### Property 21: Loader rejects only entries that break the attribute rules

For all candidate ledger-entry records, the loader writes the record to the table if and only if `receiver_account_last4` is exactly 4 digits and no other attribute (besides `seller_id`, `txn_id`, `amount_vnd`, `datetime`, `expires_at`) contains a run of 5+ digits; otherwise it rejects the record, writes nothing for it, and continues loading the remaining valid records.

**Validates: Requirements 2.6, 2.11**

### Reflection on property consolidation

- Requirement 5.6/5.7 (single Fuzzy_Lookup candidate -> match/mismatch with specific field-check assignment) is not given its own property beyond Property 2/3/12: it is an example-based unit test, because the interesting universal behaviors — "no false match" (Property 1/5), "full agreement matches" (Property 3), "2+ candidates are ambiguous" (Property 12) — already bound the space; the single-candidate branch itself is best pinned down with concrete fixtures (one for the `txn_id`-UNREADABLE case, one for the `txn_id`-READ-but-not-found case) rather than a generator, since its only free variable is "how many candidates" which Properties 1/12 already parametrize at the boundary (0 and 2+).
- A standalone property for "no_ledger implies no candidate selection ran" (6.2, 6.5) is folded into Property 4 and Property 1: both already construct ledgers with zero non-expired entries for a seller as one generated case, so a separate property would duplicate the same generator and assertion shape.
- Properties 6 (idempotence) and 7 (case/diacritic/whitespace invariance) are kept separate rather than merged, following the same reasoning as bill-reader's Properties 2/3: idempotence is about repeated application to the normalizer's own output, while invariance is about equivalence across differently-formatted equal inputs — they exercise different generator strategies and catch different bug classes (a non-idempotent normalizer vs. a normalizer sensitive to input formatting it should ignore).
- A property for "txn_id_date_matches_datetime returns inapplicable when txn_id_format fails" (10.4) is not separately stated; it is covered as a precondition inside Property 17's assertion (when the swapped-prefix case fails `txn_id_format`, the date-match rule is asserted `applicable = false` in the same test) rather than as its own Hypothesis test, since it is a direct corollary of Property 17's second clause.
- Properties 10 and 11 (monotonicity and symmetry of the fuzzy time window) are kept distinct because they test different invariants of the same filter — monotonicity varies the threshold, symmetry varies the sign of the offset — and a single merged generator would need two independent free variables, making shrinkOutput harder to read on failure.

## Error Handling

### Ledger_Reconciler

| Stage | Failure | `status` / `reason` | Notes |
|---|---|---|---|
| Request validation | invalid BillReading (Requirement 1.6) | `not_found` / `INVALID_INPUT` | no DynamoDB call made |
| Request validation | missing/empty/too-long `seller_id` | `not_found` / `INVALID_INPUT` | no DynamoDB call made (1.7) |
| Request validation | invalid `request_time` | `not_found` / `INVALID_INPUT` | (1.5) |
| Env check | `LEDGER_TABLE` or `AWS_REGION` missing/empty | `unavailable` / `LEDGER_ERROR` | logs only the missing variable names, no DynamoDB call (2.4) |
| Field sufficiency | `txn_id` UNREADABLE and (`amount_vnd` or `datetime`) UNREADABLE, Linked_Ledger exists | `not_found` / `INSUFFICIENT_FIELDS` | no candidate selection run (6.3) |
| Field sufficiency | same as above, but seller has no Linked_Ledger | `no_ledger` / `NONE` | (6.3) |
| Ledger_Client | DynamoDB error after 1 retry, or 500ms budget exhausted | `unavailable` / `LEDGER_ERROR` | stops issuing further calls, non-accusatory `detail` (7.2) |
| Ledger_Client | discarded entry was the Exact_Lookup hit | `unavailable` / `LEDGER_ERROR` | never falls back to `not_found`/`match` (7.4) |
| Matcher | 0 Fuzzy_Lookup candidates, Linked_Ledger exists | `not_found` / `TXN_ID_ABSENT_FROM_LEDGER` | (5.8) |
| Matcher | seller has no non-expired entries at all | `no_ledger` / `NONE` | decided from the query result only (6.2, 6.5) |
| Matcher | 2+ Fuzzy_Lookup candidates | `ambiguous` / `MULTIPLE_CANDIDATES` | `candidates_count` capped at 10 (6.1) |
| Handler | any uncaught exception | `unavailable` / `LEDGER_ERROR` | caught at top level, never raises out of `handler` (1.8) |

### Consistency_Checker

| Stage | Failure | Result shape | Notes |
|---|---|---|---|
| Request validation | invalid BillReading | all 11 rules `applicable=false, passed=null`, `detail` starts with `INVALID_INPUT` | `violation_count=0`, `layout_distance=null` (1.6, 12.11) |
| Optional-field sanitization | `expected_receiver`/`font_features` not a JSON object | treated as not supplied | `receiver_consistency`/`font_anomaly` become inapplicable, rest of the result still computed (1.10) |
| Brand_Detector | `UNKNOWN` brand | `brand_known` fails, 7 brand-dependent rules inapplicable | rest of the rules still evaluated on their own criteria (10.2) |
| Rule_Engine | `Brand_Template` missing/unparseable/incomplete | affected brand treated as `UNKNOWN`; or, for one missing template item, only the dependent rule(s) become inapplicable with `template_incomplete` detail | logs brand id only, no file content, no exception (9.9, 10.15) |
| Rule_Engine | a rule's required `VerifiedField` is UNREADABLE | that rule: `applicable=false, passed=null`, `detail` starts with `missing:` | never counted as a violation (10.12) |
| Handler | any uncaught exception | all 11 rules `applicable=false, passed=null`, `detail` starts with `INTERNAL_ERROR` | caught at top level, never raises out of `handler` (1.8, 12.11) |

Both handlers log through the shared `Log_Masker` (reused from bill-reader) whenever a value that could contain an account number or a person's name would otherwise reach a log line; neither layer logs the `seller_id`, OCR line text, or unmasked `Ledger_Entry` content (Requirement 13.3–13.4, 13.6). No `detail`, error message or log line contains "fake", "scam", "fraud", "forged" or "counterfeit", case-insensitively (Requirement 13.5).

## Testing Strategy

### Unit tests (examples and edge cases)

- `Matcher`: one example per `Ledger_Status` branch (`match` via Exact_Lookup, `mismatch` via amount change, `mismatch` via a single wrong-txn_id Fuzzy_Lookup candidate, `not_found` with a Linked_Ledger, `no_ledger` with zero entries, `ambiguous` with exactly 2 candidates), the amount-format boundary (`"050000"` vs `50000`), the datetime-tolerance boundary (exactly 300s = match, 301s = mismatch), and the Fuzzy_Window boundary (exactly at the window edge).
- `Ledger_Client`: a forced single DynamoDB error followed by a successful retry, two consecutive errors (terminal `unavailable`), a 500ms-budget exhaustion mid-request, a discarded invalid entry that is and is not the Exact_Lookup hit, and an Expired_Entry present alongside a valid entry.
- `Rule_Engine`/`Validators`: one example per `Rule_Id` covering its pass and fail case, the `txn_id_date_matches_datetime` short-circuit when `txn_id_format` already failed, the `status_bar_time_after_txn_time` "no status bar time found" case, the `footer_odd_lines` empty-`ocr_lines` case, and the `font_anomaly` "no matching Field_Key in template" case.
- `handler_ledger.py` / `handler_consistency.py`: one example per terminal status/response shape in the Error Handling tables above, using a mocked `Ledger_Client`/DynamoDB and mocked clock for `request_time`.
- Brand_Template loading: one example per brand (valid file), one missing file, one file with an out-of-range value for one required item.

### Property-based tests (Hypothesis)

All 21 properties above are implemented as Hypothesis tests in `tests/ledger/` and `tests/consistency/`, one test function per property, `settings(max_examples=100)` or higher, seeded from `GLOBAL_SEED`. Each test is tagged:

```
# Feature: ledger-reconcile, Property N: <property text>
```

Generators:

- `LedgerEntry` lists: `st.lists(ledger_entry_strategy(), min_size=0, max_size=200)`, with `amount_vnd` as a positive integer, `datetime` as ISO 8601 +07:00 within a bounded calendar range, `sender_name` from a Vietnamese-name-like strategy, `receiver_account_last4` as exactly 4 digits, `expires_at` both above and below `request_time` to exercise Expired_Entry.
- `BillReading` fixtures: reuse the bill-reader spec's composite strategy for `fields`/`ocr_lines`/`image_size`, constrained to the five Compared_Field keys being READ or UNREADABLE as each property requires.
- Name strings for Properties 7–9: a base Vietnamese-name strategy combined with transformation strategies (diacritic add/remove, case flip, NFC/NFD toggle, whitespace padding/repetition, last-word truncation to initial+period).
- DynamoDB error injection for Property 5: a mock client strategy that returns one of `{throttling, service_error, access_denied, network_error, timeout}` independently per call, including combinations where the retry also fails.
- `txn_id` strings for Property 17: generated directly from each brand's pattern (valid `yymmdd`/day-of-year ranges) and from prefix-swapped variants.
- `BrandTemplate`/image-size scaling for Property 20: a base template plus a positive scale factor applied to both `image_size` and every `bbox`.
- `ReconcileResult`/`ConsistencyResult` fixtures for Property 14: composite strategies building valid objects directly in the result shape, independent of the Matcher/Rule_Engine, to test the serializer in isolation.

Mocking boundary: DynamoDB is always mocked in property tests (`Ledger_Client` is invoked against an in-memory fake table, never live AWS), consistent with Requirement 16.19–16.20. `Rule_Engine` and `Matcher` properties never touch I/O, since both components are pure functions of their inputs.

### Integration tests (not property-based)

- 1–3 examples per Requirement 16.20, run against the deployed `Ledger_Table` loaded from `data/soibill-vn/ledger-mock/ledger.json`: at least one `match` and one `not_found`, staying within the Requirement 14.7 budget.
- Smoke tests for infrastructure: `Ledger_Table` has partition key `seller_id`, sort key `txn_id`, on-demand billing, TTL on `expires_at` (2.1); IAM role scoped to `GetItem`/`Query`/logging only (2.7); Consistency_Handler's role has no DynamoDB/S3/Bedrock permission (2.8); no hard-coded secret or access key pattern in the five source locations (2.10, 13.2).

### Performance checks

- p95 `timings_ms.total` over >=100 warm invocations (Regression_Set_20, each bill >=5 times, >=1 warm-up excluded): <=300ms for Ledger_Handler, <=100ms for Consistency_Handler (14.1–14.2).
- Cold-start vs warm p50/p95 reported separately, with DynamoDB client creation and Brand_Template loading each counted once per execution environment across >=2 invocations (14.4–14.5).
- Cost of `Ledger_Table` + both Lambda functions tracked against the <=1.00 USD project-period target, inside the 20 USD AWS budget with 10/16 USD alerts (14.7, and the workspace budget rule).

### Evaluation harness (separate from unit/property tests, per `evaluation.md`)

- Ledger_Status distribution per group (Group_F3_Perfect, Group_F3_Template_Errors, Group_F4_Raised_Amount, Group_Genuine) on the test split, reported as counts and percentages (15.1).
- Amount-catch rate on Group_F4_Raised_Amount against a 100% target (15.2); false-`match` rate on Group_F3_* against a 0.0% target (15.3); false-alarm rate on Group_Genuine, with `Time_Tolerance`/`Fuzzy_Window` locked on the validation split to keep it <=1.0% there (15.4).
- Every figure reported next to `Baseline_TxnId_Only` on the same bills, with every group where Ledger_Reconciler is not better called out explicitly (15.6).
- Consistency metrics per group: mean `violation_count`, percentage with `violation_count>=1`, per-`Rule_Id` violation percentage, mean `layout_distance` (15.5).
- All negative results, `GLOBAL_SEED`, split-download dates and `LAYOUT_DISTANCE_LIMIT` recorded in `data/metrics/evaluation-results.json`; the test split runs exactly once and a second attempt is refused (15.7–15.9, 15.14, and the workspace evaluation rule).
