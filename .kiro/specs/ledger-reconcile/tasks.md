# Implementation Plan: ledger-reconcile

## Overview

Implement layers 2 and 3 of SoiBill in Python 3.12: Ledger_Reconciler under `src/soibill/ledger/` and Consistency_Checker under `src/soibill/consistency/`, with the two Lambda handlers in `aws/lambda/`. The plan is built bottom-up: shared models and result builders, the pure Matcher, the DynamoDB-facing Ledger_Client, the ledger loader and mock data, the Ledger_Handler, then the Consistency_Checker (validators, templates, rules, handler), SAM infrastructure, and finally the evaluation harness. Tests live in `tests/ledger/` and `tests/consistency/`. Hypothesis tests use `GLOBAL_SEED` and at least 100 examples, and each carries the tag `# Feature: ledger-reconcile, Property N: <text>`. DynamoDB is mocked in unit and property tests. Neither layer calls Bedrock or any model endpoint. The shared Log_Masker from bill-reader (`src/soibill/utils/logger.py`) is reused unchanged. Notebooks in `notebooks/` are never edited. Only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa appear in code and test data.

## Tasks

- [x] 1. Set up foundations
  - [x] 1.1 Create package layout, configuration and core data models
    - Create `src/soibill/ledger/__init__.py`, `src/soibill/consistency/__init__.py`, `tests/ledger/` and `tests/consistency/`
    - Extend `src/soibill/config.py` with `LEDGER_TABLE`, `LEDGER_FUZZY_WINDOW_S` (default 1800), `LEDGER_TXN_TIME_TOLERANCE_S` (default 300) and `LAYOUT_DISTANCE_LIMIT`, read from the environment (keys in `.env.example`; add any missing key there); no hard-coded table name, region or secret
    - Define `LedgerEntry`, `FieldComparison`, `RuleResult`, the `Ledger_Status` and `Reconcile_Reason` value sets, `COMPARED_FIELDS` and `RULE_IDS` in the modules named in the design
    - _Requirements: 2.3, 2.10, 5.3, 8.2, 8.3, 10.1_

  - [x] 1.2 Implement result builders and JSON serialization
    - Serialize/deserialize `ReconcileResult` and `ConsistencyResult`, preserving values, types and the order of `fields` and `rules`
    - Builders for the fixed-shape results: Ledger invalid-input, unavailable and internal-error results (five `ledger_check` = `not_compared`, null `ledger_value`, `candidates_count` 0, `timings_ms.lookup` 0 when no call was made); Consistency invalid-input and internal-error results (11 rules `applicable` = false, `INVALID_INPUT` / `INTERNAL_ERROR` detail prefix, `violation_count` 0, `layout_distance` null)
    - `detail` strings in English, 1 to 160 characters, none containing "fake", "scam", "fraud", "forged" or "counterfeit"; no RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED in generated keys or values
    - _Requirements: 1.5, 1.6, 1.8, 6.4, 7.2, 8.1, 8.2, 8.3, 8.8, 8.9, 8.10, 8.12, 12.1, 12.3, 12.8, 12.10, 12.11, 13.1, 13.5_

  - [ ]* 1.3 Write property test for result JSON round-trip
    - **Property 14: ReconcileResult and ConsistencyResult JSON round-trip**
    - Composite strategies that build valid result objects directly in the result shape
    - **Validates: Requirements 8.12, 12.10, 16.13**

- [x] 2. Implement the Matcher
  - [x] 2.1 Implement normalizers and name compatibility
    - In `src/soibill/ledger/matcher.py`: `normalize_txn_id` (strip Unicode White_Space, upper-case), `normalize_name` (NFC, `đ`/`Đ` to `d`/`D`, NFD strip marks, upper, keep L*/Nd/space, collapse whitespace), `names_compatible` (equal word count, each word pair mutual prefix; empty names are not comparable)
    - _Requirements: 3.1, 3.2, 3.3, 3.4_

  - [ ]* 2.2 Write property test for normalizer idempotence
    - **Property 6: Normalizers are idempotent**
    - Strings of 0 to 200 Unicode characters
    - **Validates: Requirements 3.8, 16.6**

  - [ ]* 2.3 Write property test for name normalization invariance
    - **Property 7: Name normalization is invariant under case, diacritics and whitespace variation**
    - Vietnamese-name strategy combined with case flip, diacritic add/remove, NFC/NFD toggle and whitespace transformations
    - **Validates: Requirements 3.2, 16.7**

  - [ ]* 2.4 Write property test for initial-prefix truncation
    - **Property 8: Initial-prefix truncation is name-compatible**
    - Names with at least 2 words; last word truncated to first character plus a period
    - **Validates: Requirements 3.3, 16.8**

  - [ ]* 2.5 Write property test for name compatibility symmetry
    - **Property 9: Name compatibility is symmetric**
    - **Validates: Requirements 3.9, 16.9**

  - [x] 2.6 Implement field comparisons
    - In `matcher.py`: `compare_amount` (`^[0-9]+$` parsed as an integer, leading zeros ignored, non-matching string is `mismatch`), `compare_datetime` (ISO 8601 with offset to UTC, whole seconds, tolerance boundary inclusive, unparseable is `mismatch`), `compare_sender_name`, `compare_last4`
    - `build_field_comparisons` (always five entries in fixed order; copy `value`/`line_id`/`bbox` from READ fields, null for UNREADABLE; `ledger_value` filled for all five whenever an entry was selected; `ledger_value` formats per Requirement 8.7), `matched_on`, `mismatched_fields`
    - _Requirements: 3.5, 3.6, 3.7, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.11, 4.12, 8.3, 8.4, 8.5, 8.6, 8.7_

  - [x] 2.7 Implement candidate selection and decide_status
    - In `matcher.py`: `select_fuzzy_candidates` (amount equality and time window with inclusive boundary always; sender filter only when the normalized bill name is non-empty; last4 filter only when READ)
    - `decide_status` as one pure function covering exact hit `match`/`mismatch` (amount mismatch always yields `mismatch`), single fuzzy candidate with `txn_id` UNREADABLE (`match`) or READ-but-absent (`mismatch` with `txn_id` check `mismatch`), 0 candidates (`not_found` / `TXN_ID_ABSENT_FROM_LEDGER`), 2+ candidates (`ambiguous`, count capped at 10), `no_ledger`, and `INSUFFICIENT_FIELDS`
    - Apply the `candidates_count` and `ledger.txn_id` rules of Requirement 8
    - _Requirements: 4.8, 4.9, 4.10, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 6.1, 6.2, 6.3, 8.2, 8.13_

  - [ ]* 2.8 Write property test for fuzzy window monotonicity
    - **Property 10: Fuzzy candidacy is monotonic in the time window**
    - **Validates: Requirements 5.9, 16.10**

  - [ ]* 2.9 Write property test for fuzzy time symmetry
    - **Property 11: Fuzzy candidacy is symmetric in time offset**
    - **Validates: Requirements 5.10, 16.24**

  - [ ]* 2.10 Write unit tests for the Matcher
    - One example per Ledger_Status branch, `"050000"` vs `50000`, datetime tolerance at 300 s and 301 s, Fuzzy_Window boundary, single-candidate fixtures for UNREADABLE and READ-but-absent `txn_id`, empty-name `not_compared`
    - _Requirements: 3.4, 3.5, 4.5, 4.8, 4.9, 4.10, 5.6, 5.7, 6.1_

- [x] 3. Implement Ledger_Client
  - [x] 3.1 Implement DynamoDB access with retry and budget
    - In `src/soibill/ledger/ledger_client.py`: `Budget` helper (500 ms per request), `exact_lookup` (GetItem), `query_seller` (one Query reused for Linked_Ledger and Fuzzy_Lookup), `_get_item_with_retry` and `_query_with_retry` (200 ms per call, exactly one retry, at most 4 calls per request), `_validate_entry`, `_hash_txn_id`
    - Drop Expired_Entry items evaluated at `request_time`; discard structurally invalid entries logging only the `txn_id` hash; a discarded Exact_Lookup hit yields `unavailable`; errors yield `LedgerClientError.DYNAMODB_UNAVAILABLE`, never a guessed result
    - Create the boto3 client once per execution environment; log only error class and elapsed ms on errors; only this module imports boto3
    - _Requirements: 2.3, 2.5, 6.5, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 13.4, 14.3, 14.4_

  - [ ]* 3.2 Write unit tests for Ledger_Client
    - Single error then successful retry, two consecutive errors, 500 ms budget exhaustion mid-request, discarded entry that is and is not the Exact_Lookup hit, Expired_Entry beside a valid entry, call count never above 4, log lines carry no Seller_Id or item content
    - _Requirements: 7.1, 7.2, 7.4, 7.5, 7.6, 14.3_

- [x] 4. Implement ledger loader and mock ledger
  - [x] 4.1 Implement the ledger loader
    - In `src/soibill/ledger/loader.py`: validate each record (`receiver_account_last4` exactly 4 digits, no other attribute besides `seller_id`, `txn_id`, `amount_vnd`, `datetime`, `expires_at` with a run of 5+ digits), set `expires_at` to write time plus 604,800 s, write valid records, reject invalid ones with an error naming the `txn_id` hash and violated rule, keep loading the rest
    - _Requirements: 2.2, 2.6, 2.11_

  - [ ]* 4.2 Write property test for loader acceptance
    - **Property 21: Loader rejects only entries that break the attribute rules**
    - **Validates: Requirements 2.6, 2.11**

  - [x] 4.3 Implement the mock-ledger builder
    - Script in `scripts/` (not a notebook) that builds `data/soibill-vn/ledger-mock/ledger.json` from the SoiBill-VN generated bill metadata: one record per Group_Genuine and Group_F4_Raised_Amount bill across train, validation and test, unraised amount for F4, no `txn_id` of any Group_F3 bill, brands limited to the three simulated ones
    - Write `GLOBAL_SEED` and the generation date (YYYY-MM-DD) into `data/soibill-vn/ledger-mock/README.md`; state the Ngân hàng Lúa `txn_id` pattern with one example in `data/soibill-vn/README.md`
    - _Requirements: 2.9, 9.7, 13.8, 15.10_

- [x] 5. Implement Ledger_Handler
  - [x] 5.1 Implement Ledger_Handler
    - In `aws/lambda/handler_ledger.py`: `_check_required_env` (`LEDGER_TABLE`, `AWS_REGION`; log missing names only), `_validate_request` (BillReading shape, Seller_Id 1 to 64 characters, `request_time`), treat all fields UNREADABLE when `reader_status` is not `OK`, orchestrate Exact_Lookup then a single `query_seller`, call Matcher, assemble `ReconcileResult` with `timings_ms`
    - Top-level safety net so no exception escapes; never return the Seller_Id; mask names and account numbers through Log_Masker with a fixed placeholder on masker failure; log `cold_start` and start-up time
    - _Requirements: 1.1, 1.5, 1.6, 1.7, 1.8, 1.9, 2.4, 2.5, 4.1, 5.1, 5.2, 6.2, 6.3, 6.5, 7.3, 8.1, 8.8, 8.11, 13.3, 13.4, 13.6, 13.7, 13.9, 14.4, 14.5_

  - [ ]* 5.2 Write unit tests for Ledger_Handler
    - One example per terminal status and response shape with a mocked Ledger_Client and clock; invalid `request_time`, invalid Seller_Id, missing env vars (no DynamoDB call), no exception escapes, result contains no Seller_Id
    - _Requirements: 1.5, 1.6, 1.7, 1.8, 2.4, 8.1, 8.8, 13.6_

  - [ ]* 5.3 Write property test for no match without a ledger transaction
    - **Property 1: No match without a genuine ledger transaction**
    - Ledgers of 0 to 200 entries; explicit `request_time`
    - **Validates: Requirements 6.1, 16.1**

  - [ ]* 5.4 Write property test for amount change detection
    - **Property 2: Amount change is always caught**
    - **Validates: Requirements 4.10, 16.2**

  - [ ]* 5.5 Write property test for full agreement
    - **Property 3: Full agreement yields match with complete Matched_On**
    - **Validates: Requirements 4.8, 16.3**

  - [ ]* 5.6 Write property test for expired entries
    - **Property 4: Expired entries never participate**
    - **Validates: Requirements 3.1, 6.5, 16.4**

  - [ ]* 5.7 Write property test for DynamoDB failures
    - **Property 5: DynamoDB failures never produce a false match**
    - Error injection per call: throttling, service error, access denied, network error, timeout, including a failing retry
    - **Validates: Requirements 7.2, 7.3, 7.5, 16.5**

  - [ ]* 5.8 Write property test for ambiguity
    - **Property 12: Two or more fuzzy candidates always yield ambiguous**
    - **Validates: Requirements 6.1, 16.11**

  - [ ]* 5.9 Write property test for confluence
    - **Property 13: Ledger entry order never affects the result**
    - **Validates: Requirements 7.6, 16.12**

- [x] 6. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Implement Consistency_Checker
  - [x] 7.1 Implement Validators
    - In `src/soibill/consistency/validators.py`: `BrandTemplate` dataclass, `txn_id_matches`, `decode_txn_id_date`, `amount_matches_display_style` (value `^[1-9][0-9]{0,11}$` and OCR line text with the template separator and suffix), `is_plausible_datetime` (years 2000 to 2099, not later than `request_time` + 300 s), `layout_distance` (mean clipped Euclidean distance over fields with an anchor, in [0.0, 1.0]), `is_in_any_zone`, `font_ratio_within_tolerance`
    - Pure functions, no I/O, never raise
    - _Requirements: 9.5, 9.6, 10.4, 10.8, 10.9, 11.1, 11.6, 11.9, 11.10_

  - [x] 7.2 Create the three Brand_Template files
    - In `src/soibill/consistency/templates/`: `vi_mau.yaml` (`VM` + valid `yymmdd` + 5 digits), `ngan_hang_sen.yaml` (`FT` + 2-digit year + day of year 001 to 365/366 + 6 digits), `ngan_hang_lua.yaml` (a two-letter prefix other than `VM` and `FT` that cannot overlap the other two patterns)
    - Each file declares every item of Requirement 9.8 with in-range values; no real bank or wallet name and no embedded image
    - _Requirements: 9.4, 9.5, 9.6, 9.7, 9.8, 13.8_

  - [x] 7.3 Implement Brand_Detector and Rule_Engine
    - In `src/soibill/consistency/rules.py`: `detect_brand` (whole-word match on normalized `app_name`; none or two-plus matches give `UNKNOWN`), `_load_template` (cached once per execution environment; missing, unparseable or out-of-range file treats the brand as `UNKNOWN` and logs the brand id only), `_find_status_bar_time` (top 8% of image height, smallest `line_id`, exactly one `HH:mm`), `_compute_layout_distance`, `_find_odd_lines`, `evaluate`
    - Evaluate all eleven Rule_Id values in Glossary order; UNKNOWN brand disables the seven brand-dependent rules; UNREADABLE inputs give `applicable` = false with a `missing:` detail; incomplete templates give `template_incomplete`; `layout_distance` null with fewer than 3 anchored READ fields; `violations` and `violation_count` derived from `rules`
    - `detail` strings contain no names, no `receiver_account_last4` and no run of 5+ digits; `footer_odd_lines` detail holds only a `line_id`
    - _Requirements: 9.1, 9.2, 9.3, 9.9, 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8, 10.9, 10.10, 10.11, 10.12, 10.13, 10.14, 10.15, 11.1, 11.2, 11.3, 11.5, 11.6, 11.7, 11.8, 11.11, 11.12, 12.3, 12.4, 12.5_

  - [x] 7.4 Implement Consistency_Handler
    - In `aws/lambda/handler_consistency.py`: validate the request and `request_time`, treat all fields UNREADABLE when `reader_status` is not `OK`, sanitize `expected_receiver` and `font_features` (non-objects are ignored), call `evaluate`, assemble `ConsistencyResult` with `timings_ms` (`rules`, `total`)
    - Top-level safety net returning the `INTERNAL_ERROR` result; no network, DynamoDB, S3 or Bedrock call; log `cold_start` once per environment
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 1.9, 1.10, 12.1, 12.2, 12.6, 12.9, 12.11, 13.2, 14.4, 14.5_

  - [ ]* 7.5 Write unit tests for Validators and Rule_Engine
    - One pass and one fail example per Rule_Id, `txn_id_date_matches_datetime` short-circuit when `txn_id_format` fails, no Status_Bar_Time found, empty `ocr_lines` for `footer_odd_lines`, `font_anomaly` with no matching Field_Key, valid template per brand, missing template file, template with an out-of-range value, `VM26112900417` accepted and `VM26023000417` rejected, `FT26333918204` accepted and `FT26000918204` and `FT26366918204` rejected
    - _Requirements: 9.5, 9.6, 9.9, 10.4, 10.7, 11.7, 11.12_

  - [ ]* 7.6 Write property test for Rule_Engine determinism
    - **Property 15: Rule_Engine is deterministic and total**
    - **Validates: Requirements 10.1, 10.14, 16.14**

  - [ ]* 7.7 Write property test for unknown brand handling
    - **Property 16: Unknown brand disables every brand-dependent rule**
    - **Validates: Requirements 10.2, 16.15**

  - [ ]* 7.8 Write property test for txn_id format
    - **Property 17: txn_id format round-trips with the owning brand and rejects foreign prefixes**
    - Strings generated from each brand pattern with valid dates and day-of-year values, plus prefix-swapped variants
    - **Validates: Requirements 9.5, 9.6, 9.7, 16.16**

  - [ ]* 7.9 Write property test for violation_count
    - **Property 18: violation_count is exactly the count of failed applicable rules**
    - **Validates: Requirements 12.4, 16.17**

  - [ ]* 7.10 Write property test for layout distance
    - **Property 20: Layout distance is zero at perfect alignment and scale-invariant**
    - Scale image size and every `bbox` by the same positive factor; tolerance 1e-9
    - **Validates: Requirements 11.9, 11.10, 16.14**

  - [ ]* 7.11 Write property test for digit-run leakage
    - **Property 19: No long digit runs leak into result strings**
    - Run against results from both handlers using bill-reader-conformant BillReading objects
    - **Validates: Requirements 12.7, 13.6, 16.18**

  - [ ]* 7.12 Write unit tests for Consistency_Handler
    - One example per response shape: valid input, invalid BillReading, invalid `request_time`, non-object `expected_receiver` / `font_features` ignored, internal error; no exception escapes
    - _Requirements: 1.2, 1.5, 1.6, 1.8, 1.10, 12.11_

- [x] 8. Declare infrastructure
  - [x] 8.1 Extend the SAM template
    - In `aws/template.yaml`: `Ledger_Table` (partition key `seller_id`, sort key `txn_id`, on-demand billing, TTL on `expires_at`), Ledger and Consistency Lambda functions with memory 128 to 1,024 MB and timeout 1 to 5 s, environment variables from parameters (`LEDGER_TABLE`, `AWS_REGION`, tolerances), Ledger role limited to `dynamodb:GetItem` and `dynamodb:Query` on the table plus logs, Consistency role with logs only; both roles are created only when the parameter `ExecutionRoleArn` is empty, otherwise both functions use that role; region `us-east-1`
    - Keep the stack rebuildable with one SAM deploy command; no secrets in the template
    - _Requirements: 2.1, 2.3, 2.7, 2.8, 14.6_

  - [ ]* 8.2 Write smoke tests for infrastructure and security
    - Parse `aws/template.yaml` and assert the table keys, billing mode, TTL, IAM scopes and function limits; scan `src/soibill/ledger/`, `src/soibill/consistency/` and the two handlers for `(AKIA|ASIA)[A-Z0-9]{16}`, secret-like string assignments, and Bedrock or model-endpoint imports (expect 0 matches); assert `ledger.json` brands are only the three simulated ones and no `txn_id` of a Group_F3 bill appears
    - _Requirements: 2.1, 2.7, 2.8, 2.9, 2.10, 13.2, 13.8_

- [x] 9. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Implement evaluation harness
  - [x] 10.1 Implement Baseline_TxnId_Only
    - In `src/soibill/ledger/evaluation/baseline.py`: `match` when the `txn_id` exists in the ledger, `not_found` otherwise, no other field compared
    - _Requirements: 15.6_

  - [x] 10.2 Implement ledger metrics and reporting
    - In `src/soibill/ledger/evaluation/metrics.py`: Ledger_Status distribution per group (Group_F3_Perfect, Group_F3_Template_Errors, Group_F4_Raised_Amount, Group_Genuine) with counts and one-decimal percentages, amount-catch rate (target 100%), `match` percentage on Group_F3 groups (target 0.0%), false-alarm rate on Group_Genuine; every figure next to the Baseline_TxnId_Only figure, with each group where Ledger_Reconciler is not better stated explicitly; actual values reported even when targets are missed
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.6_

  - [x] 10.3 Implement consistency metrics
    - In `src/soibill/consistency/evaluation/metrics.py`: per group mean `violation_count` (two decimals), percentage with `violation_count` of at least 1, per-Rule_Id Violation percentage over all bills of the group (inapplicable counts as not violating), mean `layout_distance` (three decimals, null with group size when empty); no baseline figure
    - _Requirements: 15.5, 15.6_

  - [x] 10.4 Implement split discipline and dataset recording
    - In `src/soibill/ledger/evaluation/protocol.py`: same seeded random post-processing for every image (genuine and altered), validation split only for locking values, test-split run-once guard that exits non-zero with a clear message when `data/metrics/evaluation-results.json` already holds a completed test run and leaves the stored result unchanged, helper that writes `GLOBAL_SEED` and download date (YYYY-MM-DD) into a dataset README
    - Use only simulated brands
    - _Requirements: 15.8, 15.9, 15.10, 15.11, 15.12_

  - [x] 10.5 Implement threshold locking and negative-result recording
    - In `src/soibill/ledger/evaluation/calibration.py`: choose Time_Tolerance and Fuzzy_Window on `data/splits/val.txt` for a Group_Genuine false-alarm rate of at most 1.0% (keep the lowest-rate value and record the negative result when none reaches it); lock `LAYOUT_DISTANCE_LIMIT` so at most 1% of validation Group_Genuine bills violate that rule; write the values and validation results to `data/metrics/evaluation-results.json` before the test split runs
    - Record every negative result (target missed, not better than baseline, Rule_Id above 1.0% on Group_Genuine) with measured value, target and a cause of at most 300 characters; write `GLOBAL_SEED`, run date and group sizes after the test run
    - Do not touch `notebooks/`
    - _Requirements: 5.9, 11.4, 15.4, 15.7, 15.8, 15.14_

  - [x] 10.6 Implement latency and cost report
    - In `src/soibill/ledger/evaluation/performance.py`: p50 and p95 of `timings_ms.total` for the warm group (at least 100 invocations over Regression_Set_20, each bill at least 5 times, at least 1 warm-up excluded) and the cold group (at least 5 cold starts per handler) separately, next to the limits of 300 ms (Ledger_Handler) and 100 ms (Consistency_Handler); cost of table plus both functions against 1.00 USD; misses reported as negative results without changing targets or the request set
    - _Requirements: 14.1, 14.2, 14.4, 14.5, 14.7, 14.8, 15.13_

  - [ ]* 10.7 Write unit tests for the evaluation harness
    - Second test-split run refused with stored result unchanged, README recording, post-processing determinism for a fixed seed, status-distribution and baseline-comparison arithmetic on a small fixture, null handling for empty groups, Hypothesis settings (at least 100 examples, `GLOBAL_SEED`, shrunk counterexample and seed printed on failure, explicit `request_time` on every request) via a shared conftest
    - _Requirements: 15.5, 15.6, 15.9, 15.10, 15.11, 16.19, 16.21_

  - [ ]* 10.8 Write integration examples against the deployed Ledger_Table
    - 1 to 3 examples loaded from `data/soibill-vn/ledger-mock/ledger.json`, covering at least one `match` and one `not_found`; skipped when AWS credentials are absent; stay within the AWS budget
    - _Requirements: 16.20_

- [x] 11. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 12. Re-lock the ledger and layout parameters with real reader output
  - [x] 12.1 Calibrate from a saved reader run
    - In `src/soibill/ledger/evaluation/calibration.py`: add `calibrate(..., readings_dir=None)` and `lock_on_validation(..., readings_dir=...)`; when a run directory `data/reader-runs/<run_name>/` is given, each validation bill uses its saved BillReading (deserialised with the existing JSON utilities) instead of the one `_reading_from_gt` builds from `labels.csv`; request time, Seller_Id, ledger and candidate grids stay as they are now
    - A bill whose saved response is an error, or that has no saved file, is kept and counted, never silently dropped: report `missing` and `reader_error` counts; a reader error (`{"error_code", "message"}`) goes through the Matcher as a terminal UNREADABLE reading, the same way production would
    - Refuse a run directory that contains any id outside `data/splits/val.txt`, or whose `run.json` (run name, date, model id, prompts SHA-256, `GLOBAL_SEED`) is missing
    - The lock records its source (`ground_truth` or `reader_run:<run_name>` with model id and prompts SHA-256) and, next to the new Time_Tolerance, Fuzzy_Window and `LAYOUT_DISTANCE_LIMIT`, the previous ground-truth lock and the change; it is written only under the existing `ledger_reconcile` key of `data/metrics/evaluation-results.json`
    - Thresholds are locked on the validation split only, never on the test split; the false-alarm target stays at most 1.0% of Group_Genuine bills; if no candidate value meets it with real readings, keep the default value and record a negative result in the existing `negative_results_from_figures` style instead of loosening the target
    - CLI: add the argparse entry point if absent so that `python -m soibill.ledger.evaluation.calibration --readings-dir data/reader-runs/<run_name>` runs the lock and prints the old and new values
    - Write unit tests on a tiny fake run directory: saved readings are used, error and missing bills are counted, a non-val id is refused, the source is recorded, a negative result is recorded when the target cannot be met
    - _Requirements: 5.9, 11.4, 15.4, 15.7, 15.8, 15.14_

  - [x] 12.2 Checkpoint - Ensure all tests pass
    - Run `.venv\Scripts\python -m pytest tests -q`; ask the user if questions arise.

- [x] 13. Fix consistency false alarms seen on the AWS smoke test (2026-11-28)
  - [x] 13.1 Tolerant status phrase match
    - Problem: RapidOCR (PP-OCRv5 latin) drops or changes letters with stacked diacritics: `Chuyển tiền thành công` is read as `Chuyn tin thành công` or `Chuyên tin thành công`, so `status_text_expected` fails on genuine Ví Mẫu bills
    - In `src/soibill/consistency/rules.py` (rule 4, `status_text_expected`): accept `status_text` when, after `strip_diacritics` (from `validators.py`), lowercasing and whitespace collapse, it equals an accepted phrase or has `difflib.SequenceMatcher` ratio >= 0.85 with one; put the 0.85 constant next to the other rule constants with a comment on why
    - Unit tests: both OCR variants above pass on Ví Mẫu; `Chuyển tiền thất bại`, `Đang xử lý` and an empty value still fail; the other brands' phrases unchanged
    - _Requirements: 7.5_
  - [x] 13.2 Rebuild Brand_Template zones from real OCR on train bills
    - Problem: zones are built only from labelled field boxes, so the app header (back arrow `<` and title `Chi tiết giao dịch`, y about 0.066 on Ví Mẫu) falls between zones and `footer_odd_lines` flags it on every genuine bill. Gaps also exist on Ngân hàng Sen (0.113 to 0.155) and Ngân hàng Lúa (0.105 to 0.112)
    - New script `scripts/ocr-train-lines.py`: run the production OCR (`soibill.bill_reader.ocr.recognize` on `validate_and_prepare` output, same settings as the Lambda) on genuine bills of the TRAIN split only (refuse val and test ids), save per bill only normalised line centres and heights (y centre, y_min, y_max, no text) to `data/soibill-vn/generated/ocr_train_lines.json` with `GLOBAL_SEED`, date and OCR model names; resumable; print progress
    - `scripts/build-brand-templates.py`: add the vertical bands covered by OCR lines that appear on at least 5% of a brand's train bills (merge with the field-box zones, same padding and merge logic) when that file exists; footer_top, anchors, patterns and font ratios unchanged; regenerate the three YAML files and record the source in their header comment
    - Do not change the layout distance limit 0.105 (it uses anchors, not zones); thresholds are not tuned on val or test
    - Unit tests: band extraction keeps a line seen on >= 5% of bills and drops rarer ones; a header line at y 0.066 on Ví Mẫu is inside a zone after the rebuild; a line in a real gap is still odd
    - Add `ocr_train_lines.json` to the `.gitignore` allow-list under `data/soibill-vn/generated/` (it holds no text, names or account numbers)
    - _Requirements: 7.5_
  - [x] 13.3 Checkpoint - Ensure all tests pass
    - Run `.venv\Scripts\python -m pytest tests -q`; ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Property tests validate the 21 correctness properties in design.md; unit tests cover examples and edge cases
- Notebooks under `notebooks/` are never edited by these tasks
- The test split runs once only; every threshold is locked on the validation split

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.1", "4.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "2.3", "2.4", "2.5", "2.6", "3.2", "4.2", "4.3"] },
    { "id": 3, "tasks": ["2.7"] },
    { "id": 4, "tasks": ["2.8", "2.9", "2.10", "5.1"] },
    { "id": 5, "tasks": ["5.2", "5.3", "5.4", "5.5", "5.6", "5.7", "5.8", "5.9"] },
    { "id": 6, "tasks": ["6"] },
    { "id": 7, "tasks": ["7.1"] },
    { "id": 8, "tasks": ["7.2"] },
    { "id": 9, "tasks": ["7.3"] },
    { "id": 10, "tasks": ["7.4", "7.5", "7.6", "7.7", "7.8", "7.9", "7.10"] },
    { "id": 11, "tasks": ["7.11", "7.12", "8.1"] },
    { "id": 12, "tasks": ["8.2"] },
    { "id": 13, "tasks": ["9"] },
    { "id": 14, "tasks": ["10.1", "10.3", "10.4", "10.6"] },
    { "id": 15, "tasks": ["10.2", "10.5"] },
    { "id": 16, "tasks": ["10.7", "10.8"] },
    { "id": 17, "tasks": ["11"] },
    { "id": 18, "tasks": ["12.1"] },
    { "id": 19, "tasks": ["12.2"] },
    { "id": 20, "tasks": ["13.1", "13.2"] },
    { "id": 21, "tasks": ["13.3"] }
  ]
}
```
