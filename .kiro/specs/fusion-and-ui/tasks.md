# Implementation Plan: fusion-and-ui

## Overview

Implement layer 5 of SoiBill, the Orchestrator, the HTTP API, check storage and the web app. Backend code is Python 3.12 under `src/soibill/fusion/` (`features.py`, `merger.py`, `rules.py`, `hard_rules.py`, `verdict.py`, `explain.py`, `templates.py`, `verifier.py`, `orchestrator_logic.py`), the Lambda entry points `aws/lambda/orchestrator.py`, `aws/lambda/handler_fusion.py`, the asynchronous `aws/lambda/followup.py` (Forensics_Followup) and a separate read-only ledger-view handler `aws/lambda/handler_ledger_view.py`, and the SAM resources in `aws/template.yaml`. The frontend is React + TypeScript + Vite under `frontend/`. The plan is bottom-up: shared config and result types, the pure decision pipeline (Feature_Builder, rules, Hard_Rules, Risk_Model wrapper, verifier and templates, Explainer, `build_check_result`), the pure orchestration helpers, the two handlers and the Orchestrator routes, the SAM template, the web app, and last the evaluation harness. Python tests live in `tests/fusion/`, frontend tests in `frontend/src/__tests__/`. Hypothesis tests are seeded from `GLOBAL_SEED`, use at least 100 examples (10,000 for Properties 1 and 2), and carry the tag `# Feature: fusion-and-ui, Property N: <text>`; the frontend property uses fast-check with the same tag. Bedrock, DynamoDB, S3, SNS, the layer Lambdas and the LightGBM and calibrator objects are mocked in unit and property tests; only 1 to 3 integration examples touch the deployed system. The shared Log_Masker from bill-reader (`src/soibill/utils/logger.py`) is reused unchanged. The only language model call in this spec is the Explainer (Nova); every decision is Python code. Notebooks in `notebooks/` are never edited, and the Fusion_Artifact is a notebook output that the code only loads. Only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa appear in code, fixtures and demo data. No generated text uses accusatory wording. Layer 4 (forensics) is not called inside `POST /check`: the first phase returns a verdict from layers 1 to 3 with `forensics_state` = `PENDING` or `SKIPPED`, and Forensics_Followup adds the forensics result later under Monotone_Update (see the revision section at the top of design.md).

## Tasks

- [ ] 1. Set up foundations
  - [x] 1.1 Create package layout, configuration and core types (no `BEDROCK_EXPLAIN_MODEL_ID` getter: Explainer dropped; rules-only values are provisional)
    - Create `src/soibill/fusion/__init__.py`, `tests/fusion/` with a shared `conftest.py` (Hypothesis profile: at least 100 examples, seed from `GLOBAL_SEED`, shrunk counterexample and seed printed on failure) and the composite Hypothesis strategies that build valid `EvidenceSet` fixtures directly in the Evidence_Set shape (every ledger, forensics, reader and layer status; both `ledger_linked` values)
    - Extend `src/soibill/config.py` with `FUSION_MODEL_PATH`, `BEDROCK_EXPLAIN_MODEL_ID`, `ALLOWED_ORIGIN`, `DAILY_CHECK_LIMIT`, `DEMO_MODE`, `ALERT_TOPIC_ARN`, `CHECKS_TABLE`, `LEDGER_TABLE`, `RULES_VIOLATION_WEIGHT`, `RULES_LAYOUT_WEIGHT`, the rules-only Threshold_Table (four entries, with a lock date next to them) and the function names `READER_FUNCTION`, `LEDGER_FUNCTION`, `CONSISTENCY_FUNCTION`, `FORENSICS_FUNCTION`, `FUSION_FUNCTION`, `FOLLOWUP_FUNCTION`; add every missing key to `.env.example` (region `us-east-1`, Nova profile `us.amazon.nova-lite-v1:0` as the example value); no hard-coded bucket, region, table or secret
    - Create `src/soibill/fusion/types.py` with frozen dataclasses and enums: `EvidenceSet`, `LayerStatus`, `ThresholdEntry`, `DecisionOutcome`, `Verdict` with the fixed `verdict_vi` labels and Severity order, `Regime`, `ForensicsState` (`PENDING`, `DONE`, `FAILED`, `SKIPPED`), the `layer_status` values including `PENDING` and `SKIPPED_CONFIRMED_MATCH`, and the flag and error-code constants including `FORENSICS_PENDING` and `VERDICT_KEPT_AFTER_FORENSICS`
    - _Requirements: 4.1, 5.1, 7.2, 11.2, 16.3, 16.9_

  - [x] 1.2 Implement CheckResult builder and JSON serialization
    - In `src/soibill/fusion/result.py`: build the CheckResult with exactly the 24 top-level keys of Requirement 11.1 (including `forensics_state`; the design text says 22; use the list in the requirement), forensics keys null while `forensics_state` is `PENDING`, `fields` always 6 entries in fixed order with the `receiver_name` and `sender_name` null rules, `consistency` always 11 entries, `forensics` object with the 8 keys and `highlight` selection, `pipeline` object, `ledger` object with `matched_count` and `compared_count`, `flags` sorted and unique, lowercase snake_case keys
    - `serialize` and `deserialize` that preserve values, types and the order of `fields` and `consistency`
    - Build the safe-default CheckResult of Requirement 2.9 (`NOT_FOUND`, `FUSION_ERROR`, null `risk` and `risk_level`, `reduced_confidence` true, template explanation and Stop_Point)
    - No full account number, OCR text, raw Nova response or `seller_id` in any result
    - _Requirements: 2.9, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 11.10, 11.11, 11.13, 11.15_

  - [ ]* 1.3 Write unit tests for CheckResult building and serialization
    - One example per key group (ledger, fields, consistency, forensics, pipeline), the null `risk` case, the `highlight` null case, `demo` true and false, JSON round-trip of one full result
    - _Requirements: 11.1, 11.5, 11.6, 11.7, 11.13_

- [ ] 2. Implement Feature_Builder
  - [x] 2.1 Implement the feature vector
    - In `src/soibill/fusion/features.py`: `FEATURE_NAMES` (21, fixed order), `FeatureVector`, `build` (pure, total, never raises; NaN for null sources and for features 12 to 16 when Forensics_Available is false while 17 to 20 still come from ImageMeta; out-of-range values clipped, infinite values become NaN, both with `EVIDENCE_OUT_OF_RANGE`; NaN in stays NaN with no flag), `feature_names_match`
    - No free text of the bill is read by any feature
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

  - [ ]* 2.2 Write property test for Feature_Builder
    - **Property 10: Feature_Builder always returns exactly 21 finite-or-NaN values**
    - Include out-of-range, infinite and NaN source values, every layer status, and `Forensics_Available` false
    - **Validates: Requirements 3.1, 3.2, 3.4, 3.5, 30.14**

- [ ] 3. Implement Decision_Table, Rules_Only_Scorer and Hard_Rules
  - [x] 3.1 Implement rules-only scoring and the Decision_Table (SKIPPED_NOT_DEPLOYED: no flag, reduced_confidence true)
    - In `src/soibill/fusion/rules.py`: `rules_only_score` (largest of the four terms, inputs clipped first, null, NaN or infinite terms omitted, 0.0 when all omitted, 4 decimals, no I/O), `retake_condition`, `confirmed_match`, `reduced_confidence` (exact condition of Requirement 4.9), `evaluate` (rows in the fixed order of Requirement 4.1, flags `RETAKE_PHOTO`, `NO_LEDGER_REDUCED_CONFIDENCE`, `LEDGER_AMBIGUOUS`, `LEDGER_UNAVAILABLE`, `LEDGER_NOT_CONSULTED`, `LEDGER_MATCH_INCOMPLETE`, `TXN_ID_NOT_COMPARED`, `FORENSICS_PENDING` (layer_status PENDING), `FORENSICS_UNAVAILABLE` (not pending and not skipped), `IMAGE_SIGNALS_DISAGREE`, `CONSISTENCY_VIOLATIONS_PRESENT`), no clock, random source or network
    - Thresholds and weights come only from `config.py` or the Fusion_Artifact, never from literals in this module
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12, 4.13, 6.7, 7.1, 7.2, 7.3, 7.5, 7.6_

  - [x] 3.2 Implement Hard_Rules
    - In `src/soibill/fusion/hard_rules.py`: `SEVERITY`, `HardRulesOutcome`, `apply` (HR1: RECEIVED only for a Confirmed_Match, else NOT_FOUND; HR2: mismatched `amount_vnd` gives at least TAMPERED_SUSPECTED; risk floored to `risk_threshold` with `risk_raw` kept and `risk_level` high on escalation; `hard_rules_applied` lists only `HR1` or `HR2` that changed the verdict)
    - Only keeps or raises Severity, idempotent, identical code path for `risk_source` `model` and `rules_only`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.10_

  - [x]* 3.3 Write property test for hard rule 1
    - **Property 1: Hard rule 1, RECEIVED requires Confirmed_Match**
    - At least 10,000 generated examples
    - **Validates: Requirements 5.2, 30.1, 30.3**

  - [x]* 3.4 Write property test for hard rule 2
    - **Property 2: Hard rule 2, mismatched amount always escalates**
    - At least 10,000 generated examples
    - **Validates: Requirements 5.3, 30.2, 30.3**

  - [ ]* 3.5 Write property test for Hard_Rules monotonicity and idempotence
    - **Property 3: Hard_Rules only raise Severity and are idempotent**
    - Run for both `risk_source` values and check `hard_rules_applied`
    - **Validates: Requirements 5.1, 5.5, 5.6, 5.7, 5.10, 30.9**

  - [ ]* 3.6 Write property test for the Decision_Table
    - **Property 4: Decision_Table rows and flags are a pure function of the Evidence_Set and Risk**
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.11, 4.12, 4.13**

  - [ ]* 3.7 Write property test for reduced_confidence
    - **Property 5: reduced_confidence is exactly the documented condition**
    - **Validates: Requirements 4.9, 30.6**

- [ ] 4. Implement Risk_Model wrapper
  - [ ] 4.1 Implement Fusion_Artifact loading and scoring — **Hoãn 28/11: chờ trưởng nhóm về Fusion_Artifact; chạy rules-only, `build_check_result` nhận `model` để gắn sau**
    - In `src/soibill/fusion/merger.py`: `FusionArtifact`, `ArtifactError` (`FILE_MISSING`, `PARSE_ERROR`, `FEATURE_NAMES_MISMATCH`, `THRESHOLD_TABLE_INCOMPLETE`, `THRESHOLD_OUT_OF_RANGE`, `MODEL_ERROR`), `load_artifact` (returns an error value, never raises or substitutes a default; checks all four Threshold_Table entries, range 0.0 to 1.0 and `medium_threshold <= risk_threshold`), process-global load-once cache, `score` (raw LightGBM output through the non-decreasing isotonic calibrator, 4 decimals, deterministic), `risk_level`, `check_not_stale`
    - Only this module imports LightGBM; read the model, calibrator and metadata files named in the artifact file
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.8, 6.9, 6.10, 6.12_

  - [ ]* 4.2 Write unit tests for Risk_Model
    - One example per `ArtifactError` cause, artifact reuse across two calls (loader call count), `risk_level` at the exact `medium_threshold` and `risk_threshold` boundaries, a calibrator that is non-decreasing on a grid, `check_not_stale` with an earlier, equal and later lock date
    - _Requirements: 6.2, 6.5, 6.8, 6.10, 6.12_

- [ ] 5. Implement Explanation_Verifier and templates
  - [ ] 5.1 Implement the verifier — **Bỏ 28/11: không có Explainer nên không có ứng viên cần kiểm; template được test trực tiếp**
    - In `src/soibill/fusion/verifier.py`: `FORBIDDEN_TERMS`, `CONTRADICTING_PHRASES` (single source of truth, including the Vietnamese equivalents of "valid", "genuine" and "verified" for NOT_FOUND and TAMPERED_SUSPECTED), `RejectReason` (a to g), `verify` (checks a to g in order, case-insensitive after Unicode NFC), `allowed_numbers` and the allowed-term list builder
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 10.4_

  - [x] 5.2 Implement templates and stop points
    - In `src/soibill/fusion/templates.py`: `explanation_template` for each Verdict and each condition `default`, `no_ledger`, `retake`, `ledger_unavailable`, `clean_image`, and `stop_point` with precedence retake, then ledger unavailable, then no ledger, then the Verdict default; Vietnamese text keyed to the English reference texts of Requirement 9
    - No text states or implies that the image is unedited, genuine or verified
    - _Requirements: 9.6, 9.7, 9.8, 9.9_

  - [ ]* 5.3 Write property test for the verifier
    - **Property 12: Explanation_Verifier soundness and rejection-sensitivity**
    - Grammar-based candidate strings with controlled sentence and word counts; mutation tests that insert one forbidden term or one digit run outside Allowed_Numbers
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4, 10.4, 30.10**

  - [ ]* 5.4 Write property test for templates
    - **Property 13: Every Explanation_Template passes its own verifier**
    - **Validates: Requirements 9.6, 9.9, 30.11**

- [ ] 6. Implement Explainer
  - [ ] 6.1 Implement the Evidence_JSON builder and the Bedrock call — **Bỏ 28/11: bỏ Explainer Nova Micro, giải thích dùng template**
    - In `src/soibill/fusion/explain.py`: `EvidenceJson`, `build_evidence_json` (no free-text field, no image, no OCR text, no account number, sender name only when it matches `^[\p{L} .'-]{1,40}$`, `amount_vnd` only for RECEIVED), `BedrockClient` protocol, `explain` (one call, no retry, temperature 0, at most 200 output tokens, returns no candidate when fewer than 300 ms remain, the model ID is unset, the call fails or times out, or the response is not JSON with a string `explanation_vi`; strips a Markdown wrapper before parsing); log only token counts, or 0 with the cause
    - Add the `explanation` prompt to `aws/bedrock/prompts.yaml` with the rules of Requirement 8.4 and the evidence delimiters
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 10.2_

  - [ ]* 6.2 Write unit tests for the Explainer
    - Well-formed JSON, Markdown-wrapped JSON, malformed JSON, the exact 300 ms skip boundary, a client that raises, Evidence_JSON content (no free text, sender name regex accept and reject), no raw response in the captured log
    - _Requirements: 8.2, 8.3, 8.5, 8.6, 8.7, 8.10_

- [ ] 7. Compose the decision pipeline
  - [x] 7.1 Implement `build_check_result` (no Explainer: template only; optional `model` for task 4.1)
    - In `src/soibill/fusion/verdict.py`: wire Feature_Builder, Risk_Model or Rules_Only_Scorer, Decision_Table, Hard_Rules, Explainer and Explanation_Verifier in that order, with Hard_Rules called from this one place only and after nothing else that can change `verdict`, `risk` or `risk_level`
    - Replace an invalid Risk (NaN, infinite or outside 0.0 to 1.0) with the rules-only value and add `RISK_INVALID`; use the rules-only path with `FUSION_MODEL_UNAVAILABLE` for any `ArtifactError` or model exception; set `risk_source`, `risk_calibrated`, `reduced_confidence`, `stop_point`, `model_version`, the `pipeline` projections and `explanation_source`; on a rejected candidate use the template and add `EXPLANATION_REJECTED`
    - After Hard_Rules, the only permitted change to `flags` is `EXPLANATION_REJECTED`
    - _Requirements: 4.10, 5.1, 5.4, 5.9, 6.8, 6.10, 7.3, 7.4, 8.8, 9.5, 9.7, 11.1, 11.3_

  - [ ]* 7.2 Write property test for no-ledger and retake conditions
    - **Property 6: No-ledger and retake conditions never return RECEIVED**
    - **Validates: Requirements 4.3, 4.6, 30.6, 30.7**

  - [ ]* 7.3 Write property test for invalid Risk
    - **Property 7: Invalid Risk is replaced by the rules-only value, never silently used**
    - Stub model outputs include NaN, infinity and values outside 0.0 to 1.0
    - **Validates: Requirements 5.9, 30.4**

  - [ ]* 7.4 Write property test for monotonicity
    - **Property 8: Risk_Model and Rules_Only_Scorer are monotonic in the forensic and consistency evidence**
    - Run for `risk_source` `model` (stub monotone model) and `rules_only`
    - **Validates: Requirements 6.2, 6.6, 7.5, 30.5, 30.15**

  - [ ]* 7.5 Write property test for artifact failure fallback
    - **Property 9: A broken or missing Fusion_Artifact always falls back safely**
    - Inject each `ArtifactError` cause; assert Properties 1, 2, 5 and 7 still hold on the fallback output
    - **Validates: Requirements 6.8, 30.8**

  - [ ]* 7.6 Write property test for free text
    - **Property 11: Free text never influences the decision path**
    - Pairs that differ only in `message`, `status_text`, `app_name`, name text or OCR line text, including instruction-like strings
    - **Validates: Requirements 3.3, 10.1, 10.3, 30.17**

  - [ ]* 7.7 Write property test for Explainer outcomes
    - **Property 14: The Explainer never changes the decision, whatever its outcome**
    - Five simulated outcomes: accepted, rejected, timeout, error, skipped
    - **Validates: Requirements 8.8, 9.5, 30.12**

  - [ ]* 7.8 Write property test for result shape and forbidden content
    - **Property 15: CheckResult has the fixed shape and leaks nothing forbidden**
    - **Validates: Requirements 9.8, 11.1, 11.2, 11.4, 11.5, 11.6, 11.9, 11.10, 30.16**

  - [ ]* 7.9 Write property test for determinism and round-trip
    - **Property 16: CheckResult is deterministic except the documented excluded fields, and round-trips through JSON**
    - **Validates: Requirements 11.3, 11.12, 11.13, 30.13**

- [x] 8. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 9. Implement pure orchestration helpers
  - [x] 9.1 Implement `orchestrator_logic.py` — **Rút gọn 28/11: bỏ followup, Monotone_Update, cụm radar, CSV (xem docs/CRITICAL_PATH.md)**
    - In `src/soibill/fusion/orchestrator_logic.py`: `ValidationStep` and `first_failure` (order of Requirement 1.10), `Deadlines` and `compute_deadlines` (reader 3,000 ms, parallel stage the smaller of 2,200 ms and the remaining time to 4,300 ms, Explainer the smaller of 1,000 ms and the time to `explain_cutoff`), the four Synthetic_Result builders (the forensics one is the Pending_Result), `build_followup_input` (layer 4 request plus the Evidence_Set without OCR lines and with `message`, `status_text`, `app_name` values nulled), `forensics_state_after`, `monotone_update(stored, followup)` (Requirement 2.14), `format_check_id` and `parse_check_id`, `is_queued`, `is_expired`, `build_timings`, `fingerprint`, `cluster_checks`, `escape_csv_field`, `parse_daily_check_limit`, `parse_demo_mode`
    - All functions pure and total; the clock is passed in, never read
    - _Requirements: 1.7, 1.10, 2.2, 2.3, 2.4, 2.5, 2.6, 2.11, 2.14, 2.15, 12.1, 12.2, 12.6, 12.7, 14.10, 16.3, 22.1, 22.2, 22.3, 22.5_

  - [ ]* 9.2 Write property test for timings
    - **Property 17: timings_ms is internally consistent**
    - **Validates: Requirements 2.11**

  - [ ]* 9.3 Write property test for validation ordering
    - **Property 20: Validation rule ordering always reports the first failure**
    - Cover the orderings of Requirements 1.10, 13.10 and 14.15
    - **Validates: Requirements 1.10, 13.10, 14.15**

  - [ ]* 9.4 Write property test for Check_Id
    - **Property 21: Check_Id format and parse/format inverse**
    - **Validates: Requirements 1.7, 30.18**

  - [ ]* 9.5 Write property test for queued and expiry rules
    - **Property 22: queued and expiry rules are exact biconditionals**
    - **Validates: Requirements 12.2, 12.6**

  - [ ]* 9.6 Write property test for clustering
    - **Property 23: Clustering is deterministic, order-independent, and respects the size and shop thresholds**
    - Include a permutation strategy and `None` `seller_hash` values
    - **Validates: Requirements 22.1, 22.2, 22.3, 22.5, 30.19**

  - [ ]* 9.7 Write property test for CSV escaping
    - **Property 24: CSV export escapes formula-injection characters and nothing else**
    - **Validates: Requirements 14.10**

  - [ ]* 9.8 Write property test for environment parsing
    - **Property 28: Environment variable parsing falls back to the documented default**
    - **Validates: Requirements 16.3**

  - [ ]* 9.9 Write property test for Monotone_Update
    - **Property 31: Monotone_Update never lowers Severity and never introduces RECEIVED**
    - **Validates: Requirements 2.14, 2.15**

- [ ] 10. Implement Fusion_Handler
  - [x] 10.1 Implement the handler
    - In `aws/lambda/handler_fusion.py`: validate the Evidence_Set shape, load the Fusion_Artifact, Brand_Template metadata and `explanation` prompt once at global scope (log `cold_start` true with the start-up time as integer milliseconds), call `verdict.build_check_result`, record `timings_ms.fusion` from handler start through the end of Hard_Rules and `timings_ms.explain` separately, return the result without storage fields
    - Missing `FUSION_MODEL_PATH` takes the rules-only path; missing `BEDROCK_EXPLAIN_MODEL_ID` takes the template path; catch-all guard so no exception escapes
    - Route every logged name or account value through Log_Masker; never log the Evidence_JSON name values, the raw Nova response, OCR text or image content
    - _Requirements: 6.5, 6.8, 16.1, 16.2, 16.5, 17.2, 17.3_

  - [ ]* 10.2 Write unit tests for Fusion_Handler
    - A mocked Bedrock client and a mocked artifact: one example per terminal shape (model path, rules-only path, template path, explanation rejected), cold-start log entry, artifact reuse across two invocations
    - _Requirements: 6.5, 8.6, 9.5, 17.3_

  - [ ]* 10.3 Write property test for log masking
    - **Property 27: Log masking never leaks a masked value verbatim**
    - Applied to every log line captured from the Fusion_Handler and Orchestrator test runs, using fixtures that carry account numbers and names
    - **Validates: Requirements 16.1, 30.16**

- [ ] 11. Implement the Orchestrator
  - [x] 11.1 Implement intake and the check pipeline
    - Thêm 28/11 (mốc 1.5): khi mã giao dịch khớp sổ (`txn_id` trong `matched_on`), `PutItem` có điều kiện `attribute_not_exists` một mục `txn#<SHA-256 của txn_id đã chuẩn hóa>` (TTL 7 ngày) vào Checks_Table; nếu điều kiện thất bại thì gọi `build_check_result(..., txn_already_checked=True)` để thêm cờ `TXN_ALREADY_CHECKED`
    - In `aws/lambda/orchestrator.py`: required-env check (503 `SERVICE_UNAVAILABLE`, names only logged), `X-Client-Token` validation, `POST /uploads` (presigned POST, 300 s expiry, size 1 to 10,485,760 bytes, entropy of at least 128 bits, no file name), `POST /check` with the validation order from `first_failure`, content-based format, size and decode checks (object deleted, no layer called, no check written on rejection), per-token daily limit with `Retry-After`, atomic Check_Id counter, layer 1 then layers 2 and 3 in parallel with the deadlines of `compute_deadlines`, the Pending_Result for layer 4 with `layer_status.forensics` `PENDING` or `SKIPPED_CONFIRMED_MATCH`, Followup_Input with the layer 4 request of Requirement 2.7, the asynchronous Forensics_Followup invocation (`InvocationType=Event`, payload `{check_id}`) unless Confirmed_Match holds, `forensics_state` `PENDING`, `SKIPPED` or `FAILED` (failed invoke or `NOT_STORED`), Synthetic_Result substitution on timeout, error or interface violation, Fusion_Handler call with `explain_cutoff` and the 4,900 ms safe default, `layout_fingerprint`, `queued`, `queue_bucket`, `queue_time`, the Checks_Table write with one retry and the `NOT_STORED` flag, fresh presigned URLs, `timings_ms`
    - `seller_id` absent gives a `no_ledger` ReconcileResult with `layer_status.ledger` = `SKIPPED_NO_SELLER`; never raise out of the handler once Requirement 1 checks pass; every error is the two-key JSON form with a message of 1 to 160 characters and no forbidden wording; 404 uses `CHECK_NOT_FOUND`; bodies over 16,384 bytes return 413 `INVALID_REQUEST`
    - Orchestration and AWS calls only; every decision is delegated to `orchestrator_logic.py` and `fusion/`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12, 12.1, 12.2, 12.3, 12.5, 12.7, 12.8, 15.3, 15.7, 15.8, 16.2, 16.5, 16.10_

  - [x] 11.2 Implement seller routes and the read-only ledger view — **Rút gọn 28/11: chỉ `GET /check/{id}` và `DELETE /check/{id}`; bỏ history và ledger view**
    - In `aws/lambda/orchestrator.py`: `GET /check/{id}` (ownership by `owner_hash`, expired items treated as absent, the current stored CheckResult including any follow-up update, fresh presigned URLs, `Cache-Control: no-store`), `GET /checks` (limit 1 to 50, cursor bound to the Client_Token, newest first, summary fields), `DELETE /check/{id}` (delete image, heatmap and item; 500 and item kept when any deletion fails)
    - New `aws/lambda/handler_ledger_view.py`: `GET /ledger/status` and `GET /ledger` (separate function, queries only, `seller_id` validated to 1 to 64 characters, no full account number, `updated_at` derived as `expires_at` minus 604,800 s in +07:00)
    - Return `CHECK_NOT_FOUND` for an invalid owner, expired, deleted or unknown id so ownership is never revealed
    - _Requirements: 12.6, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.9, 13.10_

  - [ ] 11.3 Implement officer routes — **Bỏ 28/11: Officer Console ngoài phạm vi**
    - In `aws/lambda/orchestrator.py`: `GET /officer/queue` (filters, counts, `shop_` prefix from `seller_hash`), `GET /officer/checks/{id}`, `POST /officer/checks/{id}/decision` (replaces the current decision, keeps `decision_history`, never changes `verdict` or `risk`), `POST /officer/checks/{id}/alert` (409 `DECISION_REQUIRED` unless the current decision is `CONFIRMED`; alert record from the fixed non-accusatory message list; SNS publish without any name, account or amount), `GET /officer/export.csv` (header fixed, `escape_csv_field` on every value, no PII), `GET /officer/clusters`, `GET /officer/templates`, `GET /officer/thresholds` (read-only), `GET /officer/report` (`fusion` key of `data/metrics/evaluation-results.json`, `NOT_AVAILABLE` with the missing key name)
    - 401 without a valid JWT, 403 without the Officer group, 400 for every invalid input of Requirement 14.15 with no stored data changed; no route locks, suspends or blocks any account or payment
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.11, 14.12, 14.13, 14.14, 14.15, 22.1, 22.4_

  - [ ]* 11.4 Write unit tests for the Orchestrator
    - A mocked layer client set, Checks_Table and S3 for one example per route and per error branch in the Error Handling table; a call-order test (layer 1 awaited before layers 2 and 3 start, layer 4 never called, Fusion_Handler called once after both results, Forensics_Followup invoked asynchronously after the write and not invoked under Confirmed_Match); `NOT_STORED` on a failing write; the daily-limit 429 with `Retry-After`; oversized body 413; decision then alert gating; CSV header and one escaped value
    - _Requirements: 1.5, 1.7, 2.1, 12.5, 14.7, 14.10, 15.3, 15.8_

  - [ ]* 11.5 Write property test for layer failure handling
    - **Property 18: Synthetic_Result substitution never blocks downstream layers**
    - Four layers, timeout and error modes, and each interface violation (missing key, bad status, wrong type)
    - **Validates: Requirements 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 30.18**

  - [ ]* 11.6 Write property test for Fusion_Handler failure
    - **Property 19: Fusion_Handler failure always yields the documented safe default**
    - **Validates: Requirements 2.9, 2.10**

  - [ ]* 11.7 Write property test for queue counts and decisions
    - **Property 25: Officer queue counts and decision history are exact**
    - **Validates: Requirements 14.2, 14.3, 14.5, 14.6, 14.7**

  - [ ]* 11.8 Write property test for ownership and pagination
    - **Property 26: Ownership and pagination on seller routes**
    - Several `owner_hash` values, expired and deleted checks, cursor traversal
    - **Validates: Requirements 13.2, 13.3, 13.4, 13.5**

  - [ ] 11.9 Implement Forensics_Followup — **Bỏ 28/11: followup ngoài phạm vi, phương án A**
    - In `aws/lambda/followup.py`: read the item of `check_id` (stop with no write when absent, expired, deleted or not `PENDING`), call the layer 4 function synchronously with the stored request and a 25,000 ms deadline (Pending_Result with `layer_status.forensics` `TIMEOUT` or `ERROR` on failure or interface violation), rebuild the complete Evidence_Set from Followup_Input, call Fusion_Handler with `explain_cutoff` 3,000 ms after the call, apply `monotone_update`, and write one conditional `UpdateItem` (`attribute_exists(check_id) AND forensics_state = :pending`) that sets `forensics_state` `DONE` or `FAILED`, removes Followup_Input and adds `timings_ms.forensics` and `timings_ms.followup_total`; a failed condition writes nothing
    - Catch-all guard: never raise; on an internal error try the same conditional update to `FAILED` with `FORENSICS_UNAVAILABLE`; log only `check_id`, statuses and timings through Log_Masker
    - _Requirements: 2.6, 2.11, 2.13, 2.14, 2.15, 2.16, 12.1, 16.2_

  - [ ]* 11.10 Write unit tests for Forensics_Followup
    - Mocked layer 4, Fusion_Handler and Checks_Table: DONE path that raises NOT_FOUND to TAMPERED_SUSPECTED, keep path with `VERDICT_KEPT_AFTER_FORENSICS`, layer 4 timeout giving `FAILED`, item deleted before the write (no write), item already `DONE` (no layer call), conditional-check failure handled without an exception
    - _Requirements: 2.13, 2.14, 2.15, 2.16_

- [ ] 12. Declare infrastructure
  - [ ] 12.1 Extend the SAM template with API, functions, tables and bucket rules — **Rút gọn 28/11: không có hàm forensics, followup, ledger view, JWT authorizer, SNS**
    - In `aws/template.yaml`: one HTTP API with all routes of Requirement 15.1, default throttling 10 rps with burst 20 and `POST /check` 2 rps with burst 5, CORS limited to `ALLOWED_ORIGIN` (no wildcard; methods `GET, POST, DELETE, OPTIONS`; headers `Content-Type, X-Client-Token, Authorization`), the JWT authorizer for `/officer`, Orchestrator (timeout at most 10 s), Fusion_Handler (timeout 1 to 5 s, memory 256 to 1,024 MB, packaging that includes LightGBM and the artifact), Forensics_Followup (timeout 40 s, memory 256 to 512 MB, `EventInvokeConfig` with `MaximumRetryAttempts` 0 and `MaximumEventAgeInSeconds` 60) and the ledger-view function, the `checks` table (on-demand, TTL on `expires_at`, GSIs `owner_hash` + `created_at` and `queue_bucket` + `queue_time`), the Upload_Bucket lifecycle rules deleting `uploads/` and `heatmaps/` after 7 days, public access blocked, bucket CORS for `ALLOWED_ORIGIN` only, the SNS alert topic, all environment variables from parameters
    - Required parameter `ExecutionRoleArn` (the organizer role `hackathon-bedrock-lambda`) used by every function; no IAM role, policy, user or access key in the template. Remove the `CreateRoles` condition and the roles added by bill-reader and ledger-reconcile. Grant access only through resource-based policies (Requirement 16.6): Upload_Bucket policy (`s3:GetObject`, `PutObject`, `DeleteObject` on objects, `s3:ListBucket` on the bucket), `ResourcePolicy` on Checks_Table (GetItem, PutItem, UpdateItem, Query, DeleteItem on the table and its indexes) and on Ledger_Table (GetItem, Query), `AWS::Lambda::Permission` for the role on the reader, ledger, consistency, forensics, fusion and follow-up functions, SNS topic policy for `sns:Publish` when the topic exists. Every function logs to `/aws/lambda/<function name>` declared with 7-day retention. Bedrock needs no template permission (the role already allows Nova). Write `docs/DEPLOY.md` for deployment from AWS CloudShell in us-east-1: upload or clone the repo, copy `models/forensics/model.onnx` from S3 or upload, `sam build`, `sam deploy --guided` (no IAM capability is needed because the template creates no IAM resource), load the ledger with `python -m soibill.ledger.loader`, build and upload the frontend
    - _Requirements: 2.16, 12.3, 12.4, 13.8, 15.1, 15.2, 15.4, 16.3, 16.6, 16.7, 16.11, 16.12, 17.7_

  - [ ] 12.2 Add the static site — **Hoãn 28/11: chờ trưởng nhóm về CloudFront**
    - In `aws/template.yaml`: private S3 bucket for the web app behind CloudFront with origin access control, HTTPS only, and the CloudFront domain wired into `ALLOWED_ORIGIN`; no AWS Budgets resource (Billing is blocked in the sandbox account, Requirement 15.5)
    - _Requirements: 15.4, 15.5, 15.6_

  - [ ]* 12.3 Write smoke tests for infrastructure and security
    - Parse `aws/template.yaml` and assert the routes, throttling values, CORS origin, table TTL and both GSIs, bucket lifecycle rules, Lambda timeouts and memory, that no IAM role or Budgets resource is declared, that every function uses `ExecutionRoleArn`, the resource-based policies of Requirement 16.6 and the CloudFront setup; scan `src/soibill/fusion/`, `aws/lambda/orchestrator.py`, `aws/lambda/handler_fusion.py`, `aws/bedrock/prompts.yaml` and `frontend/src/` for `(AKIA|ASIA)[A-Z0-9]{16}` and secret-like assignments (expect 0 matches); assert no real bank name or logo
    - _Requirements: 12.3, 12.4, 13.8, 15.1, 15.2, 15.4, 15.5, 15.6, 16.4, 16.6, 16.9, 17.7_

- [x] 13. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 14. Implement the web app
  - [x] 14.1 Create the frontend foundation
    - In `frontend/`: `types/check.ts` mirroring the CheckResult exactly (no `any`), `api/soibillApi.ts` (thin fetch wrapper for every route, attaches `X-Client-Token` or `Authorization`, throws `ApiError{error_code, message}`, sends requests only to the API origin, presigned URLs and the app origin), `state/clientToken.ts` (`crypto.getRandomValues`, at least 128 bits, `localStorage`), `i18n/vi.ts` (every user-facing string by key, Vietnamese text, English reference texts from the requirements), an `escapeText` helper, `App.tsx` route shell (bottom navigation in Seller_App, sidebar in Officer_Console), `main.tsx`, the Vitest and fast-check setup; no third-party scripts, fonts or stylesheets
    - The Simulated_Label component shown while `DEMO_MODE` is true
    - _Requirements: 18.1, 18.8, 20.6, 21.1, 21.9, 23.7, 23.8_

  - [ ]* 14.2 Write property test for string escaping
    - **Property 30: Frontend string escaping never renders raw HTML**
    - fast-check with `numRuns` of at least 100; strings include tags, script text, `&`, quotes and control characters
    - **Validates: Requirements 23.8**

  - [x] 14.3 Implement the Seller_App home and upload flow — **Rút gọn 28/11: bỏ chip trạng thái sổ và 5 lượt gần nhất (cần ledger view, history)**
    - `BillUploader.tsx` (drag and drop, file choice, camera capture, clipboard paste; client-side sniff of leading bytes for PNG or JPG and size 1 to 10,485,760 bytes; on failure send nothing, keep state, and say whether format or size failed), `SellerDashboard.tsx` home (ledger status chip with the linked and not-linked texts, five-layer progress state, last 5 checks with verdict chips by text and icon, "No checks yet" empty state), the flow `POST /uploads` then upload then `POST /check`, "Try again" that repeats from `POST /uploads` with the image kept in memory and discarded once a result is shown or the user leaves the step
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7, 20.7_

  - [x] 14.4 Implement the result screens
    - `ResultCard.tsx`, `Heatmap.tsx`, `EvidenceTable.tsx` with the TAMPERED_SUSPECTED, NOT_FOUND and RECEIVED layouts, the `reduced_confidence` note, the "Estimate" label while `risk_calibrated` is false, null `risk`, null `heatmap_url` and null `highlight` handling, the three evidence groups, the per-field table, the extra notice for `IMAGE_SIGNALS_DISAGREE` or `CONSISTENCY_VIOLATIONS_PRESENT`, the "Retake photo" button on `RETAKE_PHOTO`, "Delete this check", the heatmap overlay at the image pixel size with an opacity control and alt text, focus moved to the result heading and an `aria-live` announcement; while `forensics_state` is `PENDING`, "Image check in progress" and polling of `GET /check/{id}` every 2 s for at most 40 s, the "verdict was updated" announcement when the verdict changes, the timeout text after 40 s and "Image could not be checked" on `FAILED`
    - Verdict, `verdict_vi`, `risk`, `risk_level`, `stop_point` and `explanation_vi` are shown exactly as returned; no numeric comparison of `risk`, `image_score` or `forensic_score` anywhere in `frontend/src/`; the NOT_FOUND text never implies the image is unedited
    - _Requirements: 7.4, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8, 19.9, 19.10, 23.2, 23.3, 23.6_

  - [ ] 14.5 Implement History, Ledger and Settings — **Bỏ 28/11: history, ledger, settings ngoài phạm vi**
    - `HistoryList.tsx` and the Seller_App tabs: History with `next_cursor` pagination linking to the result screen, Ledger with `txn_id` deep link from a result, Settings with Seller_Id entry (1 to 64 characters), privacy text and app version; loading indicator with an accessible label, a 3-row skeleton for lists, error state with the `error_code` message and a retry button, empty state with one next-step sentence; include `seller_id` in later `POST /check` calls once saved
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5, 20.7_

  - [x] 14.6 Implement the demo scenarios — **Rút gọn 28/11: kịch bản 1 đến 3; bỏ kịch bản 4 (cần F2) và script chuẩn bị**
    - "Try a scenario" panel with four buttons that submit stored images from `frontend/public/demo/` through the normal upload and check path (demo Seller_Id for scenarios 1 to 3, none for scenario 4), the Simulated_Label beside it, `frontend/public/demo/manifest.json` with the expected first-phase and final verdicts and `forensics_state` (scenario 1 `SKIPPED`; scenarios 3 and 4 checked after `DONE`), `frontend/public/demo/README.md` recording `GLOBAL_SEED`, the generation date, the demo Seller_Id and the expected results, and `scripts/prepare-demo-scenarios.py` that copies the four chosen simulated-brand images from the generated set and adds the ledger entries scenarios 1 and 3 need to `data/soibill-vn/ledger-mock/ledger.json`
    - Only the simulated brand Ví Mẫu is used
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.8_

  - [ ] 14.7 Implement the Officer_Console queue and detail panel — **Bỏ 28/11: Officer Console ngoài phạm vi**
    - `RiskOfficer.tsx` (desktop layout from 1,024 px, sidebar with the five entries) with the queue table and filter tabs with counts, the "never locks accounts automatically" note, the detail panel with the five-step pipeline summary from `pipeline` (including "Not available" and "None" cases), explanation, image with heatmap toggle, per-field table, and the "Confirm", "Not an issue" and "Send alert to shop" buttons (alert disabled with the "Confirm first" message until the decision is `CONFIRMED`, disabled again after a later `NOT_AN_ISSUE`), "Download CSV", loading, error and empty states
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.5, 21.6, 21.9, 21.10, 21.11, 21.12_

  - [ ] 14.8 Implement radar, templates, thresholds and report views — **Bỏ 28/11: radar và Officer Console ngoài phạm vi**
    - In `RiskOfficer.tsx` and new view components: Radar view (size, shop count, shared traits, the "Suggested grouping" label, no words "ring", "gang", "fake" or "fraud"), "Known layout templates" view, read-only "Threshold settings" view with no input control, and the "Measurement report" view that renders the `fusion` key exactly as stored with no rounding or default, shows each negative result in its own section, `GLOBAL_SEED`, run date and group sizes, the non-commercial and simulated-data line, and `NOT_AVAILABLE` with the missing key name
    - _Requirements: 21.7, 21.8, 22.3, 22.6, 29.1, 29.2, 29.3, 29.4, 29.5, 29.6_

  - [ ]* 14.9 Write component tests for the Seller_App
    - Vitest and React Testing Library: one example per result-screen branch (RECEIVED, NOT_FOUND, TAMPERED_SUSPECTED, null `risk`, null heatmap, null highlight), the file validation rejections (format and size), "Try again" repeating from `POST /uploads`, the linked and not-linked chips, loading, error and empty states, the four demo scenarios wired to the manifest
    - _Requirements: 18.2, 18.4, 18.6, 19.2, 19.3, 19.4, 20.4, 20.5, 24.1_

  - [ ]* 14.10 Write component tests for the Officer_Console
    - The alert button disabled and enabled transitions tied to the Decision_Record, the filter counts, the pipeline summary null cases, the read-only thresholds view (no inputs), `NOT_AVAILABLE` rendering in the report view
    - _Requirements: 21.3, 21.5, 21.7, 29.5_

  - [ ]* 14.11 Write static checks and audits for the frontend
    - A test that scans `frontend/src/` for comparisons of `risk`, `image_score` or `forensic_score` against numeric literals (expect 0 matches), a test for requests to origins other than the API, presigned URLs and the app origin, an axe-core pass over both apps, and a Lighthouse CI configuration checking performance at least 90, accessibility at least 90 and initial JavaScript at most 250 KB gzip
    - _Requirements: 23.1, 23.4, 23.6, 23.7_

- [x] 15. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 16. Implement the evaluation harness
  - [ ] 16.1 Implement protocol, guards and report storage — **Bỏ 28/11: Evaluation_Harness ngoài phạm vi**
    - In `src/soibill/fusion/evaluation/protocol.py`: read-only loaders for the notebook outputs, a writer that touches only the top-level `fusion` key of `data/metrics/evaluation-results.json` and leaves every other key and every notebook unchanged, `NOT_AVAILABLE` with the missing key when an input is absent (no default or estimate), dataset README check for `GLOBAL_SEED` and a YYYY-MM-DD date (covering `data/soibill-vn/generated/`, `frontend/public/demo/`, Injection_Set_30 and Member_Set_50, error naming each README that lacks one), test-split run-once guard (non-zero exit and a clear message when the test-run record exists, stored results unchanged), the stale-lock check from `merger.check_not_stale`, the same seeded random post-processing before layer 1 for every genuine and altered image, the negative-result recorder (measured value, target, cause of at most 300 characters, identifiers K1, K2, K3), Reference_Points comparison helper (TruFor 0.751, DocTamper 0.563, GPT-4o 0.509; higher, equal or lower)
    - Use only the simulated brands
    - _Requirements: 6.12, 25.1, 25.2, 25.3, 25.4, 25.5, 25.6, 25.7, 25.8, 25.9_

  - [ ] 16.2 Implement the full-system metrics — **Bỏ 28/11: Evaluation_Harness ngoài phạm vi**
    - In `src/soibill/fusion/evaluation/metrics.py`: AUC with a 95% bootstrap interval (1,000 resamples, seed `GLOBAL_SEED`) and genuine and altered counts, Catch_Rate per F1, F2, F3-perfect, F3-errors and F4 and the False_Alarm_Rate (percentages with one decimal and group sizes), the separate `linked` and `no_ledger` False_Alarm_Rate against 1.0%, Brier score and expected calibration error (10 equal-width bins), the RECEIVED acceptance rate for Group_Genuine and for F3 and F4, the `rules_only` share, scoring every test bill twice from the same layer outputs (model and rules-only) within the single test-split invocation and naming each group where rules-only is at least as good, the AIForge_Doc-part AUC against 0.751, and the Member_Set_50 count against 0 to 1
    - Thresholds are read from the Fusion_Artifact locked on the validation split; none is tuned on the test split
    - _Requirements: 25.1, 26.1, 26.2, 26.3, 26.4, 26.5, 26.6, 26.7, 26.8_

  - [ ] 16.3 Implement the ablation — **Bỏ 28/11: Evaluation_Harness ngoài phạm vi**
    - In `src/soibill/fusion/evaluation/ablation.py`: the four Ablation_Config feature masks (`forensics_only`, `forensics_consistency`, `ledger_consistency`, `all_layers`, with `reader_read_count` kept in all), a separate Risk_Model per configuration trained on the same train split, calibration set and `GLOBAL_SEED`, a threshold per configuration locked on the validation split at most 1.0% False_Alarm_Rate, the table of Catch_Rate by group and configuration with group sizes and the best configuration per group, K3 recorded when `all_layers` is not strictly best in a group (a tie counts), and the Baseline_TxnId_Only Catch_Rate beside the table; every configuration uses the same images, post-processing and layer outputs; feature rows are read from the notebook outputs and reported `NOT_AVAILABLE` when absent
    - _Requirements: 27.1, 27.2, 27.3, 27.4, 27.5, 27.6_

  - [ ] 16.4 Implement injection, latency, cost and demo reports — **Bỏ 28/11: Evaluation_Harness ngoài phạm vi**
    - In `src/soibill/fusion/evaluation/performance.py`: Injection_Set_30 pass count against 30 of 30 with the Explanation_Verifier rejection count and each differing image listed, warm p50 and p95 of `timings_ms.total` and of `reader`, `parallel`, `fusion` and `explain` over at least 100 warm requests (nearest rank, after at least 1 excluded warm-up) and over at least 5 cold-start requests as a separate group, cost per 1,000 bills split into Nova reading, Nova explanation, Lambda, DynamoDB, S3, API Gateway and CloudFront against 12.00 USD, average Nova explanation cost against 0.0015 USD, the follow-up delay p50 and p95 against 20,000 ms (Requirement 17.8, polling every 1 s), the four Demo_Scenario observed and expected verdicts (final verdict after the follow-up), the `explanation_source` = `template` share and the rejection letter counts; every miss recorded as a negative result with no target, request set or locked threshold changed
    - _Requirements: 10.5, 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.8, 24.7, 28.1, 28.2, 28.3, 28.4, 28.5, 28.6, 28.7_

  - [ ] 16.5 Implement the threshold locking script — **Bỏ 28/11: Evaluation_Harness ngoài phạm vi**
    - In `scripts/lock-fusion-thresholds.py` (not a notebook): read validation-split feature rows and scores from the notebook outputs (read-only), compute the rules-only constants and the rules-only Threshold_Table (`risk_threshold` at most 1% and `medium_threshold` at most 5% of the Group_Genuine bills of each Regime and Forensics_Available combination), verify the Fusion_Artifact Threshold_Table against the same rule, mark a combination with fewer than 100 Group_Genuine bills `UNDERSIZED` and refuse the artifact, write the rules-only values and lock date to `src/soibill/config.py`, and refuse to run on the test split
    - _Requirements: 6.3, 6.4, 7.2, 25.1_

  - [ ]* 16.6 Write property test for single test run and stale lock
    - **Property 29: A stale Fusion_Artifact lock date is always refused, and a second test-split run is always refused**
    - **Validates: Requirements 6.12, 25.2**

  - [ ]* 16.7 Write unit tests for the evaluation harness
    - AUC formatting and higher, equal and lower statements, K3 on a tie and on a regression, `UNDERSIZED` at 99 and 100 bills, `NOT_AVAILABLE` for empty, invalid and key-missing inputs, nearest-rank p95 on a fixed list, the `fusion` key written while other keys and notebook files stay byte-identical, README check naming each failing dataset
    - _Requirements: 25.2, 25.3, 25.5, 25.6, 25.7, 27.4_

  - [ ]* 16.8 Write integration examples and document the API
    - 1 to 3 examples against the deployed system (at least one RECEIVED and one NOT_FOUND) and a real Fusion_Artifact on a few fixed feature vectors, skipped when AWS credentials or the artifact are absent and kept within the AWS budget
    - Write `docs/API.md` with every route, key, error code and one example request and response, and a test that checks the documented keys against the CheckResult builder and the error codes against the Orchestrator
    - _Requirements: 11.14, 30.20_

- [ ] 17. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP; for a hackathon timeline, the critical path is tasks 1 to 3, 5, 7, 9 to 12 (including 11.9), 14.1, 14.3, 14.4, 14.6, 14.7 and 16.1 to 16.5
- Each task references specific requirements for traceability
- Property tests validate the 31 correctness properties in design.md; unit tests cover examples and edge cases
- The design text says the CheckResult has 22 top-level keys, but Requirement 11.1 lists 24 (with `forensics_state`); task 1.2 follows the requirement
- Notebooks under `notebooks/` are never edited by these tasks; the Fusion_Artifact and the metrics files they produce are only read
- The test split runs once only; every threshold is locked on the validation split
- Fusion_Dataset training itself happens in a Kaggle notebook; the harness trains only the four ablation models from the exported feature rows

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.1", "5.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "3.2", "3.6", "3.7", "4.1", "5.2", "5.3"] },
    { "id": 3, "tasks": ["3.3", "3.4", "3.5", "4.2", "5.4", "6.1"] },
    { "id": 4, "tasks": ["6.2", "7.1"] },
    { "id": 5, "tasks": ["7.2", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "7.9"] },
    { "id": 6, "tasks": ["8"] },
    { "id": 7, "tasks": ["9.1", "10.1"] },
    { "id": 8, "tasks": ["9.2", "9.3", "9.4", "9.5", "9.6", "9.7", "9.8", "9.9", "10.2", "10.3", "11.1"] },
    { "id": 9, "tasks": ["11.2"] },
    { "id": 10, "tasks": ["11.3", "11.9"] },
    { "id": 11, "tasks": ["11.4", "11.5", "11.6", "11.7", "11.8", "11.10", "12.1"] },
    { "id": 12, "tasks": ["12.2"] },
    { "id": 13, "tasks": ["12.3"] },
    { "id": 14, "tasks": ["13"] },
    { "id": 15, "tasks": ["14.1"] },
    { "id": 16, "tasks": ["14.2", "14.3", "14.7"] },
    { "id": 17, "tasks": ["14.4", "14.8"] },
    { "id": 18, "tasks": ["14.5"] },
    { "id": 19, "tasks": ["14.6"] },
    { "id": 20, "tasks": ["14.9", "14.10", "14.11"] },
    { "id": 21, "tasks": ["15"] },
    { "id": 22, "tasks": ["16.1"] },
    { "id": 23, "tasks": ["16.2", "16.3", "16.4", "16.5"] },
    { "id": 24, "tasks": ["16.6", "16.7", "16.8"] },
    { "id": 25, "tasks": ["17"] }
  ]
}
```
