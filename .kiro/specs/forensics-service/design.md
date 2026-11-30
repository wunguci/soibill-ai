# Design Document

> **Status (29/11):** research only, not deployed. Only the result interface (tasks 1.1, 1.2) is implemented; every check returns `forensics_status` = `SKIPPED_NOT_DEPLOYED`. Scope and results: `docs/SCOPE.md`. Decisions: `docs/DECISIONS.md`.

## Revision 2026-11-27b: sandbox account constraints (overrides any conflicting text below)

Confirmed by the organizers' FAQ and by `scripts/aws-role-probe.sh` on 2026-11-27 in account <ACCOUNT_ID>, us-east-1:
- Only Amazon Nova models are usable (no Claude, no Marketplace). Reader: `us.amazon.nova-lite-v1:0` (Nova 2 Lite `us.amazon.nova-2-lite-v1:0` is compared on Regression_Set_20). Explainer: `us.amazon.nova-micro-v1:0`. Both are called through the Bedrock Converse API, so request and response handling are unchanged.
- No IAM role can be created. Every Lambda uses `hackathon-bedrock-lambda` (no permissions boundary; its inline policy `HackathonBedrockAccess` covers Bedrock and logs). The template grants S3, DynamoDB and Lambda invocation through resource-based policies (bucket policy, `ResourcePolicy` on each table, `AWS::Lambda::Permission`). The probe verified S3 put/get/presigned GET/delete, 404 on a missing key, DynamoDB put/get/update/query/delete, synchronous and asynchronous Lambda invocation, and Nova Lite and Nova Micro calls. All `Condition: CreateRoles` roles are removed; `ExecutionRoleArn` is required.
- Log groups use the default name `/aws/lambda/<function name>` with 7-day retention.
- Lambda memory is capped at 3,008 MB (2 vCPU); 6,144 and 10,240 MB are rejected.
- No access keys: build and deploy from AWS CloudShell (SAM CLI 1.166, Docker 25, about 9.6 GB free disk, 3.7 GB RAM, 2 vCPU).
- No AWS Budgets resource (Billing blocked; the account freezes at 20 USD). Spend is estimated from logs. All resources are deleted on 15/12/2026.

## Revision 2026-11-27 (overrides any conflicting text below)

The notebooks 04b to 06d fixed the model and runtime on the validation split. These decisions replace the earlier assumptions of this design:

| Topic | Decision | Source |
|---|---|---|
| Call path | Called synchronously by Forensics_Followup after the first verdict. Not in the 5-second path. Lambda timeout 30 s, inference limit 20 s. | 06b, 06d: 5.5 to 13.6 s per 10-tile bill on Kaggle CPUs |
| Model input | `image`, float32, n×3×512×512, RGB 0..1. Normalization and the 3 SRM channels are inside the graph. `Input_Preparer` only converts to RGB, divides by 255 and tiles. | `inference_contract.json` |
| Model output | `logits`, n×1×512×512. Sigmoid is always applied per tile, then tiles are merged by mean. | `inference_contract.json` |
| Tile grid | 512 with overlap 64 (step 448). Pad right and bottom with zeros only up to 512 when a side is smaller. Origins `range(0, P-512+1, 448)` plus `P-512` on each axis, where P is the padded side. Every tile is scored (`tile_policy` = `full`). | 04b to 06c; field-only tiles rejected in 06c |
| Image_Score | `agg_top0_5`: mean of the top `max(1, floor(0.005*N))` values of the whole map, rounded to 4 decimals. Independent of field boxes. | 05b (H1 not supported) |
| Group_Score | Still computed per Key_Field_Group (top 5% in the bbox). Used only for `image_key_field`, the per-field `above_threshold` and the fusion features. | unchanged |
| Runtime | fp32 `model.onnx`, one session, `intra_op_num_threads` = vCPU count (`os.sched_getaffinity` or `os.cpu_count`), `inter_op_num_threads` = 1, one tile per `run`. No INT8, no parallel sessions. | 06b (INT8 drift 0.097), 06d (parallel sessions slower) |
| Thresholds | `src/soibill/forensics/thresholds.json` from 06b (`soibill_vn_synthetic` image 0.9873, field 0.9943; `document_scan` image 0.9884, field 0.9997; `real_phone_screenshot` provisional copy). Each Domain has `tile_policy` `{"mode": "full"}`; any other mode is `THRESHOLDS_UNAVAILABLE`. | 06b, 06c |
| Config files | `src/soibill/forensics/runtime_plan.json` (model name, ONNX file, precision, tile, overlap, session settings) and `src/soibill/forensics/inference_contract.json`. Model_Version is the `model` key of the runtime plan. | 06d |
| Lambda | Container image, memory 3,008 to 10,240 MB chosen by measurement (Requirement 15.5), timeout 30 s. | Requirement 15 |
| Validation check | An integration test recomputes the Image_Score of the 40 benchmark images of 06d when the images are available locally and compares with `data/metrics/val_scores_fp32.csv` (tolerance 0.0001). It is skipped when the images are absent. | Requirement 8.4 |

## Overview

Forensics_Service is layer 4 of SoiBill: per-field image forensics (Contribution 2). It takes the field bounding boxes already read by layer 1 (bill-reader) and a prepared bill image, runs a segmentation model exported to ONNX on CPU, and turns the resulting pixel-level tampering probabilities into a heatmap, five per-field scores, one image score, and a set of file-level metadata features. It is called by Forensics_Followup (fusion-and-ui) after the first verdict has been returned, so its run time is outside the 5-second p95 of the first verdict.

Like the other layers, Forensics_Service never concludes RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED. It reports scores, thresholds and flags as evidence only; every decision stays in layer 5 (fusion-and-ui). The only "judgment" this layer makes is the boolean `above_threshold`, which is a locked numeric comparison, not a verdict.

The pipeline is a strict, one-directional chain:

```
BillReading (fields+bboxes) + image_key -> Input_Preparer -> Forensics_Model (ONNX Runtime, CPU) -> Pixel_Score_Map
                                                                                                        |
                                              +-----------------------------+----------------------------+
                                              v                             v
                                       Heatmap_Builder (S3)          Field_Scorer -> Image_Scorer
                                                                              |
                                                                     Threshold_Store (above_threshold)

Image bytes -> Meta_Extractor -> ImageMeta   (runs independently, never calls Forensics_Model)
```

The design goal is the same "thin handler, pure core, isolated I/O" shape as bill-reader and ledger-reconcile, with one addition specific to this layer: **every numeric computation that produces a score is a pure function of an array and a bbox**, so that the entire scoring pipeline (tiling/stitching, sigmoid/NaN handling, top-5% field scoring, group/image scoring, threshold comparison, heatmap quantization) can be property-tested without ever invoking ONNX Runtime, S3 or a Lambda container. ONNX Runtime itself is mocked everywhere except in 1-3 integration examples that exercise the real exported model file.

Code layout (per `tech.md`):

- `src/soibill/forensics/model.py` — Forensics_Model (ONNX Runtime session load/reuse, raw inference call, NaN/Inf and out-of-range post-processing)
- `src/soibill/forensics/inference.py` — Input_Preparer + tiling/stitching (RGB conversion, alpha compositing, divide by 255, tile grid, overlap averaging, pad/crop; no normalization and no SRM, both are inside the ONNX graph)
- `src/soibill/forensics/heatmap.py` — Heatmap_Builder (8-bit quantization, PNG encode, S3 key generation and upload)
- `src/soibill/forensics/scoring.py` — Field_Scorer + Image_Scorer (top-5% mean in a bbox, bbox clipping, Group_Score, top-0.5% Image_Score over the whole map, `image_key_field` tie-break, `above_threshold`)
- `src/soibill/forensics/threshold.py` — Threshold_Store (load/validate the per-Domain threshold file, no hard-coded values)
- `src/soibill/forensics/image_meta.py` — Meta_Extractor (ImageMeta: dimensions, format, phone-screen match, JPEG recompression estimate, EXIF Software tag only)
- `src/soibill/utils/logger.py` — shared Log_Masker (from bill-reader), reused unchanged here
- `src/soibill/config.py` — shared config module; adds `FORENSICS_MODEL_PATH` and `PHONE_SCREEN_RESOLUTIONS`; tile size and overlap are read from `runtime_plan.json`
- `aws/lambda/handler_forensics.py` — Forensics_Handler (Lambda entry point, orchestration only)
- `aws/lambda/Dockerfile` — container image with ONNX Runtime + the exported model file
- `aws/template.yaml` — SAM: Lambda (container image, 3,008-10,240 MB chosen by measurement, 30 s timeout), reuses `Upload_Bucket`, scoped IAM role or `ExecutionRoleArn`
- `src/soibill/forensics/thresholds.json` — the shipped Threshold_Store file written by notebook 06b, one entry per Domain with `tile_policy`, locked on the validation split
- `src/soibill/forensics/runtime_plan.json` and `src/soibill/forensics/inference_contract.json` — runtime settings and the ONNX input/output contract

## Architecture

### Request flow

```mermaid
sequenceDiagram
    participant Orchestrator
    participant Handler as Forensics_Handler
    participant Prep as Input_Preparer
    participant S3 as Upload_Bucket
    participant Model as Forensics_Model
    participant Heatmap as Heatmap_Builder
    participant Scorer as Field_Scorer / Image_Scorer
    participant Thresholds as Threshold_Store
    participant Meta as Meta_Extractor

    Orchestrator->>Handler: image_key, image_size, domain, fields (5 Scored_Field)
    alt env vars missing/empty
        Handler-->>Orchestrator: {"error_code": "CONFIG_ERROR"}
    else request malformed (1.2)
        Handler-->>Orchestrator: ForensicsResult (INVALID_INPUT, all scores null)
    else request well-formed
        Handler->>S3: get_object(image_key)
        alt object missing or undecodable
            Handler-->>Orchestrator: ForensicsResult (INVALID_INPUT)
        else decoded
            Handler->>Meta: extract(image bytes)
            Meta-->>Handler: ImageMeta
            Handler->>Prep: prepare(image, model_input_size)
            alt downscaled size != declared image_size
                Handler-->>Orchestrator: ForensicsResult (INVALID_INPUT)
            else sizes agree
                Prep-->>Handler: tiles (model input, SRM channel if applicable)
                Handler->>Thresholds: load(domain)
                alt Threshold_Store missing/invalid/no domain entry
                    Handler-->>Orchestrator: ForensicsResult (MODEL_UNAVAILABLE / THRESHOLDS_UNAVAILABLE)
                else thresholds OK
                    Handler->>Model: run(tiles)
                    alt load/runtime error, NaN/Inf, timeout, partial-tile failure
                        Handler-->>Orchestrator: ForensicsResult (MODEL_UNAVAILABLE / <cause>)
                    else Pixel_Score_Map ready
                        Model-->>Handler: Pixel_Score_Map (stitched, cropped)
                        Handler->>Heatmap: build_and_store(Pixel_Score_Map)
                        alt S3 write fails/slow
                            Heatmap-->>Handler: heatmap_key=null, flag HEATMAP_NOT_STORED
                        else stored
                            Heatmap-->>Handler: heatmap_key
                        end
                        Handler->>Scorer: score(Pixel_Score_Map, fields, thresholds)
                        Scorer-->>Handler: fields[], forensics{}, forensics_status, missing_key_fields, flags
                        Handler-->>Orchestrator: ForensicsResult (OK / PARTIAL / NO_KEY_FIELDS)
                    end
                end
            end
        end
    end
```

### Process boundaries and ownership

- **Forensics_Handler** (`aws/lambda/handler_forensics.py`): env var check (-> `CONFIG_ERROR`), request validation (-> `INVALID_INPUT`), S3 fetch, orchestration of Meta_Extractor / Input_Preparer / Forensics_Model / Heatmap_Builder / Field_Scorer / Image_Scorer, exception containment, `timings_ms` assembly. No scoring math, no tiling math, no ONNX call signature lives here.
- **Input_Preparer** (`forensics/inference.py`): RGB conversion + alpha compositing, division by 255 (no normalization, no SRM: both are inside the ONNX graph), the tile grid (coordinates only — pure function of image size, model input size, overlap), pad-to-model-size / crop-back-to-original. Never writes to storage (Requirement 2.7).
- **Forensics_Model** (`forensics/model.py`): owns the ONNX Runtime session (loaded once at process scope), runs tiles through it, stitches overlapping tile outputs by mean, applies the out-of-range -> sigmoid rule, detects NaN/Inf and short-circuits to `MODEL_UNAVAILABLE`/`INVALID_OUTPUT` without ever calling sigmoid on those values. The tile-grid math and the stitching-by-mean math are pure functions independent of the actual ONNX call, so they are tested without a real session.
- **Heatmap_Builder** (`forensics/heatmap.py`): the pure `v -> round(255*v)` quantization and PNG encoding, plus the S3 key generation (`heatmaps/chk_<random>.png`) and the upload-with-timeout-and-rollback behavior (Requirement 5.3).
- **Field_Scorer** / **Image_Scorer** (`forensics/scoring.py`): pure functions — bbox clip/round, top-5% mean (Forensic_Score), Group_Score construction, Image_Score as the top-0.5% mean of the whole map, `image_key_field` max + tie-break, `above_threshold` boolean logic, `missing_key_fields`/flag derivation. No I/O, no exceptions escape; every function is total over its typed input space.
- **Threshold_Store** (`forensics/threshold.py`): loads and validates the per-Domain threshold file once per execution environment; returns a typed error value (never raises) when the file is missing, unparseable, missing the domain, or out of range.
- **Meta_Extractor** (`forensics/image_meta.py`): computes `ImageMeta` straight from the image bytes, independent of Forensics_Model, so metadata is still available when the model path fails.

### Why this split

The split mirrors bill-reader and ledger-reconcile exactly: everything that varies meaningfully with input and has no network dependency (tiling geometry, stitching, quantization, top-5% mean, monotonicity, Group_Score/Image_Score max-and-tie-break, threshold comparison, ImageMeta derivation, JSON round-trip) lives in pure modules under `forensics/` and is the target of Hypothesis properties. The only genuinely stateful/I-O-bound pieces are the ONNX session inside `Forensics_Model` and the S3 calls inside `Heatmap_Builder`/`Forensics_Handler`, both of which are mocked for property tests and exercised with 1-3 concrete examples against the real exported model and a real (or LocalStack-equivalent) bucket for integration tests. This is what makes Requirement 20.14's mocking boundary ("mock S3 and the ONNX session for PBT, 1-3 integration examples for the real path") directly satisfiable: only `model.py` imports an ONNX Runtime session object, and only `heatmap.py`/`handler_forensics.py` import an S3 client.

## Components and Interfaces

### `Input_Preparer` (`forensics/inference.py`)

```python
@dataclass(frozen=True)
class Tile:
    x: int
    y: int               # top-left corner in Prepared_Image pixel coordinates
    width: int
    height: int           # always == model input size (post zero-pad)
    pad_right: int         # zero-padding applied on this tile, for crop-back bookkeeping
    pad_bottom: int

def to_rgb(image: Image) -> Image: ...                 # alpha composited on white, per 2.1
def build_model_input(tiles_rgb: np.ndarray) -> np.ndarray: ...
    # uint8 HxWx3 tiles -> float32 n x 3 x 512 x 512 in 0..1 (Inference_Contract); no mean/std, no SRM

def compute_tile_grid(width: int, height: int, model_size: int, overlap: int) -> list[Tile]: ...
    # pure geometry: step = model_size - overlap (>= 1); last tile in each axis is
    # pulled back so it still ends exactly at the image edge, then zero-padded only
    # if width/height < model_size; guarantees every pixel covered by >= 1 tile (2.4)

def stitch(tile_outputs: list[tuple[Tile, np.ndarray]], width: int, height: int) -> np.ndarray: ...
    # overlapping pixels combined by mean (2.5); output cropped to (height, width) (2.6)

def pad_to_model_size(image: np.ndarray, model_size: int) -> np.ndarray: ...   # zero pad right/bottom
```

`compute_tile_grid` and `stitch` are pure functions of integers/arrays and are the direct target of the tiling-coverage and overlap-averaging properties below; no image decoding or ONNX call is needed to test them.

### `Forensics_Model` (`forensics/model.py`)

```python
class ModelFailure(Enum):
    LOAD_ERROR = "LOAD_ERROR"
    RUNTIME_ERROR = "RUNTIME_ERROR"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    TIMEOUT = "TIMEOUT"

_SESSION: InferenceSession | None = None   # process-global, loaded once (3.4)

def get_session(model_path: str) -> InferenceSession | ModelFailure: ...
def model_version(session: InferenceSession) -> str | None: ...   # from ONNX metadata

def run_tiles(session: InferenceSession, tiles: list[tuple[Tile, np.ndarray]],
              *, per_tile_timeout_s: float, total_timeout_s: float = 3.0) \
        -> list[tuple[Tile, np.ndarray]] | ModelFailure: ...
    # any single tile failure (OOM/timeout/runtime error) fails the WHOLE call (10.4)

def postprocess(raw: np.ndarray) -> np.ndarray | ModelFailure: ...
    # NaN/Inf anywhere -> ModelFailure.INVALID_OUTPUT, sigmoid NOT applied (3.3)
    # else: elementwise sigmoid of the logits of every tile, before merging (3.2)
    # else: returned unchanged
```

`postprocess` is the pure function under test for Property 7 below: it never touches the session, so arbitrary raw float arrays (including NaN/Inf) can be generated directly.

### `Heatmap_Builder` (`forensics/heatmap.py`)

```python
def quantize(pixel_score_map: np.ndarray) -> np.ndarray:  # uint8, v -> round(255*v) (4.2)
    ...

def encode_png(quantized: np.ndarray) -> bytes: ...        # lossless (4.5)

def generate_key(image_key: str) -> str: ...
    # "heatmaps/chk_<random>.png", <random> from a CSPRNG, >= 128 bits, never derived
    # from or containing image_key (5.1)

def store(bucket: str, key: str, png_bytes: bytes, *, timeout_s: float = 3.0) \
        -> Literal["stored"] | Literal["failed"]: ...
    # on failure/timeout: caller sets heatmap_key=null, flags += ["HEATMAP_NOT_STORED"],
    # and deletes any partially-written object at key (5.3)
```

### `Field_Scorer` / `Image_Scorer` (`forensics/scoring.py`)

```python
SCORED_FIELDS = ("amount_vnd", "datetime", "txn_id", "receiver_name", "receiver_account_last4")
KEY_FIELD_GROUPS = ("amount_vnd", "datetime", "txn_id", "receiver")   # fixed tie-break order

@dataclass(frozen=True)
class ClippedBbox:
    x_min: int
    y_min: int
    x_max: int   # exclusive
    y_max: int   # exclusive

def clip_bbox(bbox: list[float] | None, width: int, height: int) -> ClippedBbox | None: ...
    # floor(x_min), floor(y_min), ceil(x_max), ceil(y_max), then clip to [0,width)/[0,height);
    # None when input bbox is None or clipped box is empty (6.2, 7.1, 7.7)

def usable_bbox(bbox: list[float] | None, status: str, width: int, height: int) -> ClippedBbox | None: ...
    # None unless status == "READ" and clip_bbox(...) is non-empty

def forensic_score(pixel_score_map: np.ndarray, bbox: ClippedBbox | None) -> float | None: ...
    # None if bbox is None; else mean of the top ceil(0.05*n) values inside bbox,
    # rounded to 4 dp AFTER the mean (6.1, 6.3)

def missing_cause(request_bbox: list[float] | None, status: str, clipped: ClippedBbox | None) \
        -> Literal["FIELD_BBOX_MISSING", "FIELD_BBOX_OUT_OF_IMAGE"] | None: ...

def group_score(scores: dict[str, float | None]) -> dict[str, float | None]: ...
    # amount_vnd/datetime/txn_id pass through; receiver = max of the two receiver
    # fields among those non-null, or None if both are null (8.2)

def image_score(pmap: np.ndarray) -> float: ...
    # mean of the top max(1, floor(0.005 * pmap.size)) values, rounded to 4 decimals (8.1-8.4)

def image_key_field(groups: dict[str, float | None]) -> str | None: ...
    # (Image_Score, image_key_field); None/None iff every group is None (7.2, 8.1, 8.3, 8.5-8.6);
    # ties broken by KEY_FIELD_GROUPS order

def above_threshold(score: float | None, threshold: float) -> bool | None: ...
    # None if score is None, else score >= threshold; never False-for-null (9.5-9.6)

def forensics_status(groups: dict[str, float | None]) -> Literal["OK", "PARTIAL", "NO_KEY_FIELDS"]: ...
def missing_key_fields(groups: dict[str, float | None]) -> list[str]: ...   # fixed order (7.3-7.4, 7.6)
```

`clip_bbox`/`usable_bbox`/`forensic_score`/`group_score`/`image_score`/`above_threshold` are each pure functions over small, fully-typed input spaces (arrays, bboxes, dict-of-5-floats-or-None), making them ideal Hypothesis targets independent of any model or S3 call.

### `Threshold_Store` (`forensics/threshold.py`)

```python
class ThresholdError(Enum):
    FILE_MISSING = "FILE_MISSING"
    FILE_INVALID = "FILE_INVALID"
    DOMAIN_MISSING = "DOMAIN_MISSING"
    VALUE_OUT_OF_RANGE = "VALUE_OUT_OF_RANGE"

@dataclass(frozen=True)
class DomainThresholds:
    field_threshold: float
    image_threshold: float
    pixel_threshold: float

def load(path: str, domain: str) -> DomainThresholds | ThresholdError: ...
def check_not_stale(lock_date: date, test_run_date: date, filename: str) -> None | str: ...
    # returns an error message naming filename+both dates when lock_date > test_run_date (9.8);
    # used by the Evaluation_Harness, not by the request path
```

### `Meta_Extractor` (`forensics/image_meta.py`)

```python
@dataclass(frozen=True)
class ImageMeta:
    width: int
    height: int
    format: Literal["PNG", "JPG"]
    matches_phone_screen: bool
    jpeg_recompression_count: int | None    # 0-5, or null for PNG/unestimable
    exif_present: bool
    exif_software: str | None                 # <= 64 chars, or null

def extract(image_bytes: bytes) -> ImageMeta: ...   # never raises (11.9); never calls Forensics_Model (11.10)
def _detect_format(image_bytes: bytes) -> Literal["PNG", "JPG"]: ...          # by content, not filename (11.2)
def _matches_phone_screen(width: int, height: int, resolutions: list[tuple[int, int]]) -> bool: ...
def _estimate_jpeg_recompression(image_bytes: bytes) -> int | None: ...       # capped at 5 (11.4-11.5)
def _extract_exif(image_bytes: bytes) -> tuple[bool, str | None]: ...          # Software tag only (11.6-11.8)
```

### `Forensics_Handler` (`aws/lambda/handler_forensics.py`)

```python
def handler(event, context) -> dict: ...

def _check_required_env() -> list[str]: ...   # AWS_REGION, UPLOAD_BUCKET, FORENSICS_MODEL_PATH, GLOBAL_SEED
def _validate_request(body: dict) -> ValidationError | ValidatedRequest: ...
def _build_invalid_result(reason: str) -> dict: ...    # 9 keys, all score fields null
def _build_unavailable_result(cause: str, image_meta: dict | None, timings_ms: dict) -> dict: ...
def _build_config_error() -> dict: ...                   # the single-key {"error_code": "CONFIG_ERROR"} shape
```

The handler is a straight-line try/except sequence per stage — env check, request validation, S3 fetch + size check, threshold load, model run, heatmap store, scoring — mirroring `Reader_Handler`'s and `Ledger_Handler`'s shape: a catch-all exception guard still returns a structurally valid `ForensicsResult`, never raises out of `handler` (Requirement 1.7, 10.6), except for the one deliberate early exit on `CONFIG_ERROR`.

## Data Models

### `ForensicsResult` (JSON, the Requirement 12 interface)

```json
{
  "fields": [
    {"name": "amount_vnd", "bbox": [10, 90, 150, 110], "forensic_score": 0.0421, "above_threshold": false},
    {"name": "datetime", "bbox": [10, 10, 180, 30], "forensic_score": 0.0138, "above_threshold": false},
    {"name": "txn_id", "bbox": [10, 180, 140, 200], "forensic_score": 0.7820, "above_threshold": true},
    {"name": "receiver_name", "bbox": null, "forensic_score": null, "above_threshold": null},
    {"name": "receiver_account_last4", "bbox": [10, 150, 100, 170], "forensic_score": 0.0512, "above_threshold": false}
  ],
  "forensics": {
    "image_score": 0.7820,
    "heatmap_key": "heatmaps/chk_9f3a1c7b2e4d4a0b8c6f1a2b3c4d5e6f.png",
    "image_key_field": "txn_id",
    "image_threshold": 0.65,
    "image_above_threshold": true
  },
  "forensics_status": "PARTIAL",
  "missing_key_fields": ["receiver"],
  "flags": ["FIELD_BBOX_MISSING:receiver_name"],
  "image_meta": {
    "width": 1080, "height": 2340, "format": "PNG", "matches_phone_screen": true,
    "jpeg_recompression_count": null, "exif_present": false, "exif_software": null
  },
  "model_version": "soibill-seg-2024-11-20",
  "domain": "soibill_vn_synthetic",
  "timings_ms": {"load": 0, "meta": 6, "inference": 180, "score": 4, "store": 22, "total": 212}
}
```

Notes tying this to Requirement 12:

- Exactly nine top-level keys: `fields`, `forensics`, `forensics_status`, `missing_key_fields`, `flags`, `image_meta`, `model_version`, `domain`, `timings_ms` (12.1).
- `fields` always has exactly 5 entries, fixed order `amount_vnd`, `datetime`, `txn_id`, `receiver_name`, `receiver_account_last4` (12.2), independent of `forensics_status` — the terminal-status builder constructs all five as null-scored when the pipeline stops early.
- `forensics.image_key_field` is one `Key_Field_Group` name or `null`, and is `null` exactly when `forensics.image_score` is `null` (12.3, 8.5-8.6).
- `forensics.image_threshold` is `null` only for `INVALID_INPUT` or when the Threshold_Store is unavailable (12.3) — distinct from the per-field `above_threshold`, which is `null` whenever the matching score is `null`.
- `model_version` is `null` exactly when no model session was loaded for this request (10.2); otherwise the `model` value of `runtime_plan.json` (3.7).
- `MODEL_UNAVAILABLE`/`INVALID_INPUT` still return all nine keys with every field/`forensics` score null (12.5, 10.1-10.2) — only `CONFIG_ERROR` returns the single-key `{"error_code": "CONFIG_ERROR"}` shape instead (5.4, 14.6), which criteria 12.1-12.4 and 12.6 do not apply to.
- `timings_ms` always has exactly `load`, `meta`, `inference`, `score`, `store`, `total`, each a non-negative integer, with `total >= max(the other five)` (12.6).
- No key or string value contains RECEIVED/NOT_FOUND/TAMPERED_SUSPECTED, "fake bill", "scam" or "fraud" (13.1, 13.3); no pixel array, image content, account number or person name appears anywhere (12.9).
- JSON round-trip is a property obligation on the serializer, preserving the `fields` list order and types (12.8).

### `ImageMeta` (JSON, the Requirement 11 interface)

```json
{
  "width": 1080,
  "height": 2340,
  "format": "JPG",
  "matches_phone_screen": true,
  "jpeg_recompression_count": 1,
  "exif_present": true,
  "exif_software": "SamsungCamera 14.0"
}
```

Exactly these seven keys (11.1); `width`/`height` are the pre-downscale pixel size (11.2); `jpeg_recompression_count` is `null` for PNG or when unestimable (11.5); `exif_software` is capped at 64 characters or `null` (11.6-11.7); no other EXIF tag (GPS, serial number, owner) is ever copied in (11.8).

### Threshold_Store file (`src/soibill/forensics/thresholds.json`)

```json
{
  "locked_on": "2024-11-18",
  "global_seed": 42,
  "validation_split_file": "data/splits/val.txt",
  "domains": {
    "soibill_vn_synthetic": {"field_threshold": 0.55, "image_threshold": 0.65, "pixel_threshold": 0.50},
    "real_phone_screenshot": {"field_threshold": 0.60, "image_threshold": 0.70, "pixel_threshold": 0.50},
    "document_scan": {"field_threshold": 0.60, "image_threshold": 0.68, "pixel_threshold": 0.50}
  }
}
```

One entry per Domain, each threshold a real number in `[0.0, 1.0]`, plus `locked_on`, `global_seed` and `validation_split_file` for traceability (9.1). `Threshold_Store.load` rejects (returns `ThresholdError`, never raises or substitutes a default) a missing file, invalid JSON, a missing domain key, or any threshold outside `[0.0, 1.0]` (9.7).

### Internal types (not serialized directly)

| Type | Fields | Produced by | Consumed by |
|---|---|---|---|
| `Tile` | `x, y, width, height, pad_right, pad_bottom` | `Input_Preparer.compute_tile_grid` | `Forensics_Model.run_tiles`, `Input_Preparer.stitch` |
| `ClippedBbox` | `x_min, y_min, x_max, y_max` | `Field_Scorer.clip_bbox` | `Field_Scorer.forensic_score` |
| `DomainThresholds` | `field_threshold, image_threshold, pixel_threshold` | `Threshold_Store.load` | `Field_Scorer.above_threshold`, `Image_Scorer.above_threshold` |

### Configuration (`src/soibill/config.py`)

Adds `FORENSICS_MODEL_PATH`, the tiling constants `MODEL_INPUT_SIZE` and `TILE_OVERLAP_PX` (default 32, must stay >= 32 per 2.4), and `PHONE_SCREEN_RESOLUTIONS` (a list of `(width, height)` pairs). `_check_required_env` in `handler_forensics.py` validates `AWS_REGION`, `UPLOAD_BUCKET`, `FORENSICS_MODEL_PATH`, `GLOBAL_SEED` are present and non-empty (14.6), logging only the missing variable names.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Malformed requests never reach the model

For all requests obtained by mutating a valid request in any one way from Requirement 1.2 (missing key, non-positive/non-integer `image_size` value, `domain` outside the three Domain values, a missing Scored_Field key, a missing `bbox`/`status`, `status` not READ/UNREADABLE, or `bbox` neither null nor exactly four finite numbers), the result has `forensics_status = INVALID_INPUT` and Forensics_Model is never called.

**Validates: Requirements 1.2, 20.9**

### Property 2: Undecodable images never reach the model

For all byte strings that are not a valid PNG or JPG (including truncated and empty byte strings) and for all requests naming an `image_key` not present in the mocked bucket, the result has `forensics_status = INVALID_INPUT` and Forensics_Model is never called.

**Validates: Requirements 1.3**

### Property 3: Downscaling preserves the long side and the aspect ratio

For all positive integer width/height pairs with the long side greater than 2000, downscaling to the rule of Requirement 1.4 produces a long side exactly equal to 2000 and a short side within 1 pixel of `round(short_side * 2000 / long_side)`.

**Validates: Requirements 1.4**

### Property 4: Declared size mismatch is always rejected

For all decoded images and all `image_size` values in the request that differ from the actual Prepared_Image width/height, the result has `forensics_status = INVALID_INPUT` and Forensics_Model is never called.

**Validates: Requirements 1.5**

### Property 5: Tiling covers every pixel with bounded overlap and overlapping scores are averaged

For all image width/height pairs from 1 to 2000 pixels and all model input sizes and overlaps (overlap at least 32 and less than the model input size), the union of all tiles returned by `compute_tile_grid` covers every pixel of the image at least once, and for any synthetic per-tile score array, every pixel covered by more than one tile equals the arithmetic mean of the per-tile raw values at that pixel after `stitch`.

**Validates: Requirements 2.4, 2.5, 20.4**

### Property 6: Padding below the model input size round-trips through crop

For all Prepared_Image sizes smaller than the model input size in width or height, `pad_to_model_size` followed by cropping back to the original size returns an array identical to the original (shape and values).

**Validates: Requirements 2.6**

### Property 7: Model output post-processing never fabricates a score

For all raw logit arrays containing at least one NaN or infinite value, `postprocess` returns `ModelFailure.INVALID_OUTPUT` and does not apply the sigmoid transform to any value. For all finite raw logit arrays, `postprocess` returns the elementwise sigmoid, with every output value in `[0.0, 1.0]` and the same shape as the input.

**Validates: Requirements 3.1, 3.2, 3.3, 20.1**

### Property 8: Repeated runs are bit-identical (determinism)

For all images, running the mocked model pipeline twice with the same raw output array, the same Threshold_Store and the same inputs produces identical `Pixel_Score_Map` values, identical field/image scores, and identical decoded Heatmap pixel values, with `timings_ms` and `heatmap_key` excluded from the comparison.

**Validates: Requirements 3.8, 20.7**

### Property 9: Heatmap quantization round-trips within 0.5/255 and preserves field ranking

For all `Pixel_Score_Map` arrays with values in `[0.0, 1.0]`, every decoded Heatmap pixel equals `round(255*v)` and satisfies `|v - decoded/255| <= 0.5/255` after a lossless PNG encode/decode round-trip; and for any set of Scored_Field bboxes, the field with the highest `Forensic_Score` has a maximum Heatmap pixel value inside its bbox greater than or equal to the maximum Heatmap pixel value inside every other field's bbox.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 20.10**

### Property 10: Heatmap key format and uniqueness

For all 200+ generated heatmap keys (across varying `image_key` inputs), every key matches `heatmaps/chk_<random>.png`, no two generated keys collide, and no generated key contains the `image_key` string or any substring of it longer than 3 characters.

**Validates: Requirements 5.1**

### Property 11: Storage failure never changes scores or status

For all computed field/image scores and all injected S3 failure modes (error, timeout) on the heatmap upload, the result has `heatmap_key = null`, `"HEATMAP_NOT_STORED"` present in `flags`, every other field of the result (scores, `forensics_status`, `image_meta`) identical to the no-failure run on the same inputs, and no object left behind at the attempted key.

**Validates: Requirements 5.3**

### Property 12: Forensic_Score is the top-5% mean, always in range, and the single source of ranking

For all `Pixel_Score_Map` arrays and all non-empty clipped bboxes, `forensic_score` equals the mean of the highest `ceil(0.05*n)` values inside the bbox (n = pixel count), is a real number in `[0.0, 1.0]` rounded to 4 decimal places with rounding applied after the mean, and equals `v` whenever every pixel inside the bbox has the same value `v`.

**Validates: Requirements 6.1, 6.2, 6.3, 6.5, 20.1, 20.11**

### Property 13: Field scoring is monotonic (metamorphic)

For all pairs of `Pixel_Score_Map` arrays `A` and `B` of the same shape where every value of `B` is greater than or equal to the matching value of `A`, `forensic_score(B, bbox) >= forensic_score(A, bbox)` for every fixed bbox.

**Validates: Requirements 6.4, 20.3**

### Property 14: Field scoring is independent per field and ignores non-geometric attributes

For all Pixel_Score_Maps and sets of Scored_Field bboxes, removing or nulling one field's bbox does not change the computed `forensic_score` of any other field; and for any two Scored_Field inputs sharing the same bbox but differing in `value`/`line_id`/text, `forensic_score` is identical.

**Validates: Requirements 6.6, 6.7**

### Property 15: Missing-field causes are classified and echoed correctly

For all combinations of per-field causes (null bbox, `status != READ`, or a bbox that clips to empty), `forensic_score` and `above_threshold` are `null` for that field, the returned `bbox` equals the unclipped request value, and `flags` contains exactly `FIELD_BBOX_MISSING` for a null/non-READ cause or `FIELD_BBOX_OUT_OF_IMAGE` for an out-of-image cause, named per field independently of whether that field's group still has a score.

**Validates: Requirements 7.1, 7.5, 7.7**

### Property 16: forensics_status and missing_key_fields follow exactly from the count of present key groups

For all combinations of 0 to 4 present `Key_Field_Group` scores, `forensics_status` is `NO_KEY_FIELDS` when 0 are present, `PARTIAL` when 1 to 3 are present (with `missing_key_fields` listing exactly the absent groups in fixed order), and `OK` when all 4 are present (with `missing_key_fields = []` and no `FIELD_BBOX_MISSING` flag for a key group).

**Validates: Requirements 7.3, 7.4, 7.6**

### Property 17: Image_Score is the top-0.5% mean of the whole map and ignores field boxes

For all Pixel_Score_Map arrays with values in `[0.0, 1.0]`, `image_score` equals the mean of the highest `max(1, floor(0.005 * N))` values rounded to 4 decimal places, lies between the mean and the maximum of the map, and is identical for every bbox set (including all-null bboxes). `image_key_field` is `None` exactly when every Key_Field_Group score is `None`.

**Validates: Requirements 7.2, 8.1, 8.3, 8.4, 20.2, 20.8**

### Property 18: receiver Group_Score and image_key_field tie-break are deterministic

For all pairs of `receiver_name`/`receiver_account_last4` Forensic_Scores (each present or absent independently), the `receiver` Group_Score equals the larger of the two present values, or `None` if both are absent; and for all combinations of Group_Scores including exact ties, `image_key_field` is the first group achieving the maximum in the fixed order `amount_vnd`, `datetime`, `txn_id`, `receiver`.

**Validates: Requirements 8.2, 8.5, 8.6**

### Property 19: above_threshold is a pure boolean comparison, never false for a null score

For all scores (a real number in `[0.0, 1.0]` or `None`) and all thresholds in `[0.0, 1.0]`, `above_threshold` is `None` when the score is `None`, and otherwise equals `score >= threshold`.

**Validates: Requirements 9.5, 9.6, 20.1**

### Property 20: A broken Threshold_Store never falls back to a default

For all injected Threshold_Store failures (file missing, invalid JSON, domain key absent, a threshold outside `[0.0, 1.0]`), loading returns a `ThresholdError` and the resulting `ForensicsResult` has `forensics_status = MODEL_UNAVAILABLE` with cause `THRESHOLDS_UNAVAILABLE`, every score, every `above_threshold` and `heatmap_key` equal to `null`.

**Validates: Requirements 9.7, 10.1**

### Property 21: Model/tile failures always yield a total, never a partial, MODEL_UNAVAILABLE

For all injected failure causes (ONNX load error, runtime error, NaN/Inf output, total timeout, or a forced failure on any non-empty subset of tiles), the result has `forensics_status = MODEL_UNAVAILABLE`, every `forensic_score`, `above_threshold`, `image_score` and `heatmap_key` equal to `null`, `model_version = null` when no session was loaded, and all nine top-level `ForensicsResult` keys are still present with `image_meta`/`timings_ms` populated whenever the image had already been decoded.

**Validates: Requirements 10.1, 10.2, 10.3, 10.4, 20.1**

### Property 22: ForensicsResult always has the fixed shape, and CONFIG_ERROR always has the single-key shape

For all request/failure combinations (valid, `INVALID_INPUT`, `MODEL_UNAVAILABLE`, `OK`/`PARTIAL`/`NO_KEY_FIELDS`), the returned object has exactly the nine keys of Requirement 12.1 with `fields` containing exactly 5 entries in fixed order and `forensics_status` equal to one `Forensics_Status` value; and for all combinations of missing/empty required environment variables, the returned object has exactly the single key `error_code = "CONFIG_ERROR"`.

**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 14.6**

### Property 23: timings_ms is internally consistent

For all per-stage duration values (each a non-negative integer), the assembled `timings_ms` has exactly the keys `load`, `meta`, `inference`, `score`, `store`, `total`, and `total` is greater than or equal to the maximum of the other five.

**Validates: Requirements 12.6**

### Property 24: ForensicsResult and ImageMeta JSON round-trip

For all valid `ForensicsResult` and `ImageMeta` objects constructed by the generator, `deserialize(serialize(x)) == x`, including the order and types of the `fields` list.

**Validates: Requirements 12.8, 11.11, 20.5, 20.6**

### Property 25: No forbidden substrings or leaked personal data anywhere in the output

For all generated `ForensicsResult` objects (including every failure-injection variant above) and every log line captured while producing them, no string value contains RECEIVED, NOT_FOUND, TAMPERED_SUSPECTED (case-sensitive), "fake bill", "scam" or "fraud" (case-insensitive), and no raw account number or person name supplied in a (mocked) `BillReading`-like fixture appears anywhere in the serialized result.

**Validates: Requirements 9.9, 12.9, 13.1, 13.3, 20.12**

### Property 26: Field_Scorer never raises on an out-of-range bbox

For all bbox coordinate values in the range -500 to 3000 (including `x_min >= x_max`, `y_min >= y_max`, and boxes partly or fully outside the image), `forensic_score` either returns a real number in `[0.0, 1.0]` or `None`, and never raises an exception.

**Validates: Requirements 20.9**

### Property 27: ImageMeta fields are derived from content, not the file name, and degrade gracefully

For all images built with an arbitrary file name, `width`/`height`/`format` reflect the actual pre-downscale pixel size and content-detected format, never the file name; `matches_phone_screen` is `true` if and only if `(width, height)` or `(height, width)` is one of `PHONE_SCREEN_RESOLUTIONS`; for JPG images re-saved 0 to 8 times, `jpeg_recompression_count` equals the re-save count capped at 5, and is `null` for PNG input; for images with/without an EXIF block and an arbitrary (including absent, and longer than 64 characters) Software tag value, `exif_present`/`exif_software` follow the truncation/absence rule exactly and no other injected EXIF tag (GPS, serial number) appears in the output; and for corrupted EXIF or JPEG data, `Meta_Extractor` still returns all seven keys with the documented nulls and raises nothing.

**Validates: Requirements 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9**

### Property 28: Missing/empty environment variable combinations are reported by name

For all 1 to 15 non-empty subsets of `{AWS_REGION, UPLOAD_BUCKET, FORENSICS_MODEL_PATH, GLOBAL_SEED}` set to missing or empty, the handler logs exactly the names in that subset (never a value) and returns the `CONFIG_ERROR` shape.

**Validates: Requirements 14.6**

### Property 29: Evaluation harness never permits a second test-split run or a stale threshold lock

For all pairs of (first-run-completed boolean, second-run-attempted boolean), a second test-split run is refused with a non-zero exit and the first run's recorded results are left unchanged whenever a first run has completed. For all pairs of `(lock_date, test_run_date)` with `lock_date > test_run_date`, the Threshold_Store is refused with an error naming the file and both dates.

**Validates: Requirements 16.2, 9.8**

### Property 30: Evaluation harness reports NOT_AVAILABLE instead of guessing

For all `data/metrics/*.json` fixtures that are empty, not valid JSON, or missing a key needed for a specific report line, the Evaluation_Harness marks only that line `NOT_AVAILABLE` naming the missing key or file-level cause, never substitutes a default or estimated value, and still produces every other report line.

**Validates: Requirements 16.8**

### Reflection on property consolidation

- Requirements 7.2, 8.1, 8.2, 8.3 and 20.2 all describe the same top-0.5% Image_Score computation from different angles (independence from boxes, range/rounding, top-k invariant); they are merged into Property 17 (plus the receiver-specific sub-rule in Property 18) rather than stated four times with the same generator.
- Requirements 4.2, 4.4, 4.5 and 4.6 (the 8-bit mapping, the quantization round-trip, lossless PNG, and "no drawn overlay") are all consequences of one quantization function tested end-to-end through an actual PNG encode/decode; a passing round-trip bound already implies no extra marks were drawn, so these are merged into Property 9 together with the field-ranking consistency check of 4.3, since both read the same Heatmap array.
- Requirements 10.1, 10.2 and 10.3 (stop-and-null-everything, still-return-image-meta-and-nine-keys, never-substitute-a-default-score) describe one containment behavior under failure; they are merged into Property 21 together with the partial-tile rule of 10.4, since all four assertions are checked against the same set of injected failure fixtures.
- Requirements 12.1 through 12.5 (the nine-key shape, the five-entry `fields` list, the `forensics` object shape, the status enum, and the `MODEL_UNAVAILABLE`/`INVALID_INPUT`/`CONFIG_ERROR` shape rules) are merged into one shape property (Property 22), following the same pattern as bill-reader's and ledger-reconcile's structural-shape properties, because testing them separately would re-run the same generator five times for five sub-assertions on the same object.
- Requirements 9.9, 12.9, 13.1 and 13.3 (no verdict words, no leaked PII, no accusatory phrases) are merged into one forbidden-substring/PII property (Property 25) applied uniformly to every generated result and log line, mirroring ledger-reconcile's Property 19.
- A standalone property for "Model_Version is recorded whenever the model ran" (3.7) is not stated separately; it is implied by and checked inside the general shape property (Property 22) and the failure property (Property 21: `model_version = null` iff no session loaded), since 3.7 is a one-line conditional on the same object those properties already construct.
- Requirements 16.1-16.11 and 17-19 are process/reporting rules over real datasets and a trained model (AUC comparisons, per-forgery-type tables, the milestone date check); they are not restated as Hypothesis properties because they do not describe a pure function over a generatable input space — they are covered instead under "Evaluation harness" in the Testing Strategy below, except for the two genuinely pure sub-rules (single-test-run refusal, `NOT_AVAILABLE` reporting), which are Properties 29 and 30.
- Requirement 9.1 (Threshold_Store file structure) and 14.3-14.5/14.8 (env var usage, no hard-coded bucket/thresholds/secrets, IAM scope, no other paid service) are static/schema/infrastructure checks with no meaningfully varying input; they are covered by schema validation and a one-time grep/smoke check in the Testing Strategy, not by Hypothesis.

## Error Handling

| Stage | Failure | Result shape | Notes |
|---|---|---|---|
| Env check | any of `AWS_REGION`/`UPLOAD_BUCKET`/`FORENSICS_MODEL_PATH`/`GLOBAL_SEED` missing/empty | `{"error_code": "CONFIG_ERROR"}` | logs only the missing variable names, no S3/model call (14.6, 5.4) |
| Request validation | missing key, bad `image_size`/`domain`/`fields` shape (1.2) | `INVALID_INPUT`, all scores null | no S3 or model call |
| Image fetch | `image_key` missing in Upload_Bucket, or undecodable bytes | `INVALID_INPUT` within 5s | no model call (1.3) |
| Size check | Prepared_Image size != declared `image_size` | `INVALID_INPUT` | no model call (1.5) |
| Threshold_Store | missing file, invalid JSON, no entry for Domain, out-of-range value | `MODEL_UNAVAILABLE` / `THRESHOLDS_UNAVAILABLE` | all scores/`heatmap_key` null, no default substituted (9.7, 10.1) |
| Forensics_Model | ONNX load error | `MODEL_UNAVAILABLE` / `LOAD_ERROR` | (10.1, 10.5) |
| Forensics_Model | ONNX Runtime raises during inference | `MODEL_UNAVAILABLE` / `RUNTIME_ERROR` | (10.1, 10.5) |
| Forensics_Model | NaN/Inf in output | `MODEL_UNAVAILABLE` / `INVALID_OUTPUT` | sigmoid not applied (3.3, 10.1) |
| Forensics_Model | total run > 20 s, or any one tile times out/OOMs | `MODEL_UNAVAILABLE` / `TIMEOUT` | whole image fails, never partial scores (10.4) |
| Heatmap_Builder | S3 write fails or exceeds 3s | `heatmap_key = null`, flag `HEATMAP_NOT_STORED` | `forensics_status` unaffected, partial object deleted (5.3) |
| Field_Scorer | a Scored_Field's bbox is null, `status != READ`, or clips to empty | that field's `forensic_score`/`above_threshold` = null, flag `FIELD_BBOX_MISSING` or `FIELD_BBOX_OUT_OF_IMAGE` | `bbox` in output echoes the unclipped request value (7.1, 7.5, 7.7) |
| Image_Scorer | 1-3 Key_Field_Group entries missing | `forensics_status = PARTIAL`, `missing_key_fields` lists them | (7.3) |
| Image_Scorer | all 4 Key_Field_Group entries missing | `forensics_status = NO_KEY_FIELDS`, `image_score`/`image_above_threshold` = null, heatmap still built | (7.4) |
| Meta_Extractor | corrupted EXIF or JPEG data | `exif_present=false`/`exif_software=null`, or `jpeg_recompression_count=null`, as applicable; all 7 keys still returned | never raises (11.9) |
| Handler | any uncaught exception | `MODEL_UNAVAILABLE` (or `INVALID_INPUT` if before the model stage) | caught at top level, never raises out of `handler` (1.7, 10.6) |

Every log line that could otherwise carry an account number, name, image content, the Pixel_Score_Map, the Heatmap content, or a bbox paired with a field value is suppressed or routed through the shared `Log_Masker` first (14.1-14.2). `MODEL_UNAVAILABLE` log lines carry only the cause category (`LOAD_ERROR`, `RUNTIME_ERROR`, `INVALID_OUTPUT`, `TIMEOUT`, `THRESHOLDS_UNAVAILABLE`) and no image content (10.5). No `flag`, error message or log line contains "fake bill", "scam" or "fraud" (13.3); user-facing text describes a high score as "suspected edit" and a missing score as "could not be checked" (13.4), and never cites a low Image_Score as proof the image is unedited (13.5).

## Testing Strategy

### Unit tests (examples and edge cases)

- `Input_Preparer`: RGB conversion with full and partial alpha on a few concrete images; one example checking that the model input is RGB divided by 255 with the shape of Inference_Contract; the exact-model-input-size boundary (no tiling needed) and the one-pixel-over boundary (two tiles).
- `Forensics_Model`: session-reuse across two calls in the same process (call-count assertion on the loader), a forced single-tile OOM alongside otherwise-successful tiles (must still fail the whole request), the exact `[0,1]` boundary values `0.0`/`1.0` (no sigmoid applied).
- `Heatmap_Builder`: one example of the S3 write path with a real (mocked) bucket, the exact-3-second timeout boundary, a verification that a partially-written object is deleted after a forced mid-upload failure.
- `Field_Scorer`/`Image_Scorer`: one example per `Ledger`-style terminal status (`OK`, `PARTIAL` with each of the 4 choose-k missing combinations, `NO_KEY_FIELDS`), the `receiver` group tie between `receiver_name` and `receiver_account_last4`, the exact top-5%-count boundary for a bbox of 1 pixel (`ceil(0.05*1) = 1`).
- `Threshold_Store`: one example per `ThresholdError` cause, one example of `check_not_stale` at the exact equal-dates boundary (not stale).
- `Meta_Extractor`: one concrete phone-screen-resolution match and near-miss (swapped orientation), one EXIF Software tag at exactly 64 characters and at 65 characters (truncated/rejected per the rule), one GPS-tag-present fixture asserting it never appears in output or logs.
- `handler_forensics.py`: one example per terminal shape in the Error Handling table above, using a mocked S3 client and a mocked ONNX session; the `CONFIG_ERROR` single-key shape for each of the 4 required environment variables individually missing.

### Property-based tests (Hypothesis)

All 30 properties above are implemented as Hypothesis tests in `tests/forensics/`, one test function per property, `settings(max_examples=100)` or higher, seeded from `GLOBAL_SEED`. Each test is tagged:

```
# Feature: forensics-service, Property N: <property text>
```

Generators:

- `Pixel_Score_Map` arrays: `st.builds(np.array, st.lists(st.lists(st.floats(0.0, 1.0, allow_nan=False), min_size=1, max_size=64), min_size=1, max_size=64))`, plus a dedicated NaN/Inf-injecting strategy for Property 7 and Property 21.
- Image width/height pairs: `st.integers(1, 4000)` for Property 3's downscaling (long side forced > 2000), and `st.integers(1, 2000)` for the tiling grid of Property 5.
- Bbox coordinates: `st.floats(-500, 3000)` for all four coordinates independently for Property 26, and a constrained "valid, non-empty, in-bounds" strategy for Properties 12-15.
- Key_Field_Group score dicts: `st.fixed_dictionaries` over the four groups, each value `st.one_of(st.none(), st.floats(0.0, 1.0))`, used directly by Properties 16-18.
- Environment variable subsets for Property 28: `st.lists(st.sampled_from(REQUIRED_ENV_VARS), min_size=1, unique=True)`.
- JPEG re-save counts for Property 27: `st.integers(0, 8)` applied to a fixed base image via repeated real JPEG re-encoding (to get a genuine double-quantization signal), with a separate corrupted-byte-injection strategy for the graceful-degradation branch.
- `ForensicsResult`/`ImageMeta` fixtures for Property 24: composite strategies building valid objects directly in the result shape, independent of the scoring pipeline, to test the serializer in isolation.
- S3/model failure injection for Properties 2, 11, 20, 21: a mock client/session strategy returning one of `{missing, timeout, service_error, corrupt_response}` independently per call.

Mocking boundary: the ONNX session and the S3 client are always mocked in property tests (Requirement 20.14) — `Forensics_Model.postprocess`, `Input_Preparer.compute_tile_grid`/`stitch`, and every function in `scoring.py`/`threshold.py`/`image_meta.py` are pure and never touch I/O, so the large majority of properties run with no mocking infrastructure at all.

### Integration tests (not property-based)

- 1-3 examples running the real exported ONNX file (from the Kaggle notebook output) through the full pipeline against a handful of fixed bills, checking the pipeline completes and returns a plausible score, per Requirement 20.14.
- Smoke tests for infrastructure: the Lambda container image builds and includes ONNX Runtime and the model file (3.5); the IAM role grants only `s3:GetObject`/`s3:PutObject` on Upload_Bucket objects plus the Lambda's own CloudWatch Logs actions (14.5); no TruFor weights or code anywhere in the container image or `src/soibill/` (3.6); no hard-coded bucket name, threshold value, or secret pattern in `handler_forensics.py`, `scoring.py`, `threshold.py`, or the Threshold_Store file (1.6, 9.4, 14.4); no Bedrock or other paid-service client imported anywhere under `src/soibill/forensics/` (13.2, 14.8); all `ForensicsResult`/`ImageMeta` keys are lowercase snake_case (12.7); the `docs/API.md` schema section exists and matches the Data Models section above (12.10).

### Performance checks

- p95 `timings_ms.total` over exactly 20 measured warm invocations on the validation sample (after >=1 excluded warm-up), nearest-rank method, target <=2000ms (15.1).
- Cold-start invocation (ONNX load + Threshold_Store load + one blank-image warm-up inference) completes within the declared Lambda timeout (<=15s); logged with `cold_start=true` and the startup time, reported separately from the warm-invocation group (15.2-15.3).
- Lambda memory (4096-6144 MB) and timeout (<=15s) declared in `aws/template.yaml`; cost per bill tracked against the <=0.0030 USD target from billed duration x memory on the 20-bill validation sample (15.5, 15.7), inside the workspace's 20 USD AWS budget with 10/16 USD alerts.
- Every finished request logs `timings_ms`, the tile count, and `forensics_status` (15.6).

### Evaluation harness (separate from unit/property tests, per `data/metrics/*.json` and the notebooks in `notebooks/`)

Kiro does not edit the notebooks; the Evaluation_Harness only *reads* their output files (`data/metrics/evaluation-results.json`, `data/metrics/trufor-baseline.json`) and never writes to them or to any notebook (16.7). Each report line looks up its source key(s) in those files; a line whose file is empty/invalid JSON, or whose required key is absent, is marked `NOT_AVAILABLE` naming the missing key or file-level cause instead of being filled with a default or estimated value, while every other line still gets produced (16.8, Property 30).

- H1 (field-level vs whole-image aggregation): read the three AUC values (field-level, whole-image mean, whole-image max) computed by the notebook on the same `Pixel_Score_Map` outputs, print them next to the Reference_Points, and state explicitly when field-level is not the best of the three on the test split, as a negative result (17.1-17.5).
- H2 (fine-tuned model vs TruFor/DocTamper/GPT-4o): read the fine-tuned model's AIForge_Doc test-split AUC and the project's own TruFor_Baseline AUC from `trufor-baseline.json`, print both next to 0.751/0.563/0.509, and state clearly when the fine-tuned model does not beat 0.751 or does not beat TruFor_Baseline by the 27 November milestone — reported as negative results either way, without blocking shipment of the project's own model (18.1-18.5). Also reports pixel-level F1 at the calibrated `pixel_threshold` vs. 0.5, and the Find_It_Again AUC (35 forged / 218 genuine) next to published values (18.6-18.7).
- H3/K1 (generalization drop on the held-out brand Ngân hàng Lúa and Nova-Canvas-generated F2 images): report the held-out-vs-seen AUC gap, marked as negative result K1 whenever the held-out AUC is lower (19.1-19.2).
- K2 (threshold cost): report the catch rate and false-alarm rate at the Locked_Threshold and at the test-optimal (Youden's J) threshold, each as a percentage to 1 decimal place with the image counts behind it; flag a negative result K2 when the Locked_Threshold false-alarm rate exceeds 1% on the test split; the test-optimal threshold is reported for comparison only and is never written back into Threshold_Store (19.3-19.5).
- Per-Forgery_Type table (F1-F4): AUC, catch rate at Locked_Threshold, pixel-level F1 where a mask exists, and image count per row, with any row under 30 edited images marked `LOW_SAMPLE` (19.6-19.7); F4 (raised-amount) reported separately with the share of cases where `amount_vnd` carries the highest Forensic_Score (19.8); the heatmap-higher-inside-`amount_vnd`-bbox check reported as a share over the validation sample (19.9).
- The harness enforces the single-test-run rule (Property 29) and refuses to report a result for a split not named by its governing criterion, or a test-split result before the one permitted run, printing an error naming the criterion and the split (16.1-16.2, 19.10).
- Every dataset README is checked for `GLOBAL_SEED` and a `YYYY-MM-DD` download date before use, and the same `Random_Postprocess` with the same `GLOBAL_SEED` is applied to every genuine and edited image before measurement (16.3-16.4).
- AUC values are always printed to 3 decimal places with the Reference_Points and an explicit higher/equal/lower statement, and with the genuine/edited image counts behind the number (16.5, 16.11); every comparison where Forensics_Service is not better than its baseline is stated plainly as a negative result (16.6); AIForge_Doc, DocTamper and Find_It_Again are labeled non-commercial in the report (16.10); only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa appear in any generated bill image used for evaluation (16.9).
