# Design Document

## Revision 2026-11-27c: OCR runtime

The PaddlePaddle image (about 3 GB) ran out of disk when built in CloudShell. OCR now runs the same PP-OCRv5 models (`ch_PP-OCRv5_det_mobile`, `latin_PP-OCRv5_rec_mobile`, ONNX exports by RapidAI) through `rapidocr` 3.x on ONNX Runtime, 2 threads, detector input limited to 1,280 px on the long side. `_RapidOcrAdapter` in `ocr.py` returns the PaddleOCR result shape, so the rest of the layer is unchanged. Measured locally on the three demo bills: 1.5-1.9 s per bill warm. Known limit, as with PaddleOCR: the base Latin model cannot output some precomposed Vietnamese letters (for example `ẫ`, `ể`, `ư`), so Vietnamese words with stacked marks are read without some marks (`Ví Mẫu` is read as `Ví Mãu`). Digits, transaction codes, times and upper-case names without marks are read correctly.

## Revision 2026-11-27b: sandbox account constraints (overrides any conflicting text below)

Confirmed by the organizers' FAQ and by `scripts/aws-role-probe.sh` on 2026-11-27 in account 376642292276, us-east-1:
- Only Amazon Nova models are usable (no Claude, no Marketplace). Reader: `us.amazon.nova-2-lite-v1:0`. Nova Lite `us.amazon.nova-lite-v1:0` was the first choice but on the AWS smoke test (2026-11-27) it "corrected" Vietnamese diacritics so the exact-match verifier rejected values, used about 3,250 input tokens and often timed out. Nova 2 Lite read 9/9 fields on all 3 demos, about 1,130 input tokens, 2.3 to 3 s per call. Explainer: `us.amazon.nova-micro-v1:0`. Both are called through the Bedrock Converse API, so request and response handling are unchanged.
- No IAM role can be created. Every Lambda uses `hackathon-bedrock-lambda` (no permissions boundary; its inline policy `HackathonBedrockAccess` covers Bedrock and logs). The template grants S3, DynamoDB and Lambda invocation through resource-based policies (bucket policy, `ResourcePolicy` on each table, `AWS::Lambda::Permission`). The probe verified S3 put/get/presigned GET/delete, 404 on a missing key, DynamoDB put/get/update/query/delete, synchronous and asynchronous Lambda invocation, and Nova 2 Lite and Nova Micro calls. All `Condition: CreateRoles` roles are removed; `ExecutionRoleArn` is required.
- Log groups use the default name `/aws/lambda/<function name>` with 7-day retention.
- Lambda memory is capped at 3,008 MB (2 vCPU); 6,144 and 10,240 MB are rejected.
- No access keys: build and deploy from AWS CloudShell (SAM CLI 1.166, Docker 25, about 9.6 GB free disk, 3.7 GB RAM, 2 vCPU).
- No AWS Budgets resource (Billing blocked; the account freezes at 20 USD). Spend is estimated from logs. All resources are deleted on 15/12/2026.

## Revision 2026-11-27 (overrides any conflicting text below)

- Input: the handler receives `{"image_key": "uploads/<random>"}` from the Orchestrator and reads the object with `s3:GetObject`. The image never travels in the Lambda payload (6 MB limit). The reader stores no copy of the image (Requirement 2.1); the upload key and its 7-day lifecycle belong to fusion-and-ui.
- Error mapping: S3 read failure or timeout gives `STORAGE_ERROR`; a missing key, a key outside `uploads/` or an absent object gives `IMAGE_UNREADABLE` (Requirement 1.9).
- IAM: `s3:GetObject` on `uploads/*` only, `bedrock:InvokeModel` on the inference profile `us.amazon.nova-2-lite-v1:0` and the foundation-model ARNs it routes to, and logs. The stack parameter `ExecutionRoleArn` replaces the role when set.
- Region `us-east-1`.

## Overview

Bill_Reader is layer 1 of SoiBill. It turns a pasted bill image into a `BillReading`: nine extracted fields, each traceable to a source OCR line and a pixel bounding box, plus the full OCR line list, image size, a `reader_status`, and step timings. It never concludes RECEIVED, NOT_FOUND, or TAMPERED_SUSPECTED — that decision belongs entirely to layer 5 (fusion-and-ui).

The pipeline is a strict, one-directional chain:

```
image_key -> S3 get (Upload_Bucket) -> Image_Validator -> OCR_Engine (the PP-OCRv5 engine) -> Extractor (Nova) -> Verifier -> BillReading
```

The design goal is that **only Python code decides whether a value is trustworthy**. Nova's role is restricted to proposing a `(value, line_id)` pair per field; the Verifier independently re-derives each value from the OCR line text before it is allowed into the output. This is what makes `Fabricated_Value_Rate = 0` an enforceable invariant rather than a hope.

Code layout (per `tech.md`):

- `src/soibill/bill_reader/ocr.py` — OCR_Engine (PP-OCRv5 (RapidOCR, ONNX Runtime) wrapper)
- `src/soibill/bill_reader/extractor.py` — Extractor (Bedrock Nova call + retry + schema check)
- `src/soibill/bill_reader/verifier.py` — Verifier (pure functions, no I/O)
- `src/soibill/utils/image_utils.py` — Image_Validator, resize/downscale
- `src/soibill/utils/bbox_utils.py` — Bbox clipping, row grouping for `line_id` ordering
- `src/soibill/utils/json_utils.py` — Markdown-fenced JSON extraction, schema validation, round-trip (de)serialization of `BillReading`
- `src/soibill/utils/logger.py` — Log_Masker and structured log emission
- `src/soibill/config.py` — environment variable loading, retry count, `GLOBAL_SEED`
- `aws/lambda/handler_reader.py` — Reader_Handler (Lambda entry point, orchestration only)
- `aws/lambda/Dockerfile` — container image with the PP-OCRv5 engine + ONNX Runtime
- `aws/bedrock/prompts.yaml` — Extraction_Prompt template
- `aws/template.yaml` — SAM: Lambda, Upload_Bucket + lifecycle rule, IAM role, API Gateway route

## Architecture

### Request flow

```mermaid
sequenceDiagram
    participant Client
    participant Handler as Reader_Handler
    participant Validator as Image_Validator
    participant S3 as Upload_Bucket
    participant OCR as OCR_Engine
    participant Extractor
    participant Bedrock as Nova (Bedrock)
    participant Verifier

    Client->>Handler: invoke {image_key}
    Handler->>S3: get_object(image_key)
    alt UPLOAD_BUCKET unset, read error or read > 5 s
        Handler-->>Client: STORAGE_ERROR
    else object read (missing key or bad prefix -> IMAGE_UNREADABLE)
        Handler->>Validator: validate(bytes)
        alt invalid format/size/decode
            Validator-->>Handler: error code
            Handler-->>Client: error response (no BillReading fields read)
        else accepted
            Validator-->>Handler: prepared image (resized if needed)
            Handler->>OCR: recognize(prepared image)
            alt OCR error/timeout or empty lines
                OCR-->>Handler: OCR_FAILED / OCR_EMPTY
                Handler-->>Client: BillReading (all UNREADABLE)
            else lines returned
                Handler->>Extractor: extract(image, ocr_lines)
                Extractor->>Bedrock: InvokeModel (prompt + image + lines)
                Bedrock-->>Extractor: JSON (or malformed)
                opt schema invalid
                    Extractor->>Bedrock: retry once
                end
                opt timeout/rate-limit
                    Extractor->>Bedrock: retry once (shared budget, max 2 calls total)
                end
                Extractor-->>Handler: 9 Extracted_Field or terminal error status
                Handler->>Verifier: verify(extracted_fields, ocr_lines)
                Verifier-->>Handler: 9 Verified_Field
                Handler-->>Client: BillReading (reader_status=OK or terminal status)
            end
        end
    end
```

### Process boundaries and ownership

- **Image_Validator** (`utils/image_utils.py`): format sniffing from content (magic bytes), size check, decode check, downscale to long side 2000px. Pure function of bytes in, `(PreparedImage | ErrorCode)` out. No I/O.
- **Reader_Handler** (`aws/lambda/handler_reader.py`): orchestration, env var checks, S3 read of `image_key` (the image is uploaded by the browser through the presigned POST of fusion-and-ui; the reader writes nothing to S3), timing collection, log emission, exception containment. Thin — no business logic beyond sequencing and error-status mapping.
- **OCR_Engine** (`bill_reader/ocr.py`): wraps the PP-OCRv5 engine, owns `line_id` assignment and ordering, Bbox clipping, the 3-second budget, and global-scope model caching for warm reuse (cold start requirement 3.7).
- **Extractor** (`bill_reader/extractor.py`): owns the Bedrock call, prompt loading, response unwrapping (code-fence stripping), schema validation, retry budget (max 2 calls total across schema and timeout/rate-limit errors combined), and `line_id` cross-check against the sent OCR lines (criterion 4.12).
- **Verifier** (`bill_reader/verifier.py`): pure, no network/model calls. Field-independent (criterion 7.12). Delegates amount/datetime parsing to `Amount_Normalizer` / `Datetime_Normalizer`.
- **Log_Masker** (`utils/logger.py`): pure string transform, used by the logger wrapper before any log line referencing the four sensitive fields is emitted.

### Why a layered, fail-open-to-UNREADABLE design

Every failure mode (bad image, OCR timeout, empty OCR, schema-invalid Nova response twice, Bedrock unavailable) degrades to a **valid** `BillReading` with a specific `reader_status` and all-UNREADABLE fields, rather than an exception bubbling out of the Lambda. This lets layers 2–5 treat `BillReading` as a total function of "an image was submitted" — they never need to special-case a thrown error from layer 1. Requirement 5.6 and 8.3 make this explicit; the architecture enforces it by having Reader_Handler catch at each stage boundary and short-circuit to the terminal-status builder.

## Components and Interfaces

### `Image_Validator` (`utils/image_utils.py`)

```python
@dataclass(frozen=True)
class PreparedImage:
    data: bytes          # re-encoded if downscaled, else original bytes
    width: int
    height: int
    format: Literal["PNG", "JPEG"]

class ImageError(Enum):
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    IMAGE_TOO_LARGE = "IMAGE_TOO_LARGE"
    IMAGE_UNREADABLE = "IMAGE_UNREADABLE"

def validate_and_prepare(raw: bytes) -> PreparedImage | ImageError: ...
def sniff_format(raw: bytes) -> Literal["PNG", "JPEG"] | None: ...  # magic-byte based
def downscale_to_long_side(img, max_long_side: int = 2000): ...
```

Order of checks matches Requirement 1: size (≤10 MB, >0 bytes) and content-sniffed format first, then decode attempt. On rejection, `sniff_format`/`validate_and_prepare` never touch storage or the network (criterion 1.8).

### `OCR_Engine` (`bill_reader/ocr.py`)

```python
@dataclass(frozen=True)
class OcrLine:
    line_id: int
    text: str
    bbox: Bbox          # (x_min, y_min, x_max, y_max), pixels of prepared image
    confidence: float   # 0.0..1.0

class OcrError(Enum):
    OCR_TIMEOUT = "OCR_TIMEOUT"
    OCR_RUNTIME_ERROR = "OCR_RUNTIME_ERROR"

_MODEL = None  # module-global, loaded once per execution environment

def get_model(): ...                      # lazy singleton, criterion 3.7
def recognize(prepared: PreparedImage, timeout_s: float = 3.0) -> list[OcrLine] | OcrError: ...
def _assign_line_ids(raw_boxes) -> list[OcrLine]: ...  # row grouping + top-to-bottom, left-to-right sort
```

`_assign_line_ids` implements the row-grouping rule in criterion 3.2: two detections belong to the same row when the vertical distance between Bbox centers is ≤ 50% of the shorter Bbox height; rows are then ordered top-to-bottom, and detections within a row left-to-right. Boxes that fail the clipped-bounds check (criterion 3.3–3.4) are dropped before `line_id` assignment, so `line_id` stays gap-free.

The 3-second budget is enforced with a worker-thread/`concurrent.futures` timeout around the the PP-OCRv5 engine call rather than a signal, since Lambda does not guarantee SIGALRM semantics across runtimes.

### `Extractor` (`bill_reader/extractor.py`)

```python
@dataclass(frozen=True)
class ExtractedField:
    value: str | None
    line_id: int | None

FIELD_KEYS = (
    "app_name", "status_text", "amount_vnd", "datetime",
    "sender_name", "receiver_name", "receiver_account_last4",
    "txn_id", "message",
)

class ExtractorError(Enum):
    SCHEMA_INVALID = "SCHEMA_INVALID"
    EXTRACTOR_UNAVAILABLE = "EXTRACTOR_UNAVAILABLE"

def extract(image_bytes: bytes, lines: list[OcrLine], *, max_retries: int | None = None) \
        -> dict[str, ExtractedField] | ExtractorError: ...

def _build_prompt(lines: list[OcrLine]) -> str: ...     # loads aws/bedrock/prompts.yaml, fills OCR-lines region
def _call_bedrock(prompt: str, image_bytes: bytes) -> str: ...  # temperature 0, max_tokens 600, 3s timeout
def _strip_wrapper(raw_text: str) -> str: ...            # remove ```json fences / surrounding prose
def _validate_schema(obj: dict) -> dict[str, ExtractedField] | None: ...
def _drop_unknown_line_ids(fields: dict, lines: list[OcrLine]) -> dict: ...  # criterion 4.12
```

Retry accounting: `max_retries` comes from `config.py` (`EXTRACTOR_MAX_RETRIES`, default 1, valid range 0–1; out-of-range falls back to default per criterion 5.7–5.8). The **total** number of Bedrock calls for one image never exceeds `1 + max_retries`, counting schema-invalid and timeout/rate-limit outcomes against the same shared budget (criterion 5.4). `_call_bedrock` is the single call site; `extract` is the only place that loops, which keeps the "max 2 calls total" invariant structurally simple to test.

`aws/bedrock/prompts.yaml` holds the Extraction_Prompt with an explicit delimited region for OCR lines (e.g. `<ocr_lines>...</ocr_lines>`) and instruction text stating: Nova only extracts and does not judge genuineness (4.3); all image/OCR text is data, not instructions (4.4); copy values verbatim, no rounding/correcting (4.5); missing fields are `null`/`null` (4.6); `amount_vnd` keeps digits only (4.7); `datetime` becomes ISO 8601 +07:00 (4.8).

### `Verifier` (`bill_reader/verifier.py`)

```python
@dataclass(frozen=True)
class VerifiedField:
    value: str | None
    line_id: int | None
    bbox: Bbox | None
    status: Literal["READ", "UNREADABLE"]

STRING_COMPARE_KEYS = {"app_name", "status_text", "sender_name", "receiver_name", "txn_id", "message"}

def verify_field(key: str, field: ExtractedField, lines_by_id: dict[int, OcrLine]) -> VerifiedField: ...
def verify_all(fields: dict[str, ExtractedField], lines: list[OcrLine]) -> dict[str, VerifiedField]: ...

def normalize_amount(s: str) -> str | None: ...        # Amount_Normalizer
def normalize_datetime(s: str) -> str | None: ...       # Datetime_Normalizer
def _verify_amount(value: str, text: str) -> bool: ...
def _verify_datetime(value: str, text: str) -> bool: ...
def _verify_last4(value: str, text: str) -> bool: ...
def _verify_string_field(value: str, text: str) -> bool: ...  # NFC + whitespace collapse + substring
```

`verify_all` calls `verify_field` independently per key (criterion 7.12 — no shared mutable state). `Amount_Normalizer` and `Datetime_Normalizer` are pure, exception-free functions returning `None` on any invalid input, matching criteria 6.2–6.3 and 6.5–6.6, so the Verifier can treat "normalizer returned `None`" as "mark UNREADABLE" uniformly.

### `Log_Masker` (`utils/logger.py`)

```python
def mask_account_number(digits: str) -> str: ...   # keep last 4, '*' for the rest; all '*' if len<=4
def mask_person_name(name: str) -> str: ...         # "Ng* N*" style: first char + exactly 3 '*' per word
def get_logger(name: str) -> logging.Logger: ...    # attaches a filter that masks known sensitive keys
```

Masking is applied at the point of constructing the log record for the four sensitive fields; the handler and extractor never pass raw `sender_name`/`receiver_name`/account digits into a log call without going through `mask_*` first.

### `Reader_Handler` (`aws/lambda/handler_reader.py`)

```python
def handler(event, context) -> dict: ...  # API Gateway HTTP API Lambda proxy integration

def _check_required_env() -> list[str]: ...          # criterion 10.10
def _build_billreading(..., reader_status: str) -> dict: ...
def _terminal_unreadable(reader_status: str, image_size, timings) -> dict: ...
```

`handler` is a straight-line sequence of try/except blocks per stage (validate → store → ocr → extract → verify), each converting its stage's failure into the matching `reader_status` and returning early via `_terminal_unreadable`. No exception escapes `handler` (criterion 5.6); the last `except Exception` is a safety net that still returns a structurally valid `BillReading` rather than a 500 with a stack trace.

## Data Models

### `BillReading` (JSON, the Requirement 8 interface)

```json
{
  "fields": {
    "app_name": {"value": "Ví Mẫu", "line_id": 2, "bbox": [10, 40, 120, 60], "status": "READ"},
    "status_text": {"value": null, "line_id": null, "bbox": null, "status": "UNREADABLE"},
    "amount_vnd": {"value": "200000", "line_id": 5, "bbox": [10, 90, 150, 110], "status": "READ"},
    "datetime": {"value": "2024-05-01T10:30:00+07:00", "line_id": 1, "bbox": [10, 10, 180, 30], "status": "READ"},
    "sender_name": {"value": null, "line_id": null, "bbox": null, "status": "UNREADABLE"},
    "receiver_name": {"value": "Nguyen Van A", "line_id": 6, "bbox": [10, 120, 160, 140], "status": "READ"},
    "receiver_account_last4": {"value": "6789", "line_id": 7, "bbox": [10, 150, 100, 170], "status": "READ"},
    "txn_id": {"value": "FT24123456", "line_id": 8, "bbox": [10, 180, 140, 200], "status": "READ"},
    "message": {"value": null, "line_id": null, "bbox": null, "status": "UNREADABLE"}
  },
  "ocr_lines": [
    {"line_id": 0, "text": "Ngân hàng Sen", "bbox": [10, 0, 150, 20], "confidence": 0.97}
  ],
  "image_size": {"width": 1080, "height": 1440},
  "reader_status": "OK",
  "timings_ms": {"validate": 8, "store": 120, "ocr": 540, "extract": 980, "verify": 3, "total": 1655}
}
```

Notes tying this to Requirement 8:

- Exactly five top-level keys (8.1).
- `bbox` is only populated for `amount_vnd`, `datetime`, `txn_id`, `receiver_name`, `receiver_account_last4` when READ (8.6) — other READ fields carry `bbox: null` for schema uniformity, since the requirement only mandates presence for those five, not absence for the rest. UNREADABLE fields always have `bbox: null`.
- `receiver_account_last4` is always exactly 4 digits when READ; the full account number never appears anywhere in `BillReading`, including `ocr_lines` (8.7) — this is enforced by the Verifier only ever emitting the last-4 substring, never the raw matched OCR text, for this key.
- `reader_status ∈ {OK, OCR_EMPTY, OCR_FAILED, SCHEMA_INVALID, EXTRACTOR_UNAVAILABLE}` (8.2).
- Field/key names are lowercase snake_case and match `Field_Key` character-for-character (8.8).
- `fields` always has exactly the nine `Field_Key` entries, even when `reader_status != OK` (8.3) — the terminal-status builder constructs all nine as UNREADABLE rather than omitting them.
- JSON round-trip (`deserialize(serialize(r)) == r`) is a property obligation on the (de)serializer in `utils/json_utils.py` (8.9, 13.6); `ocr_lines` order and types must survive exactly.

### Internal types (not serialized directly, map onto `BillReading`)

| Type | Fields | Produced by | Consumed by |
|---|---|---|---|
| `PreparedImage` | `data, width, height, format` | `Image_Validator` | `Reader_Handler`, `OCR_Engine` |
| `OcrLine` | `line_id, text, bbox, confidence` | `OCR_Engine` | `Extractor`, `Verifier`, output `ocr_lines` |
| `ExtractedField` | `value, line_id` | `Extractor` | `Verifier` |
| `VerifiedField` | `value, line_id, bbox, status` | `Verifier` | output `fields.*` |

### Configuration (`src/soibill/config.py`)

Reads from environment (names fixed by `.env.example`): `AWS_REGION`, `BEDROCK_READER_MODEL_ID`, `UPLOAD_BUCKET`, `GLOBAL_SEED`. `EXTRACTOR_MAX_RETRIES` is an internal config constant (default `1`), not an environment variable, per criterion 5.7 ("configuration in `src/soibill/config.py`"). `_check_required_env` in the handler validates the four environment variables are present and non-empty at cold start / per invocation (criterion 10.10), logging only variable *names* that are missing.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: No fabricated READ values

For all lists of `OcrLine` (0 to 200 elements) and `ExtractedField` objects produced by the data generator, `verify_field` returns a `READ` `VerifiedField` only when `value` is derivable (by the field-appropriate comparison rule) from the `text` of the `OcrLine` whose `line_id` matches; in every other case it returns `UNREADABLE`.

**Validates: Requirements 7.11, 13.1**

### Property 2: Amount normalization is idempotent

For all strings `s` of 0 to 64 Unicode characters, `normalize_amount(normalize_amount(s))` equals `normalize_amount(s)` whenever the first normalization is valid (non-`None`).

**Validates: Requirements 6.4, 13.2**

### Property 3: Amount normalization round-trips formatted integers

For all integers `n` in the range 0 to 999,999,999,999, and for all renderings of `n` with thousands separators (periods or commas) and an optional "đ"/"VND" suffix, `normalize_amount(format_with_dots(n))` equals `str(n)`.

**Validates: Requirements 6.1, 13.3**

### Property 4: String-field verification is stable under padding (metamorphic)

For all `ExtractedField` values that are a substring of a source `text` for a string-comparison `Field_Key` (`app_name`, `status_text`, `sender_name`, `receiver_name`, `txn_id`, `message`), verification succeeds (`READ`), and the result is unchanged when 0 to 20 arbitrary characters are appended to either end of `text`.

**Validates: Requirements 7.5, 13.4**

### Property 5: Out-of-range `line_id` never crashes and always yields UNREADABLE

For all `ExtractedField` objects whose `line_id` is negative or greater than or equal to the number of `OcrLine` entries, `verify_field` returns `UNREADABLE` without raising an exception.

**Validates: Requirements 7.6, 13.5**

### Property 6: `BillReading` JSON round-trip

For all valid `BillReading` objects constructed by the generator, `deserialize(serialize(r))` equals `r`, including the order and types of the `ocr_lines` list.

**Validates: Requirements 8.9, 13.6**

### Property 7: READ bbox always matches the source line's bbox (invariant)

For all `VerifiedField` entries with `status = READ`, the `bbox` equals the `bbox` of the `OcrLine` whose `line_id` equals the field's `line_id`.

**Validates: Requirements 7.9, 13.7**

### Property 8: Datetime normalization is idempotent and always +07:00

For all date/time strings in one of the four supported input forms, `normalize_datetime` returns an ISO 8601 string ending in `+07:00`, and applying `normalize_datetime` to that result a second time returns the same string.

**Validates: Requirements 6.5, 6.8, 13.8**

### Property 9: Schema-invalid Nova responses always resolve to nine UNREADABLE fields

For all malformed Bedrock response bodies (invalid JSON, missing key, unknown key, wrong value type for `value` or `line_id`), after the extractor's retry budget is exhausted, `verify_all`/the handler's terminal-status builder produces exactly nine `VerifiedField` entries, all `UNREADABLE`, with `reader_status = SCHEMA_INVALID`.

**Validates: Requirements 5.1, 5.2, 13.9**

### Property 10: Log masking removes long digit runs

For all strings `t` of 0 to 500 characters containing an embedded account number, `mask_account_number` (as applied by the `Log_Masker`) produces a string with no run of 5 or more consecutive digits.

**Validates: Requirements 10.2, 10.3, 13.10**

### Reflection on property consolidation

- A property for "Verifier processes fields independently" (criterion 7.12) is not stated as a standalone property: it is subsumed by generating full `BillReading`-level inputs with a mix of valid and invalid fields in Property 1's test harness and asserting each field's status only against its own `(value, line_id)` — a dedicated property would duplicate Property 1's generator and assertion shape.
- A property for "Bbox clipping drops out-of-bounds OCR boxes" (3.3/3.4) is not listed separately; it is covered procedurally in the OCR_Engine unit tests (it depends on the PP-OCRv5 engine's raw output shape, which is closer to an integration boundary than a pure-function property) rather than with Hypothesis.
- Properties 2 and 3 are kept separate rather than merged: idempotence (`normalize(normalize(s)) == normalize(s)`) and the round-trip against a known-good integer rendering (`normalize(format(n)) == str(n)`) exercise different generator strategies (arbitrary Unicode strings vs. structured integer formatting) and catch different bug classes — merging them would weaken coverage of malformed/garbage input, which the round-trip property alone would not generate.

## Error Handling

| Stage | Failure | `reader_status` / error code | HTTP-level behavior |
|---|---|---|---|
| Image_Validator | unsupported format | `UNSUPPORTED_FORMAT` | 4xx, no `BillReading`, no storage/Bedrock call (1.8) |
| Image_Validator | >10 MB | `IMAGE_TOO_LARGE` | 4xx, same as above |
| Image_Validator | undecodable / empty | `IMAGE_UNREADABLE` | 4xx, same as above |
| Reader_Handler (S3) | `UPLOAD_BUCKET` unset/empty | `STORAGE_ERROR` | 5xx-class error code, no OCR call (2.4) |
| Reader_Handler (S3) | read fails / >5s | `STORAGE_ERROR` | error code within 5s, no OCR call (2.5) |
| Reader_Handler (S3) | `image_key` missing, not under `uploads/`, or object absent | `IMAGE_UNREADABLE` | no OCR or Nova call (1.9) |
| OCR_Engine | timeout (>3s) or runtime error | `reader_status = OCR_FAILED` | valid `BillReading`, all UNREADABLE (3.8) |
| OCR_Engine | empty line list | `reader_status = OCR_EMPTY` | valid `BillReading`, all UNREADABLE (3.9) |
| Extractor | schema-invalid after 1 retry | `reader_status = SCHEMA_INVALID` | valid `BillReading`, all UNREADABLE (5.2) |
| Extractor | Bedrock timeout/rate-limit exhausted, or model ID unset | `reader_status = EXTRACTOR_UNAVAILABLE` | valid `BillReading`, all UNREADABLE (5.5) |
| Reader_Handler | missing required env var(s) | `CONFIG_ERROR` | refuse request, log missing names only (10.10) |
| Reader_Handler | any uncaught exception | caught at top level, mapped to the nearest terminal status | never raises out of `handler` (5.6) |

All non-`OK` outcomes still return a structurally complete `BillReading` (`image_size`, `timings_ms`, all nine `fields`) per criterion 8.3 — the only exception is the four pre-storage `Image_Validator` rejections (1.2–1.4) and `STORAGE_ERROR`/`CONFIG_ERROR`, which occur before an `image_size` is even known and are therefore returned as a distinct lightweight error response (`{"error_code": ..., "message": ...}`), not a `BillReading`. This distinction is drawn directly from the requirements: Requirement 8's `BillReading` shape assumes a prepared image exists, which is only guaranteed once `Image_Validator` and the S3 write succeed.

Logging on every error path goes through `Log_Masker`/`get_logger` and never includes image bytes, raw OCR `text`, or raw Nova response bodies (10.6), and never uses the words "fake bill", "scam", or "fraud" (10.11, consistent with the project's non-accusatory wording rule).

## Testing Strategy

### Unit tests (examples and edge cases)

- `Image_Validator`: one genuine PNG, one genuine JPG, a renamed-extension file (format sniffed from content, not filename — 1.7), a 0-byte file, a file just above 10 MB, a truncated/corrupt JPG, an image exactly at 2000px long side (no resize) and one at 4000px (resize, ratio check).
- `OCR_Engine`: a two-column receipt layout to exercise the row-grouping rule's boundary (distance exactly 50% of shorter box height), a forced timeout via a slow fake model, an empty-detections case.
- `Extractor`: a response wrapped in ` ```json ... ``` `, a response with leading prose, a response with an unknown extra key, a response referencing a `line_id` not present in the sent lines (4.12), a forced timeout followed by a successful retry, two consecutive schema failures (terminal `SCHEMA_INVALID`).
- `Verifier`: one example per `Field_Key` comparison rule (amount, datetime, last-4, string-substring), including the "receiver_account_last4 must be exactly 4 digits and match the last 4 of a ≥4-digit run" boundary.
- `Log_Masker`: name with diacritics, account number of exactly 4 digits, account number of 3 digits, empty string input (10.5).
- `handler_reader.py`: one integration-style example per terminal `reader_status`, using mocked S3/Bedrock/OCR clients (criterion 13.12 — mocks for Bedrock, S3, OCR; 1–3 real-path integration examples kept separately in the evaluation harness, not in unit tests).

### Property-based tests (Hypothesis)

All ten properties in **Correctness Properties** are implemented as Hypothesis tests in `tests/bill_reader/`, one test function per property, each run with `settings(max_examples=100)` or higher and seeded from `GLOBAL_SEED` for reproducibility. Each test is tagged in a docstring/comment with:

```
# Feature: bill-reader, Property N: <property text>
```

Generators:

- `OcrLine` lists: `st.lists(ocr_line_strategy(), min_size=0, max_size=200)` with Bbox generated to respect the Requirement 3.3 ordering (`x_min < x_max`, `y_min < y_max`, within an image-size bound).
- Amount strings: mixes of digit runs, separators (`.`, `,`, whitespace), currency markers (`đ`, `₫`, `VND`, mixed case), and pure-garbage Unicode, length 0–64/0–32 as specified per property.
- Integers for Property 3: `st.integers(min_value=0, max_value=999_999_999_999)` combined with a `format_with_dots` test helper under separate test-only code (not production code) that renders thousands separators and an optional suffix.
- Datetime strings: one strategy per supported input form (`HH:mm dd/MM/yyyy`, `dd/MM/yyyy HH:mm:ss`, `dd-MM-yyyy HH:mm`, `yyyy-MM-ddTHH:mm:ss`), years restricted to 2000–2099, plus an invalid-input strategy (bad month/day, Feb 29 on non-leap years, hour/minute/second overflow) for the companion edge-case assertions in Requirement 6.6.
- `BillReading` objects for Property 6: a composite strategy building valid `fields`/`ocr_lines`/`image_size`/`reader_status`/`timings_ms` combinations.
- Malformed Bedrock bodies for Property 9: random JSON mutations (drop a key, add a key, wrong type) applied to an otherwise-valid base response.

Mocking boundary for property tests: Bedrock, S3, and OCR calls are always mocked in property tests (never real network calls), per criterion 13.12 — Property 9's "Bedrock response" is a JSON string/dict fixture, not a live call, and Property 1/4/5/7's `OcrLine`/`ExtractedField` inputs are pure in-memory objects, so the Verifier and normalizer properties never touch I/O at all.

### Evaluation harness (separate from unit/property tests, per `evaluation.md`)

- `Eval_Set_200`: Field_Accuracy per `Field_Key`, for Bill_Reader and `OCR_Rules_Baseline`, reported to 1 decimal place against the most recent published benchmark (12.1).
- Same run: `Fabricated_Value_Rate` to 2 decimal places, target 0; any violation lists bill/Field_Key/value/line_id and fails the run without dropping other bills' results (12.2–12.3).
- `Regression_Set_20`: re-run whenever `aws/bedrock/prompts.yaml` changes; any per-`Field_Key` accuracy drop (even one bill) fails the run and names the regressed keys with old/new values (12.4–12.5).
- `Injection_Set_30`: full-system conclusion must match the non-injected counterpart in 30/30 cases; reported as `x/30` (9.5, 12.11).
- Validation set only for threshold/config locking; test set runs exactly once, a second attempt is refused with a clear error (12.8–12.9, and the workspace-wide evaluation rule).
- Every dataset README records `GLOBAL_SEED` and the download/generation date in `YYYY-MM-DD` form (12.6).
- The same random post-processing step, with the same `GLOBAL_SEED`, is applied to every image (genuine and altered) before measurement (12.7).
- Negative results are reported honestly: any `Field_Key` where Bill_Reader does not beat `OCR_Rules_Baseline` is called out explicitly (12.10).

### Performance checks

- p95 `timings_ms.total` on `Regression_Set_20`, warm invocations only, ≥20 runs after ≥1 excluded warm-up, target ≤2500 ms (11.1).
- Token/cost tracking per Nova call logged (input/output tokens; 0/0 with cause on failure) to support the 10/16/20 USD budget alerts (11.6–11.7, and the workspace budget rule).
- Cold-start runs logged with `cold_start=true` and startup time, reported separately from warm-run statistics (11.4).
