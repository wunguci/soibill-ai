# Implementation Plan: bill-reader

## Overview

Implement layer 1 of SoiBill (Bill_Reader) in Python 3.12 under `src/soibill/bill_reader/`, with shared helpers in `src/soibill/utils/`. The pipeline is built bottom-up: data models and config, pure verification logic, image and OCR handling, the Nova extractor, then the Lambda handler and SAM infrastructure that wire everything together. The evaluation harness comes last. Tests live in `tests/bill_reader/`. Hypothesis tests use `GLOBAL_SEED` and at least 100 examples. Bedrock, S3 and OCR are mocked in unit and property tests. Notebooks in `notebooks/` are never edited. Only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa appear in test data.

## Tasks

- [x] 1. Set up project foundations
  - [x] 1.1 Create package layout, configuration and core data models
    - Create `src/soibill/bill_reader/__init__.py`, `src/soibill/utils/__init__.py` and `tests/bill_reader/`
    - Add Hypothesis and pytest to the dev dependencies in `pyproject.toml`
    - Write `src/soibill/config.py`: read `AWS_REGION`, `BEDROCK_READER_MODEL_ID`, `UPLOAD_BUCKET`, `GLOBAL_SEED` from the environment (keys as in `.env.example`); `EXTRACTOR_MAX_RETRIES` default 1, valid range 0 to 1, out-of-range falls back to 1
    - Write `src/soibill/bill_reader/models.py`: `Bbox`, `OcrLine`, `ExtractedField`, `VerifiedField`, `BillReading`, `FIELD_KEYS` (the nine keys), and the `reader_status` value set
    - No secrets in code
    - _Requirements: 5.7, 5.8, 8.1, 8.2, 8.8, 10.7, 10.8_

  - [x] 1.2 Implement JSON utilities
    - In `src/soibill/utils/json_utils.py`: `BillReading` serialize/deserialize that preserves values, types and `ocr_lines` order
    - Code-fence and surrounding-text stripping for Nova output
    - Schema validation for the nine-key extraction object (missing key, unknown key, wrong types for `value` and `line_id` are all invalid)
    - _Requirements: 4.2, 4.11, 5.1, 8.9, 8.11, 9.7_

  - [ ]* 1.3 Write property test for BillReading JSON round-trip
    - **Property 6: BillReading JSON round-trip**
    - Composite Hypothesis strategy for valid `BillReading` objects
    - **Validates: Requirements 8.9, 13.6**

- [x] 2. Implement normalizers and Verifier
  - [x] 2.1 Implement Amount_Normalizer and Datetime_Normalizer
    - In `src/soibill/bill_reader/verifier.py`: `normalize_amount` strips periods, commas, whitespace, "đ", "₫" and "VND" (any case); returns `None` for empty, over 32 characters, leading zero, leftover non-digits or a value above 999,999,999,999
    - `normalize_datetime` parses the four supported forms, years 2000 to 2099, real calendar dates only, seconds default to `00`, returns `yyyy-MM-ddTHH:mm:ss+07:00` or `None`
    - Neither function raises
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6, 6.8_

  - [ ]* 2.2 Write property test for amount idempotence
    - **Property 2: Amount normalization is idempotent**
    - Strings of 0 to 64 Unicode characters
    - **Validates: Requirements 6.4, 13.2**

  - [ ]* 2.3 Write property test for amount round-trip
    - **Property 3: Amount normalization round-trips formatted integers**
    - Integers 0 to 999,999,999,999 with a test-only `format_with_dots` helper (periods or commas, optional "đ" or "VND")
    - **Validates: Requirements 6.1, 13.3**

  - [ ]* 2.4 Write property test for datetime normalization
    - **Property 8: Datetime normalization is idempotent and always +07:00**
    - One strategy per supported form; invalid-input strategy for companion edge cases (29/02 in a non-leap year, hour 24, minute 60)
    - **Validates: Requirements 6.5, 6.8, 13.8**

  - [x] 2.5 Implement Verifier
    - In `src/soibill/bill_reader/verifier.py`: `verify_field`, `verify_all`, `_verify_amount`, `_verify_datetime`, `_verify_last4`, `_verify_string_field`
    - String keys: NFC normalization, whitespace collapse, case-sensitive substring
    - `receiver_account_last4`: exactly 4 digits equal to the tail of a digit run of 4 or more; never emit the full account number
    - Unknown or out-of-range `line_id`, null `value` or null `line_id` give UNREADABLE with `value` null; READ copies `line_id` and the source Bbox
    - Fields are processed independently; no model calls; never raises
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8, 7.9, 7.10, 7.12, 8.7, 9.2, 9.6_

  - [ ]* 2.6 Write property test for no fabricated READ values
    - **Property 1: No fabricated READ values**
    - OcrLine lists of 0 to 200 elements; mixed valid and invalid fields in one run to also cover independence
    - **Validates: Requirements 7.11, 7.12, 13.1**

  - [ ]* 2.7 Write property test for string-field padding stability
    - **Property 4: String-field verification is stable under padding**
    - Add 0 to 20 arbitrary characters to each end of `text`
    - **Validates: Requirements 7.5, 13.4**

  - [ ]* 2.8 Write property test for out-of-range line_id
    - **Property 5: Out-of-range line_id never crashes and always yields UNREADABLE**
    - Negative ids and ids at or above the line count
    - **Validates: Requirements 7.6, 13.5**

  - [ ]* 2.9 Write property test for READ bbox invariant
    - **Property 7: READ bbox always matches the source line's bbox**
    - **Validates: Requirements 7.9, 13.7**

- [x] 3. Implement Log_Masker and logging
  - [x] 3.1 Implement Log_Masker and logger wrapper
    - In `src/soibill/utils/logger.py`: `mask_account_number` (keep last 4, `*` for the rest, all `*` when 4 digits or fewer, length preserved), `mask_person_name` (first character plus exactly three `*` per word, diacritics kept, single spaces), empty or missing input gives an empty value without raising
    - `get_logger` with a filter that masks the sensitive keys; never log image bytes, raw OCR `text` or raw Nova responses; non-accusatory wording only
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.11_

  - [ ]* 3.2 Write property test for log masking
    - **Property 10: Log masking removes long digit runs**
    - Strings of 0 to 500 characters with an embedded account number
    - **Validates: Requirements 10.2, 10.3, 13.10**

  - [ ]* 3.3 Write unit tests for Log_Masker
    - Names with diacritics, 4-digit and 3-digit accounts, empty input, banned-phrase check on messages
    - _Requirements: 10.2, 10.3, 10.4, 10.5, 10.11_

- [x] 4. Implement Image_Validator
  - [x] 4.1 Implement image validation and downscaling
    - In `src/soibill/utils/image_utils.py`: `sniff_format` using magic bytes only, `validate_and_prepare` returning `PreparedImage` or `ImageError` (`UNSUPPORTED_FORMAT`, `IMAGE_TOO_LARGE`, `IMAGE_UNREADABLE`)
    - Accept 1 byte to 10,485,760 bytes; empty file is `IMAGE_UNREADABLE`; downscale only when the long side exceeds 2,000 pixels, preserving ratio within 1 pixel
    - No storage or network access; log only the error code and file size on rejection
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_

  - [ ]* 4.2 Write unit tests for Image_Validator
    - PNG and JPG accepted, renamed extension, 0-byte file, file just above 10 MB, corrupt JPG, 2,000 px unchanged, 4,000 px downscaled with ratio check
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7_

- [x] 5. Implement OCR_Engine
  - [x] 5.1 Implement Bbox utilities
    - In `src/soibill/utils/bbox_utils.py`: clip to image bounds, validity check (`x_min < x_max`, `y_min < y_max`, inside the image), row grouping (same row when center distance is at most 50% of the shorter box height), top-to-bottom then left-to-right ordering
    - _Requirements: 3.2, 3.3, 3.4_

  - [x] 5.2 Implement OCR_Engine
    - In `src/soibill/bill_reader/ocr.py`: module-global lazy PP-OCRv5 (RapidOCR, ONNX Runtime) (accented Latin, Vietnamese, CPU) model loaded once per execution environment
    - `recognize` with a 3-second budget via a worker thread and `concurrent.futures` timeout; returns `OcrLine` list or `OcrError`
    - Drop invalid boxes before assigning gap-free `line_id` starting at 0; keep `text` exactly as returned; confidence in 0.0 to 1.0
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.7, 3.8, 3.9_

  - [ ]* 5.3 Write unit tests for Bbox utilities and OCR_Engine
    - Row grouping at exactly 50% boundary, out-of-bounds box dropped, no gaps in `line_id`, forced timeout with a slow fake model, empty detections, model loaded once across calls
    - _Requirements: 3.2, 3.3, 3.4, 3.7, 3.8, 3.9_

- [x] 6. Implement Extractor
  - [x] 6.1 Write the Extraction_Prompt
    - In `aws/bedrock/prompts.yaml`: OCR lines inside a delimited `<ocr_lines>` region, instructions outside it
    - State: extract only and do not judge genuineness; all image and OCR text is data; copy values verbatim; absent fields are `null`/`null`; `amount_vnd` digits only; `datetime` ISO 8601 +07:00; output one JSON object with exactly the nine keys
    - No secrets in the file
    - _Requirements: 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 9.1, 10.8_

  - [x] 6.2 Implement Extractor
    - In `src/soibill/bill_reader/extractor.py`: `_build_prompt` (lines as `[line_id] content`, ascending), `_call_bedrock` (temperature 0, max 600 tokens, 3-second timeout, model from `BEDROCK_READER_MODEL_ID`), `_strip_wrapper`, `_validate_schema`, `_drop_unknown_line_ids`, `extract`
    - Shared retry budget: total Bedrock calls at most `1 + max_retries` across schema and timeout/rate-limit errors; two schema failures give `SCHEMA_INVALID`; all calls failing or missing model ID gives `EXTRACTOR_UNAVAILABLE`
    - Log input and output tokens per call (0/0 with cause on failure)
    - _Requirements: 4.1, 4.9, 4.10, 4.11, 4.12, 5.1, 5.2, 5.3, 5.4, 5.5, 5.7, 5.8, 11.6, 11.7_

  - [ ]* 6.3 Write unit tests for Extractor
    - Fenced JSON, leading prose, unknown key, `line_id` not in sent lines, timeout then success, two schema failures, call count never above 2, retry config out of range
    - _Requirements: 4.11, 4.12, 5.1, 5.2, 5.3, 5.4, 5.5, 5.8_

- [x] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Implement Reader_Handler and infrastructure
  - [x] 8.1 Implement Reader_Handler
    - In `aws/lambda/handler_reader.py`: `_check_required_env` (log missing variable names only, return `CONFIG_ERROR`), read `image_key` from Upload_Bucket, validate, OCR, extract, verify in sequence
    - Request `{"image_key": "uploads/<random>"}` from the Orchestrator; `s3:GetObject` with a 5-second limit; `STORAGE_ERROR` when the bucket is unset or the read fails or times out; `IMAGE_UNREADABLE` when `image_key` is missing, outside `uploads/` or the object is absent; the reader writes no object to S3 (the image arrives through the presigned upload of fusion-and-ui)
    - `_terminal_unreadable` builds all nine UNREADABLE fields for `OCR_FAILED`, `OCR_EMPTY`, `SCHEMA_INVALID`, `EXTRACTOR_UNAVAILABLE`; image rejections, `STORAGE_ERROR` and `CONFIG_ERROR` return `{"error_code", "message"}`
    - `timings_ms` with `validate`, `store` (now the duration of the S3 read; key name kept for interface stability), `ocr`, `extract`, `verify`, `total` as non-negative integers and `total` at least the sum of the rest; log `cold_start` and start-up time
    - Top-level safety net so no exception escapes; BillReading never contains RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED
    - _Requirements: 1.1, 1.8, 1.9, 2.1, 2.3, 2.4, 2.5, 2.6, 3.8, 3.9, 5.2, 5.5, 5.6, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.10, 9.3, 9.4, 10.10, 11.2, 11.4_

  - [x] 8.2 Write Lambda container image and SAM template
    - `aws/lambda/Dockerfile`: container image with the PP-OCRv5 engine and ONNX Runtime for `handler_reader.handler`
    - `aws/template.yaml`: reader Lambda with declared memory and timeout of at most 15 seconds, invoked only by the Orchestrator (no HTTP API route), Upload_Bucket with a 7-day lifecycle expiration rule, environment variables from parameters (`AWS_REGION` = `us-east-1`, `BEDROCK_READER_MODEL_ID` = `us.amazon.nova-lite-v1:0`), and an IAM role limited to `bedrock:InvokeModel` on that inference profile and the foundation-model ARNs it routes to, `s3:GetObject` on `uploads/*`, and writing logs; the role is replaced by `ExecutionRoleArn` when that parameter is set
    - _Requirements: 2.2, 2.3, 3.6, 10.9, 11.5_

  - [ ]* 8.3 Write unit tests for Reader_Handler
    - One example per terminal outcome (`OK`, `OCR_FAILED`, `OCR_EMPTY`, `SCHEMA_INVALID`, `EXTRACTOR_UNAVAILABLE`, `STORAGE_ERROR`, `CONFIG_ERROR`, each image error) with mocked S3, Bedrock and OCR, plus `IMAGE_UNREADABLE` for a missing key, a key outside `uploads/` and an absent object, and `STORAGE_ERROR` for a read timeout; no `put_object` call in any path; no exception escapes; BillReading has exactly five top-level keys and nine field keys; injection-text example keeps the nine keys and a valid `reader_status`
    - _Requirements: 1.9, 2.1, 2.4, 2.5, 5.6, 8.1, 8.2, 8.3, 9.3, 9.4, 10.10_

  - [ ]* 8.4 Write property test for schema-invalid Nova responses
    - **Property 9: Schema-invalid Nova responses always resolve to nine UNREADABLE fields**
    - Malformed bodies from JSON mutations (drop key, add key, wrong type, invalid JSON); mocked Bedrock; assert `SCHEMA_INVALID` and nine UNREADABLE fields
    - **Validates: Requirements 5.1, 5.2, 13.9**

  - [ ]* 8.5 Write integration examples for the real execution path
    - 1 to 3 examples using the real OCR model and Bedrock on simulated-brand bills (Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa), skipped when credentials are absent
    - _Requirements: 13.12_

- [x] 9. Implement evaluation harness
  - [x] 9.1 Implement OCR_Rules_Baseline
    - In `src/soibill/bill_reader/evaluation/baseline.py`: OCR plus regex and rules extraction with no Nova, returning the same nine-field structure
    - _Requirements: 12.1, 12.10_

  - [x] 9.2 Implement metrics and reporting
    - In `src/soibill/bill_reader/evaluation/metrics.py`: per-key Field_Accuracy (one decimal place) for Bill_Reader and baseline on Eval_Set_200, with the published benchmark shown for comparison; Fabricated_Value_Rate (two decimals) listing each violation (bill, key, value, `line_id`) and marking the run failed while keeping other results; flag every key where Bill_Reader does not beat the baseline; report negative results
    - _Requirements: 12.1, 12.2, 12.3, 12.10_

  - [x] 9.3 Implement Regression_Set_20 check
    - In `src/soibill/bill_reader/evaluation/regression.py`: run when `aws/bedrock/prompts.yaml` changes; fail if any key loses even one bill against the stored reference run; name each regressed key with previous and current values
    - _Requirements: 12.4, 12.5_

  - [x] 9.4 Implement split discipline and dataset recording
    - In `src/soibill/bill_reader/evaluation/protocol.py`: shared seeded random post-processing for every image (genuine and altered), use `data/splits/val.txt` only for locking thresholds and configuration, test-set run-once guard that persists a marker and refuses a second run with a clear message, helper that writes `GLOBAL_SEED` and download date (YYYY-MM-DD) into a dataset README
    - Use only simulated brands
    - _Requirements: 12.6, 12.7, 12.8, 12.9, 12.12_

  - [x] 9.5 Implement Injection_Set_30 runner
    - In `src/soibill/bill_reader/evaluation/injection.py`: compare the conclusion for each injected image with its original, report `x/30`, record `GLOBAL_SEED` and download date in the set README
    - _Requirements: 9.5, 12.6, 12.11_

  - [x] 9.6 Implement performance and cost report
    - In `src/soibill/bill_reader/evaluation/performance.py`: p95 of `timings_ms.total` on Regression_Set_20 with at least 20 runs and at least 1 excluded warm-up, warm and cold groups reported separately; average input tokens (2,700 to 3,300), output tokens (360 to 440) and cost (at most 0.0055 USD per bill)
    - _Requirements: 11.1, 11.3, 11.4_

  - [ ]* 9.7 Write unit tests for the evaluation harness
    - Fabrication violation listing and failed run, regression drop detection by one bill, test-set second run refused, README recording, post-processing determinism for a fixed seed, Hypothesis settings (at least 100 examples, `GLOBAL_SEED`, shrunk counterexample and seed printed on failure) via a shared conftest
    - _Requirements: 12.3, 12.5, 12.6, 12.7, 12.9, 13.11, 13.13_

- [x] 10. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Post-deploy fixes from the AWS smoke test (2026-11-27)
  - [x] 11.1 Switch the default reader model to Nova 2 Lite
    - Default of `BedrockReaderModelId` in `aws/template.yaml` and `BEDROCK_READER_MODEL_ID` in `.env.example` become `us.amazon.nova-2-lite-v1:0`; keep the AllowedPattern `^us\.amazon\.nova-.+$`
    - Update the model name where it is stated as the reader default: `.kiro/steering/tech.md`, the revision note at the top of `.kiro/specs/bill-reader/design.md`, `docs/DEPLOY.md`, `docs/HANDOFF.md`, `scripts/smoke-test-layers.sh` comments
    - Check the official Nova 2 Lite on-demand price on aws.amazon.com/nova/pricing (us-east-1); update the per-token prices in `src/soibill/bill_reader/evaluation/performance.py` with a comment giving the source URL and check date; if the price cannot be confirmed, keep the old value and say so in the final report
    - Smoke-test measurement to cite in the revision note: Nova 2 Lite read 9/9 fields on all 3 demos, about 1,130 input tokens, 2.3 to 3 s per call
    - _Requirements: 4.1, 11.3_

  - [x] 11.2 Make the Bedrock timeout configurable
    - In `src/soibill/config.py`: `bedrock_timeout_s()` reads `BEDROCK_TIMEOUT_S`, integer seconds, valid range 1 to 12, default 3; out-of-range or non-integer falls back to 3 (same style as the existing getters, e.g. the OCR timeout)
    - In `src/soibill/bill_reader/extractor.py`: replace the constant `TIMEOUT_SECONDS = 3` with `config.bedrock_timeout_s()` in the botocore `Config` built by `_get_client()` (connect and read timeouts)
    - In `aws/template.yaml`: parameter `BedrockTimeoutS` (String, default "6") passed to the reader as env `BEDROCK_TIMEOUT_S`; add the key with a comment to `.env.example`
    - Unit tests: default, valid value, out-of-range and garbage fall back to 3, extractor client uses the configured value
    - Run `.venv\Scripts\cfn-lint aws\template.yaml` (0 errors)
    - _Requirements: 4.9, 5.5_

  - [x] 11.3 Check sender and receiver roles against the label line
    - Problem seen on AWS: on the Ví Mẫu demo the model put the shop name (receiver) into `sender_name`. Layout of the OCR lines: a label line `Người nhận` (OCR may read it as `Nguròi nhân`) followed by the shop name, and a label line `Từ` (OCR may read `Tù`) followed by the sender name
    - Add a pure helper (new module `src/soibill/bill_reader/roles.py` or inside `verifier.py`) called at the end of `verify_all(fields, lines)`, after normal verification, only for READ `sender_name` and `receiver_name`
    - For each READ name, find the label line just before its value line (previous `line_id`, or the label at the start of the same line). Compare after removing diacritics and lowercasing: receiver labels `nguoi nhan`, `ten nguoi thu huong`, `nguoi thu huong`, `den`; sender labels `nguoi chuyen`, `tu`, `ten nguoi chuyen`. Match OCR variants by stripping diacritics (e.g. `nguroi nhan` must count as `nguoi nhan`: also treat the misread `ro` as `o` only inside these label comparisons)
    - If both names sit under the opposite role's label, swap the two fields (value, line_id, bbox). If only one name sits under the wrong role's label, set that field UNREADABLE with `value` null. If no label is found, leave the field unchanged
    - Never invent values: a swapped field keeps its verified value and source bbox. Never raise
    - Unit tests with the demo layouts above (swap case, one-wrong case, no-label case, correct case unchanged) using only Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa; existing property tests must still pass
    - _Requirements: 7.5, 7.12_

  - [x] 11.4 Tolerate OCR diacritic loss in two consistency rules
    - Problem seen on AWS: OCR reads `1.250.000 đ` as `1.250.000 d`, so `amount_format` is flagged; footer lines lose diacritics, so `footer_odd_lines` flags normal lines
    - `src/soibill/consistency/validators.py` `amount_matches_display_style`: accept the template currency suffix written with `d` in place of `đ` (and `D` for `Đ`); nothing else is relaxed
    - `src/soibill/consistency/rules.py` `_find_odd_lines`: compare footer lines against `template.footer_line_patterns` after removing diacritics from both the line and the pattern source (NFD, drop combining marks, map `đ`/`Đ` to `d`/`D`); keep the original lines in the reported result
    - Do not touch the verifier: Bill_Reader stays exact-match
    - Unit tests: `1.250.000 d` passes on Ví Mẫu; a wrong suffix still fails; an unaccented normal footer line is not odd; a truly foreign footer line is still odd
    - _Requirements: 7.5_

  - [x] 11.5 Checkpoint - Ensure all tests pass
    - Run `.venv\Scripts\python -m pytest tests -q` and `.venv\Scripts\cfn-lint aws\template.yaml`; ask the user if questions arise.

- [x] 12. Local UI preview with mock data
  - [x] 12.1 Write a standalone static preview page
    - Purpose: let the team see the look of the verdict screen before fusion-and-ui is built. Mock data only, no API call
    - Create only `frontend/preview/index.html`, `frontend/preview/preview.js`, `frontend/preview/preview.css` and `frontend/preview/README.md`. Do NOT edit `frontend/src/**`, `frontend/index.html`, `package.json` or `vite.config.ts`: those belong to fusion-and-ui task 14 and a teammate is building them
    - Plain HTML, CSS and JavaScript, no build step, no npm packages, no external CDN. Served with `python -m http.server 5500 -d frontend` and opened at `http://localhost:5500/preview/`
    - Page: title SoiBill, a list of the 3 demo scenarios from `../public/demo/demo.json` with their images from `../public/demo/`; clicking one shows the bill image and a verdict card
    - Verdict card uses a mock result per scenario derived from `demo.json` (`expected_verdict`, `txn_id`, `amount_on_image`, `amount_in_ledger`), with fixed Vietnamese wording: RECEIVED "Đã nhận tiền" (green), NOT_FOUND "Chưa thấy tiền, đừng giao hàng" (amber), TAMPERED_SUSPECTED "Ảnh có dấu hiệu sửa" (red). Show one short reason line (e.g. "Số tiền trên ảnh 500.000 đ, trong sổ 50.000 đ"). Never use the words "Bill giả", "lừa đảo", "gian lận"
    - A visible banner "Bản xem trước, dữ liệu giả lập" so nobody mistakes it for the real app
    - Mobile-first layout, readable at 375 px width; Vietnamese `lang="vi"`; amounts formatted with dots and " đ"
    - README: how to run, and that it is replaced by the fusion-and-ui web app
    - Keep it small (about 200 lines total of JS and CSS)
    - Verify by starting the server in the background, fetching `/preview/` and `/public/demo/demo.json` with HTTP 200, then stopping the server


- [x] 13. Real reader runs on the validation split
  - [x] 13.1 Batch reader runner (`src/soibill/bill_reader/evaluation/batch_run.py`, `scripts/run-reader-batch.sh`)
    - Purpose: collect real Nova 2 Lite reader outputs on the validation split from the deployed stack (`soibill`, us-east-1, Lambda `soibill-reader`, upload bucket from the stack output), to record the Regression_Set_20 reference, measure latency and give the ledger-reconcile task saved readings for re-locking its thresholds
    - `pack` (local): collect the images of the val ids (`protocol.read_validation_ids()`, image path from the `image` column of `labels.csv`) into `../soibill-val-images.zip` with a SHA-256 manifest (reuse `scripts/handoff_data.py` helpers or the same format); refuse any id whose split is not `val`. Val has 195 bills (112 genuine). Images are gitignored, so the zip is uploaded to CloudShell by hand
    - `run` (CloudShell, inside the image): for each val id apply `protocol.apply_random_postprocess` with `GLOBAL_SEED` and split `val`, upload to `uploads/eval-<run_name>/<id>.<ext>` in the upload bucket, invoke the reader Lambda (default `soibill-reader`) with boto3 and `LogType=Tail`, record client wall time and whether the log tail contains `Init Duration` (cold start), save the response to `data/reader-runs/<run_name>/<id>.json`, then delete the S3 object
    - Resumable: skip ids that already have a saved JSON (credentials can expire mid-run); `--limit N`; `--ids` subset
    - `run.json` with run name, date (YYYY-MM-DD), model id and memory read from the Lambda configuration, `prompts.yaml` SHA-256, `GLOBAL_SEED`, counts of OK, error and cold
    - Cost guard: estimate about 0.0015 USD per bill (Nova 2 Lite 0.30/2.50 USD per 1M tokens plus Lambda), print it and refuse when above `--max-usd` (default 1.0)
    - Refuse any id outside val with a clear message. `reader_eval_200` and the 30 Injection_Set_30 originals come from the test split (see `data/soibill-vn/generated/subsets.json`) and are out of scope: the test split runs once only, through `TestRunGuard`
    - Logs and console output never print OCR text, names or account numbers
    - Shell wrapper modelled on `scripts/debug-extract.sh`: subshell with `aws configure export-credentials`, `docker run` of the built image `readerfunction:soibill` (CloudShell system Python is too old), repo mounted at `/w` so `data/reader-runs/` is written back
    - Unit tests with fake S3 and Lambda clients: val-only guard, resume skip, cost guard refusal, post-processing applied, S3 object deleted, cold flag parsed from the log tail
    - _Requirements: 11.1, 11.3, 12.4, 12.6, 12.7, 12.8, 12.9, 10.2, 10.3_

  - [x] 13.2 Reports from a saved run
    - `regression.py`: option `--from-run <dir>` that uses the saved readings as the reader, so `--record` and the regression check run without calling AWS
    - Latency report from the saved run: p50/p95 of client wall time and of `timings_ms.total`, warm and cold reported separately, first call excluded as warm-up (reuse `performance.py` helpers)
    - Val field accuracy and fabricated-value rate (reuse `metrics.build_report`), clearly labelled as validation figures, not the reported test result
    - Write only under the key `bill_reader.val_runs.<run_name>` of `data/metrics/evaluation-results.json`
    - Unit tests on a tiny fake run directory
    - _Requirements: 11.1, 11.4, 12.2, 12.3, 12.4, 12.5, 12.7_

  - [x] 13.3 Remove stale Nova Lite defaults in scripts
    - `scripts/debug-extract.sh` default model becomes `us.amazon.nova-2-lite-v1:0`
    - `scripts/aws-role-probe.sh` lists Nova 2 Lite in its model checks (keep Nova Micro)
    - _Requirements: 4.1_

  - [x] 13.4 Checkpoint - Ensure all tests pass
    - Run `.venv\Scripts\python -m pytest tests -q` and `.venv\Scripts\cfn-lint aws\template.yaml`; ask the user if questions arise.

- [x] 14. Diagnose the first real validation run (val-nova2lite-20261128)
  - [x] 14.1 Write a diagnosis report, no behaviour change
    - Input: `data/reader-runs/val-nova2lite-20261128/` (195 saved readings, all `ok`), `labels.csv` (val rows only), `.scratch/report.txt`, `.scratch/calibration.txt`, `data/soibill-vn/ledger-mock/ledger.json`
    - Explain each suspicious figure with counts and 3 to 5 masked examples each (mask names to first letter plus `***`, account numbers to last 4): (a) Fabricated_Value_Rate 11.66% = exactly 195 READ fields, one per bill: which key, and whether this is a metric bug (e.g. comparing against the wrong text) or real; (b) `status_text` 0.0% and `app_name` 48.7% accuracy: split by brand, show gt versus READ value; (c) `sender_name` 66.2% and `receiver_name` 66.7%: split by outcome (READ wrong value, UNREADABLE after the role check in `roles.py`, swapped), and by whether the gt name has stacked diacritics; (d) ledger false alarms 27 of 112 genuine bills: distribution of ledger status and reason, and which compared field fails; (e) consistency `brand_known` 10.7% and `footer_odd_lines` 21.4% on genuine bills: brand, the detected brand, and the odd line positions and text; (f) why `prompts_sha256` differs between `run.json` (a181bc...) and the local regression reference (faf53a...), e.g. CRLF versus LF checkout
    - For each finding classify: metric or evaluation bug, reader bug, rule or template bug, or a real limit to report as a negative result; propose the smallest fix
    - Output `docs/reports/val-run-20261128-diagnosis.md` (masked, no full names or account numbers); do not change source code, thresholds or metrics files; use only val ids
    - Put any helper script in `.scratch/`

- [x] 15. Fixes from the validation-run diagnosis (docs/reports/val-run-20261128-diagnosis.md)
  - [x] 15.1 Fix the evaluation metrics
    - `metrics.is_fabricated`: for string keys, mask the READ value with the same digit-run masking function that `handler_reader._safe_lines` applies to returned OCR lines before the substring check (import it, do not copy it); numeric and normalised keys (`amount_vnd`, `datetime`, `receiver_account_last4`) unchanged. Re-running on `data/reader-runs/val-nova2lite-20261128` must give 0 fabricated fields
    - `metrics.build_report` and `run_report.py`: add a folded accuracy column next to the exact one for `app_name` and `status_text` (diacritics removed with the consistency `strip_diacritics`, case and whitespace normalised, `difflib` ratio >= 0.90); the exact figure stays the headline and is listed as a negative result when below target
    - `regression.prompts_sha256`: hash the content with CRLF converted to LF; add `.gitattributes` with `aws/bedrock/prompts.yaml text eol=lf` and `*.sh text eol=lf`
    - Unit tests for all three
    - _Requirements: 12.2, 12.3, 12.4_
  - [x] 15.2 Prompt: roles by label, receiver first
    - In `aws/bedrock/prompts.yaml`: state that `receiver_name` is the name next to a receiver label (Người nhận, Tên người thụ hưởng, Đến) and `sender_name` the name next to a sender label (Từ, Người chuyển), that the receiver usually appears first on these bills, and that a name must never be used for both; reorder the example so the receiver comes first. Do not add anything that asks the model to judge genuineness. Keep the nine-key output and all existing rules
    - Update any test that pins the prompt text or hash
    - _Requirements: 4.2, 4.3_
  - [x] 15.3 roles.py: tolerant labels, move instead of drop
    - Label matching tolerant to OCR damage: after the existing folding, also accept a label when its consonant skeleton (vowels removed) matches a known label's skeleton and when the folded line starts with a known label prefix of at least 3 letters (e.g. `nguoi nhn`, `ten nguoi thu`); keep whole-label matching so ordinary words like `Tuan` are not labels
    - When a READ name sits under the other role's label and the other field is UNREADABLE or holds the same value, move it to the correct field (value, line_id, bbox) instead of setting it UNREADABLE; when both are READ under swapped labels keep the swap; when the same value is in both fields keep only the role its label supports
    - Never invent values; never raise. Unit tests with masked OCR label variants seen in the diagnosis report
    - _Requirements: 7.5, 7.12_
  - [x] 15.4 Verifier: tolerant match for app_name and status_text only
    - In `verifier.py`: when the exact substring check fails for `app_name` or `status_text`, accept the field if the folded value has `difflib` ratio >= 0.85 with the folded text of the cited OCR line; the READ value then becomes the cited OCR line text verbatim (so Property 1, no fabricated READ values, still holds). All other keys keep exact matching
    - In `src/soibill/consistency/validators.py` or the brand detector: detect the brand from a damaged `app_name` (e.g. `Ví Mu`, `Ví Mãu`) by folded `difflib` ratio >= 0.85 against each template brand name; unknown stays unknown below that
    - Unit tests, including that `amount_vnd`, `txn_id`, names and account digits are still exact, and that existing property tests still pass
    - _Requirements: 7.5, 7.11_
  - [x] 15.5 Checkpoint - Ensure all tests pass
    - Run `.venv\Scripts\python -m pytest tests -q` and `.venv\Scripts\cfn-lint aws\template.yaml`; ask the user if questions arise.

- [x] 16. Cold start and long batch runs on AWS (2026-11-28)
  - [x] 16.1 Keep the reader's init phase under the 10-second Lambda limit
    - Problem seen on AWS: `INIT_REPORT Init Duration: 9999.53 ms Phase: init Status: timeout`, then the first invoke re-runs init inside its 15-second budget and fails with `Sandbox.Timedout`. Earlier deploys were at 9,752 ms and 10,000 ms. Max memory used is about 450 MB
    - Measure first: log at the end of init one JSON line `reader_init` with `import_ms` (soibill and botocore imports), `ocr_import_ms` (rapidocr and onnxruntime import), `engine_ms` (RapidOCR engine build), `warm_ms` (first inference) and `total_ms`
    - Change `handler_reader._warm_ocr` so init only does the imports and the engine build; the first warm-up inference runs in a daemon background thread started at the end of init. `ocr.get_model()` and `ocr.recognize` must be thread-safe with that thread (existing lock or a new one; the first real call waits for the warm-up to finish instead of building a second engine). The build-time check in the Dockerfile (`warm_up` returns the rendered text, model files present) stays as it is
    - If import plus engine build alone can exceed 8 s, also defer the engine build to the background thread, so init returns quickly and the first request waits on the same lock
    - The OCR timeout of the first request must not count the time spent waiting for the warm-up: log `ocr_wait_ms` separately in `timings_ms` (new key; `total` still at least the sum) and start the OCR timeout after the wait
    - Unit tests with a slow fake model factory: init returns before the warm-up finishes; a request during warm-up waits and gets the result; only one engine is built; no exception escapes
    - Do not change the reader timeout (15 s), memory or the image layout
    - _Requirements: 3.7, 11.2, 11.4_
  - [x] 16.2 Batch runner survives credential expiry
    - Problem seen on AWS: the CloudShell credentials exported once by `scripts/run-reader-batch.sh` expired after about 100 bills (`ExpiredToken` on `DeleteObject`), so the run stopped
    - `batch_run.run`: on an `ExpiredToken` or `ExpiredTokenException` client error, stop cleanly, make sure `run.json` is written, and exit with code 75; a bill whose invoke completed before the error is saved if its response is available; a failed delete is logged by key only (the bucket lifecycle removes the object after 7 days)
    - `scripts/run-reader-batch.sh`: loop: export fresh credentials in a subshell, run the container, and repeat while the exit code is 75, at most 20 rounds; any other exit code ends the loop with that code
    - Unit tests with a fake client raising `ExpiredToken` on the nth call: exit code 75, earlier bills saved, rerun resumes
    - _Requirements: 12.6_
  - [x] 16.3 Checkpoint - Ensure all tests pass
    - Run `.venv\Scripts\python -m pytest tests -q` and `.venv\Scripts\cfn-lint aws\template.yaml`; ask the user if questions arise.
  - [x] 16.4 Init waits for the warm-up up to 8 s; the first request waits before reading S3
    - Seen on AWS after 16.1: init 911 ms, but the first two smoke requests failed with `STORAGE_ERROR` because the warm-up thread (import 4.5 s, engine 13.8 s, inference 8.2 s outside init) starved the 5 s S3 read
    - `handler_reader._warm_ocr` waits for the thread until `_INIT_BUDGET_S` (8 s) after process start, so init keeps its boosted CPU and still ends under 10 s; `handler` waits for the thread before `_read_object` (key `ocr_wait`); if it is still not ready after validate the reading is OCR_FAILED
    - Tests in `tests/bill_reader/test_handler_warmup.py`. Init budget lowered from 8 s to 5 s on 2026-11-30 after a cold start with `Init Duration: 9999 ms, Status: timeout` (engine 7078 ms). Measured on AWS 2026-11-28: Init Duration 3989 ms, reader_init total 3735 ms (import 856, engine 1910, warm 704), cold smoke request OK with ocr_wait 0; one sample only

- [x] 17. Footer rule on genuine bills (2026-11-28)
  - [x] 17.1 `footer_odd_lines`: tolerate OCR damage in the footer zone
    - `consistency/rules.py`: a footer line is accepted when it matches the template pattern, is close (folded `difflib` ratio >= 0.80) to the template phrase, is a whole-word tail of the phrase cut by OCR (e.g. `Sen`), or is close (>= 0.75) to an app button label (`Chia sẻ`, `Lưu ảnh`). Text outside every zone is still odd
    - Measured on the val run `val-nova2lite-20261128b`: genuine bills flagged 24 of 111 before, 0 after; non-genuine bills flagged 25 of 82 before (same rate as genuine, so the old rule did not separate them), 1 after
    - Tests: `tests/consistency/test_footer_fuzzy.py`

- [x] 18. Record the real validation run (2026-11-28)
  - [x] 18.1 Lock, report and reference from `val-nova2lite-20261128b`
    - `calibration --readings-dir`: LEDGER_TXN_TIME_TOLERANCE_S 300, LEDGER_FUZZY_WINDOW_S 1800 (unchanged), LAYOUT_DISTANCE_LIMIT 0.105 to 0.1039; false alarm 0 of 112; no negative results. Applied: `aws/template.yaml` default and `config.LAYOUT_DISTANCE_LIMIT_DEFAULT` set to 0.1039, `.env.example` and `docs/HANDOFF.md` updated
    - `run_report` wrote `bill_reader.val_runs` to `data/metrics/evaluation-results.json`: warm p95 of `timings_ms.total` 4259 ms against the 2500 ms target (`p95_total_warm_pass: false`, a negative result); Fabricated_Value_Rate 0 of 1751; exact `app_name` 48.2% and `status_text` 0.0% (OCR drops diacritics), folded 99.5% and 100.0%
    - `regression --record --from-run`: new reference for Regression_Set_20 (all 20 bills are val), prompt sha256 `2eeab0f86b56` (LF hash)

- [x] 19. Warm-up and UI check (2026-11-30)
  - [x] 19.1 `scripts/warm-up.sh`: wake reader, ledger, consistency and the Orchestrator before a demo without a Bedrock call (reader gets a missing image key; it waits for OCR before reading S3, so the container and OCR load). Not run on AWS yet
  - [x] 19.2 Frontend checked on the dev machine (Node 25): `npm ci`, `npm test` 50 passed, `npm run build` (includes `tsc -b`) built. Not run against the real API yet

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Property tests validate the ten correctness properties in design.md; unit tests cover examples and edge cases
- Notebooks under `notebooks/` are never edited by these tasks
- The test set runs once only; thresholds are locked on the validation set

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.1", "4.1", "5.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "2.3", "2.4", "2.5", "3.2", "3.3", "4.2", "5.2", "6.1"] },
    { "id": 3, "tasks": ["2.6", "2.7", "2.8", "2.9", "5.3", "6.2"] },
    { "id": 4, "tasks": ["6.3"] },
    { "id": 5, "tasks": ["7"] },
    { "id": 6, "tasks": ["8.1", "8.2"] },
    { "id": 7, "tasks": ["8.3", "8.4", "9.1", "9.2", "9.4", "9.6"] },
    { "id": 8, "tasks": ["8.5", "9.3", "9.5", "9.7"] },
    { "id": 9, "tasks": ["10"] },
    { "id": 10, "tasks": ["11.1", "11.3", "11.4", "12.1"] },
    { "id": 11, "tasks": ["11.2"] },
    { "id": 12, "tasks": ["11.5"] },
    { "id": 13, "tasks": ["13.1", "13.3"] },
    { "id": 14, "tasks": ["13.2"] },
    { "id": 15, "tasks": ["13.4"] },
    { "id": 16, "tasks": ["14.1"] },
    { "id": 17, "tasks": ["15.1", "15.2", "15.3"] },
    { "id": 18, "tasks": ["15.4"] },
    { "id": 19, "tasks": ["15.5"] },
    { "id": 20, "tasks": ["16.1", "16.2"] },
    { "id": 21, "tasks": ["16.3"] }
  ]
}
```
