# Implementation Plan: forensics-service

## Overview

Implement layer 4 of SoiBill in Python 3.12: per-field image forensics under `src/soibill/forensics/` (`inference.py`, `model.py`, `heatmap.py`, `scoring.py`, `threshold.py`, `image_meta.py`), the Lambda handler `aws/lambda/handler_forensics.py`, the container image `aws/lambda/Dockerfile`, and the SAM resources in `aws/template.yaml`. The plan is built bottom-up: shared config and result builders, the Threshold_Store, the Input_Preparer (tiling and stitching), the Forensics_Model (ONNX Runtime wrapper), the Heatmap_Builder, the pure scoring functions, the Meta_Extractor, then the handler, infrastructure, and finally the evaluation harness. Tests live in `tests/forensics/`. Hypothesis tests use `GLOBAL_SEED` and at least 100 examples, and each carries the tag `# Feature: forensics-service, Property N: <text>`. The ONNX session and the S3 client are mocked in unit and property tests; only 1 to 3 integration examples run the real exported model. The layer calls no LLM, Bedrock or other paid service. The shared Log_Masker from bill-reader (`src/soibill/utils/logger.py`) is reused unchanged. Notebooks in `notebooks/` and the notebook outputs `data/metrics/evaluation-results.json` and `data/metrics/trufor-baseline.json` are read-only: no task edits them. The original TruFor weights or code never enter `src/soibill/` or the container image. Only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa appear in code and test data.

## Tasks

- [ ] 1. Set up foundations
  - [ ] 1.1 Create package layout, configuration and core types
    - Create `src/soibill/forensics/__init__.py` and `tests/forensics/` with a shared `conftest.py` (Hypothesis profile: at least 100 examples, seed from `GLOBAL_SEED`, shrunk counterexample and seed printed on failure)
    - Extend `src/soibill/config.py` with `FORENSICS_MODEL_PATH`, `MODEL_INPUT_SIZE`, `TILE_OVERLAP_PX` (default 32, never below 32), `PHONE_SCREEN_RESOLUTIONS`, `REQUIRED_ENV_VARS` (`AWS_REGION`, `UPLOAD_BUCKET`, `FORENSICS_MODEL_PATH`, `GLOBAL_SEED`); read from the environment using the keys in `.env.example` (add any missing key there); no hard-coded bucket, region or secret
    - Define the value sets `Domain`, `Forensics_Status`, `Key_Field_Group`, `SCORED_FIELDS`, `KEY_FIELD_GROUPS`, the flag names `FIELD_BBOX_MISSING`, `FIELD_BBOX_OUT_OF_IMAGE`, `HEATMAP_NOT_STORED`, and the cause categories `LOAD_ERROR`, `RUNTIME_ERROR`, `INVALID_OUTPUT`, `TIMEOUT`, `THRESHOLDS_UNAVAILABLE`
    - _Requirements: 1.6, 7.3, 9.1, 10.5, 14.3, 15.4_

  - [ ] 1.2 Implement result builders and JSON serialization
    - In `src/soibill/forensics/result.py`: serialize/deserialize `ForensicsResult` (exactly nine top-level keys, `fields` always five entries in the fixed order, `forensics` object with exactly five keys, lowercase snake_case) and `ImageMeta`, preserving values, types and list order
    - Builders: `build_result` for OK/PARTIAL/NO_KEY_FIELDS, `build_invalid_result` (INVALID_INPUT), `build_unavailable_result` (MODEL_UNAVAILABLE with cause; keeps `image_meta` and `timings_ms` when the image was decoded), `build_config_error` (single key `error_code` = `CONFIG_ERROR`), and `build_timings` (keys `load`, `meta`, `inference`, `score`, `store`, `total`; non-negative integers; `total` not less than the others)
    - No string value in any result contains RECEIVED, NOT_FOUND, TAMPERED_SUSPECTED, "fake bill", "scam" or "fraud"; no pixel array, image content, account number or person name in the result
    - _Requirements: 1.1, 1.7, 10.1, 10.2, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 13.1, 13.3, 13.4, 13.5_

  - [ ]* 1.3 Write property tests for serialization and timings
    - **Property 24: ForensicsResult and ImageMeta JSON round-trip**
    - **Property 23: timings_ms is internally consistent**
    - Composite strategies that build valid result objects directly in the result shape, independent of the scoring pipeline
    - **Validates: Requirements 12.6, 12.8, 11.11, 20.5, 20.6**

- [ ] 2. Implement Threshold_Store
  - [ ] 2.1 Implement the threshold loader
    - In `src/soibill/forensics/threshold.py`: `DomainThresholds`, `ThresholdError` (`FILE_MISSING`, `FILE_INVALID`, `DOMAIN_MISSING`, `VALUE_OUT_OF_RANGE`), `load(path, domain)` that returns a typed error and never raises or substitutes a default, and `check_not_stale(lock_date, test_run_date, filename)` that returns an error naming the file and both dates when the lock date is later than the test-run date
    - Validate that each of the three Domain entries holds `field_threshold`, `image_threshold`, `pixel_threshold` in the range 0.0 to 1.0, together with `locked_on` (YYYY-MM-DD), `global_seed` and `validation_split_file`
    - No threshold value is written in the scoring code; the shipped `src/soibill/forensics/thresholds.json` is produced by task 12.5, not hand-written
    - _Requirements: 9.1, 9.4, 9.7, 9.8_

  - [ ]* 2.2 Write property test for broken Threshold_Store handling
    - **Property 20: A broken Threshold_Store never falls back to a default**
    - Inject file missing, invalid JSON, absent domain key and out-of-range value; assert a `ThresholdError` is returned and no default is used
    - **Validates: Requirements 9.7, 10.1**

- [ ] 3. Implement Input_Preparer
  - [ ] 3.1 Implement image preparation
    - In `src/soibill/forensics/inference.py`: `decode_image` (PNG or JPG only, content-based), `downscale_long_side` (long side exactly 2,000 when above 2,000, ratio preserved within 1 pixel), `to_rgb` (alpha composited on white), `build_model_input` (mean, standard deviation and channel order read from the ONNX metadata, never hard-coded; SRM channel with the kernels recorded in the ONNX metadata when the model uses it)
    - Never write the Prepared_Image or any tile to storage
    - _Requirements: 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.7, 15.4_

  - [ ] 3.2 Implement tile grid, padding and stitching
    - In `inference.py`: `Tile`, `compute_tile_grid(width, height, model_size, overlap)` (pure geometry; every pixel covered by at least one tile; overlap at least 32; last tile pulled back to the image edge), `pad_to_model_size` (zero-pad right and bottom), `stitch` (overlapping pixels combined by mean, output cropped to the Prepared_Image height and width)
    - _Requirements: 2.4, 2.5, 2.6, 20.4_

  - [ ]* 3.3 Write property test for downscaling
    - **Property 3: Downscaling preserves the long side and the aspect ratio**
    - Width and height from 1 to 4,000 with the long side forced above 2,000
    - **Validates: Requirements 1.4**

  - [ ]* 3.4 Write property test for tiling and overlap averaging
    - **Property 5: Tiling covers every pixel with bounded overlap and overlapping scores are averaged**
    - Width and height from 1 to 2,000; synthetic per-tile score arrays
    - **Validates: Requirements 2.4, 2.5, 20.4**

  - [ ]* 3.5 Write property test for pad and crop
    - **Property 6: Padding below the model input size round-trips through crop**
    - **Validates: Requirements 2.6**

- [ ] 4. Implement Forensics_Model
  - [ ] 4.1 Implement the ONNX Runtime wrapper
    - In `src/soibill/forensics/model.py`: `ModelFailure` enum, process-global `_SESSION` loaded once (`get_session`, CPU provider), `model_version` read from the ONNX metadata, `run_tiles` (total budget 3 s; any single tile failure, out-of-memory or timeout fails the whole call, never returning a partial set), `postprocess` (NaN or Inf anywhere gives `INVALID_OUTPUT` and no sigmoid; values outside 0.0 to 1.0 get an elementwise sigmoid over the whole map; in-range arrays are returned unchanged)
    - Only this module imports an ONNX Runtime session; output is deterministic for the same file, runtime version and memory configuration
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.7, 3.8, 10.1, 10.4_

  - [ ]* 4.2 Write property test for output post-processing
    - **Property 7: Model output post-processing never fabricates a score**
    - Dedicated NaN/Inf-injecting strategy plus arrays in and out of range
    - **Validates: Requirements 3.1, 3.2, 3.3, 20.1**

  - [ ]* 4.3 Write unit tests for Forensics_Model
    - Session reuse across two calls (loader call count), single-tile failure beside successful tiles fails the whole request, boundary values 0.0 and 1.0 (no sigmoid), load error returns `LOAD_ERROR`, `model_version` read from metadata
    - _Requirements: 3.4, 3.7, 10.1, 10.4_

- [ ] 5. Implement Heatmap_Builder
  - [ ] 5.1 Implement quantization, PNG encoding and storage
    - In `src/soibill/forensics/heatmap.py`: `quantize` (`round(255 * v)`, uint8, same shape as the Prepared_Image), `encode_png` (lossless, single channel, no boxes, text or scores drawn), `generate_key` (`heatmaps/chk_<random>.png`, CSPRNG with at least 128 bits, never derived from `image_key`), `store` (3 s timeout; on failure the caller sets `heatmap_key` = null, adds `HEATMAP_NOT_STORED`, and deletes any partially written object)
    - Log only the object key and the success or failure result
    - _Requirements: 4.1, 4.2, 4.5, 4.6, 5.1, 5.3, 5.5, 5.6_

  - [ ]* 5.2 Write property test for quantization and field ranking
    - **Property 9: Heatmap quantization round-trips within 0.5/255 and preserves field ranking**
    - Round-trip through a real PNG encode and decode
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 20.10**

  - [ ]* 5.3 Write property test for heatmap key format
    - **Property 10: Heatmap key format and uniqueness**
    - At least 200 generated keys over varying `image_key` values
    - **Validates: Requirements 5.1**

- [ ] 6. Implement Field_Scorer and Image_Scorer
  - [ ] 6.1 Implement bbox handling and field scoring
    - In `src/soibill/forensics/scoring.py`: `ClippedBbox`, `clip_bbox` (round outward, then clip to the image, pixel range `[x_min, x_max)` by `[y_min, y_max)`, null when the input is null or the clipped box is empty), `usable_bbox` (requires `status` = READ), `forensic_score` (mean of the top `ceil(0.05 * n)` values, at least 1, rounded to 4 decimals after the mean, using only the Pixel_Score_Map and the bbox), `missing_cause` (`FIELD_BBOX_MISSING` or `FIELD_BBOX_OUT_OF_IMAGE`)
    - Pure functions, no I/O, never raise for coordinates in the range -500 to 3,000
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 7.1, 7.5, 7.7_

  - [ ] 6.2 Implement group, image and threshold scoring
    - In `scoring.py`: `group_score` (`receiver` is the larger of the two available receiver fields), `image_score` (maximum Group_Score rounded to 4 decimals, `image_key_field` tie-break in the order `amount_vnd`, `datetime`, `txn_id`, `receiver`, both null when no group has a score; a missing field is never replaced by 0.0), `above_threshold` (null for a null score, otherwise `score >= threshold`, compared on the rounded value), `forensics_status`, `missing_key_fields` (fixed order)
    - Thresholds come only from `DomainThresholds`; no verdict word in any generated value
    - _Requirements: 6.3, 7.2, 7.3, 7.4, 7.6, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 9.5, 9.6, 9.9_

  - [ ]* 6.3 Write property test for Forensic_Score
    - **Property 12: Forensic_Score is the top-5% mean, always in range, and the single source of ranking**
    - **Validates: Requirements 6.1, 6.2, 6.3, 6.5, 20.1, 20.11**

  - [ ]* 6.4 Write property test for monotonicity
    - **Property 13: Field scoring is monotonic (metamorphic)**
    - **Validates: Requirements 6.4, 20.3**

  - [ ]* 6.5 Write property test for field independence
    - **Property 14: Field scoring is independent per field and ignores non-geometric attributes**
    - **Validates: Requirements 6.6, 6.7**

  - [ ]* 6.6 Write property test for missing-field causes
    - **Property 15: Missing-field causes are classified and echoed correctly**
    - **Validates: Requirements 7.1, 7.5, 7.7**

  - [ ]* 6.7 Write property test for status and missing key fields
    - **Property 16: forensics_status and missing_key_fields follow exactly from the count of present key groups**
    - **Validates: Requirements 7.3, 7.4, 7.6**

  - [ ]* 6.8 Write property test for Image_Score
    - **Property 17: Image_Score is the max of available Group_Scores, never a substituted zero**
    - **Validates: Requirements 7.2, 8.1, 8.3, 8.4, 20.2, 20.8**

  - [ ]* 6.9 Write property test for receiver group and tie-break
    - **Property 18: receiver Group_Score and image_key_field tie-break are deterministic**
    - **Validates: Requirements 8.2, 8.5, 8.6**

  - [ ]* 6.10 Write property test for above_threshold
    - **Property 19: above_threshold is a pure boolean comparison, never false for a null score**
    - **Validates: Requirements 9.5, 9.6, 20.1**

  - [ ]* 6.11 Write property test for out-of-range bboxes
    - **Property 26: Field_Scorer never raises on an out-of-range bbox**
    - Coordinates from -500 to 3,000, including inverted and fully outside boxes
    - **Validates: Requirements 20.9**

- [ ] 7. Implement Meta_Extractor
  - [ ] 7.1 Implement ImageMeta extraction
    - In `src/soibill/forensics/image_meta.py`: `ImageMeta` with exactly seven keys, `extract` (never raises, never calls Forensics_Model), `_detect_format` (from content, not the file name), `_matches_phone_screen` (either orientation), `_estimate_jpeg_recompression` (0 to 5 from quantization tables and double-quantization traces; null for PNG or when it cannot be estimated), `_extract_exif` (Software tag only, at most 64 characters; corrupted EXIF gives `exif_present` = false and `exif_software` = null)
    - Never copy GPS, serial number, owner or any other EXIF tag into ImageMeta or a log line
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 11.10_

  - [ ]* 7.2 Write property test for ImageMeta
    - **Property 27: ImageMeta fields are derived from content, not the file name, and degrade gracefully**
    - JPEG re-save counts 0 to 8 by real re-encoding; EXIF Software values absent, up to and beyond 64 characters; injected GPS and serial tags; corrupted-byte injection
    - **Validates: Requirements 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9**

  - [ ]* 7.3 Write unit tests for Meta_Extractor
    - One phone-screen match and one swapped-orientation match, Software tag at exactly 64 and 65 characters, GPS tag present and absent from output and logs, PNG with null recompression count
    - _Requirements: 11.3, 11.6, 11.8_

- [ ] 8. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 9. Implement Forensics_Handler
  - [ ] 9.1 Implement the handler
    - In `aws/lambda/handler_forensics.py`: `_check_required_env` (log missing names only, return the `CONFIG_ERROR` shape), `_validate_request` (all rules of Requirement 1.2), S3 fetch and decode (`INVALID_INPUT` within 5 s), declared-size check against the Prepared_Image, Meta_Extractor, Threshold_Store load (cause `THRESHOLDS_UNAVAILABLE`), model run, heatmap store, scoring, `timings_ms` assembly
    - Load the ONNX session and Threshold_Store at global scope and run one blank-image warm-up inference at cold start; log `cold_start` = true with the start-up time; log `timings_ms`, tile count and `forensics_status` for every request; log the cause category on `MODEL_UNAVAILABLE`
    - Catch-all guard so no exception escapes; route any logged name or account value through Log_Masker; never log image content, the Pixel_Score_Map, the Heatmap or a bbox together with a field value
    - _Requirements: 1.1, 1.2, 1.3, 1.5, 1.6, 1.7, 3.6, 5.4, 5.5, 7.4, 10.1, 10.2, 10.5, 10.6, 13.2, 14.1, 14.2, 14.3, 14.6, 14.7, 14.8, 15.2, 15.3, 15.6_

  - [ ]* 9.2 Write unit tests for Forensics_Handler
    - One example per terminal shape (OK, PARTIAL, NO_KEY_FIELDS, INVALID_INPUT, MODEL_UNAVAILABLE for each cause, `CONFIG_ERROR` for each of the four variables missing) with a mocked S3 client and a mocked ONNX session; `NO_KEY_FIELDS` still stores the heatmap; heatmap write timeout at 3 s
    - _Requirements: 1.7, 5.3, 7.4, 10.5, 14.6_

  - [ ]* 9.3 Write property test for malformed requests
    - **Property 1: Malformed requests never reach the model**
    - **Validates: Requirements 1.2, 20.9**

  - [ ]* 9.4 Write property test for undecodable images
    - **Property 2: Undecodable images never reach the model**
    - **Validates: Requirements 1.3**

  - [ ]* 9.5 Write property test for declared size mismatch
    - **Property 4: Declared size mismatch is always rejected**
    - **Validates: Requirements 1.5**

  - [ ]* 9.6 Write property test for determinism
    - **Property 8: Repeated runs are bit-identical (determinism)**
    - **Validates: Requirements 3.8, 20.7**

  - [ ]* 9.7 Write property test for storage failure
    - **Property 11: Storage failure never changes scores or status**
    - Inject S3 error and timeout on the heatmap upload; assert no object remains at the attempted key
    - **Validates: Requirements 5.3**

  - [ ]* 9.8 Write property test for model and tile failures
    - **Property 21: Model/tile failures always yield a total, never a partial, MODEL_UNAVAILABLE**
    - **Validates: Requirements 10.1, 10.2, 10.3, 10.4, 20.1**

  - [ ]* 9.9 Write property test for result shape
    - **Property 22: ForensicsResult always has the fixed shape, and CONFIG_ERROR always has the single-key shape**
    - **Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 14.6**

  - [ ]* 9.10 Write property test for environment variables
    - **Property 28: Missing/empty environment variable combinations are reported by name**
    - **Validates: Requirements 14.6**

  - [ ]* 9.11 Write property test for forbidden words and leaked data
    - **Property 25: No forbidden substrings or leaked personal data anywhere in the output**
    - Applied to every result variant and every captured log line, using fixtures with names and account numbers
    - **Validates: Requirements 9.9, 12.9, 13.1, 13.3, 20.12**

- [ ] 10. Declare infrastructure
  - [ ] 10.1 Write the container image and extend the SAM template
    - In `aws/lambda/Dockerfile`: Python 3.12 Lambda base, ONNX Runtime (CPU) and the exported model file, referenced by `FORENSICS_MODEL_PATH`; no TruFor weights or code, no credentials
    - In `aws/template.yaml`: Forensics function from the container image with memory 4,096 to 6,144 MB and timeout at most 15 s; environment variables from parameters; IAM role limited to `s3:GetObject` and `s3:PutObject` on Upload_Bucket objects plus CloudWatch Logs for its own log group; lifecycle rule deleting objects under `heatmaps/` after 7 days; no Bedrock or other paid-service permission; one SAM deploy command rebuilds the stack
    - _Requirements: 3.5, 3.6, 5.2, 14.4, 14.5, 14.7, 14.8, 15.2, 15.5_

  - [ ]* 10.2 Write smoke tests for infrastructure and security
    - Parse `aws/template.yaml` and assert memory, timeout, IAM actions and the `heatmaps/` lifecycle rule; scan `src/soibill/forensics/`, the handler, the Dockerfile and `thresholds.json` for `(AKIA|ASIA)[A-Z0-9]{16}`, secret-like assignments, hard-coded bucket names, TruFor files, and Bedrock or other model-client imports (expect 0 matches); assert all result keys are lowercase snake_case
    - _Requirements: 1.6, 3.6, 9.4, 12.7, 13.2, 14.4, 14.5, 14.8_

- [ ] 11. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 12. Implement evaluation harness
  - [ ] 12.1 Implement protocol and metrics readers
    - In `src/soibill/forensics/evaluation/protocol.py`: read-only loaders for `data/metrics/evaluation-results.json` and `data/metrics/trufor-baseline.json` that never write to them or to any notebook; a report line whose file is empty, invalid JSON or lacks a needed key becomes `NOT_AVAILABLE` naming the key or cause, with no default or estimated value, and the remaining lines are still produced; dataset README check for `GLOBAL_SEED` and a YYYY-MM-DD download date (error naming each dataset that lacks one); test-split run-once guard (non-zero exit with a clear message, existing results and the first-run record unchanged); split guard that refuses a result for a split not named by its criterion; same seeded Random_Postprocess for every genuine and edited image
    - Helpers: AUC formatted to 3 decimals with genuine and edited counts, comparison against Reference_Points (TruFor 0.751, DocTamper 0.563, GPT-4o 0.509) stating higher, equal or lower, negative-result recorder; use only the simulated brands
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.11, 19.10_

  - [ ] 12.2 Implement the H1 report
    - In `src/soibill/forensics/evaluation/h1.py`: read the field-level, whole-image mean and whole-image max AUC computed on the same model, images and Random_Postprocess; one table for validation and test with Reference_Points; report the difference between the field-level AUC and the best whole-image AUC with image counts; state H1 not supported as a negative result when field-level is not higher than both
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5_

  - [ ] 12.3 Implement the H2 and milestone report
    - In `src/soibill/forensics/evaluation/h2.py`: AIForge_Doc test AUC of the fine-tuned model next to 0.751, 0.563 and 0.509; TruFor_Baseline AUC from `trufor-baseline.json` next to 0.751; H2 not supported when the AUC is at most 0.751; validation-split comparison against TruFor_Baseline for the 27 November milestone (strictly higher, 3 decimals), reported as a negative result when not beaten; pixel F1 at the calibrated `pixel_threshold` and at 0.5 with the higher one stated; Find_It_Again AUC (35 forged, 218 genuine) for both models, stating that its forgeries are made by humans
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7_

  - [ ] 12.4 Implement the H3, K1, K2 and per-forgery-type report
    - In `src/soibill/forensics/evaluation/h3_k.py`: held-out (Ngân hàng Lúa and Nova Canvas F2) versus seen AUC with the drop and group sizes, recorded as K1 when held-out is lower; catch rate and false alarm rate at the Locked_Threshold and at the test-optimal Youden's J threshold (percentages to 1 decimal with counts), K2 recorded when the false alarm rate at the Locked_Threshold exceeds 1%; the test-optimal threshold is shown for comparison only and never written to the Threshold_Store; per-Forgery_Type table (F1 to F4: AUC, catch rate, pixel F1 where a mask exists, count) with `LOW_SAMPLE` under 30 edited images; F4 section with the share where `amount_vnd` has the highest Forensic_Score; share of validation images where the heatmap inside the `amount_vnd` bbox exceeds the mean outside all Scored_Field boxes; statement that AIForge_Doc, DocTamper and Find_It_Again are non-commercial
    - _Requirements: 16.10, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8, 19.9_

  - [ ] 12.5 Implement threshold locking script
    - In `scripts/lock-forensics-thresholds.py` (not a notebook): read validation-split scores from the notebook outputs (read-only), choose `image_threshold` so at most 1% of genuine bills after Random_Postprocess reach it, choose `pixel_threshold` to maximize pixel F1, choose `field_threshold` on the validation split, and write `src/soibill/forensics/thresholds.json` with `locked_on`, `global_seed` and `validation_split_file`; refuse to run on the test split; when the 1% target cannot be reached, keep the best value and record the negative result
    - _Requirements: 9.1, 9.2, 9.3, 9.8, 16.1_

  - [ ] 12.6 Implement latency and cost report
    - In `src/soibill/forensics/evaluation/performance.py`: p95 of `timings_ms.total` by nearest rank over exactly 20 measured warm invocations (one per validation bill) after at least 1 excluded warm-up, against 2,000 ms; cold-start invocations reported as a separate group against the declared timeout; average Lambda cost per bill from billed duration and memory against 0.0030 USD; misses reported as negative results without changing targets
    - _Requirements: 15.1, 15.2, 15.3, 15.7_

  - [ ]* 12.7 Write property test for single test run and stale lock
    - **Property 29: Evaluation harness never permits a second test-split run or a stale threshold lock**
    - **Validates: Requirements 16.2, 9.8**

  - [ ]* 12.8 Write property test for NOT_AVAILABLE reporting
    - **Property 30: Evaluation harness reports NOT_AVAILABLE instead of guessing**
    - Empty, invalid and key-missing fixtures for both metrics files
    - **Validates: Requirements 16.8**

  - [ ]* 12.9 Write unit tests for the evaluation harness
    - AUC formatting and higher/equal/lower statements, H1 not-supported branch, H2 at exactly 0.751, `LOW_SAMPLE` at 29 and 30 images, K2 at a 1.0% and 1.1% false alarm rate, README check naming each failing dataset, post-processing determinism for a fixed seed, metrics files left byte-identical after a run
    - _Requirements: 16.3, 16.5, 16.8, 17.3, 18.3, 19.4, 19.7_

  - [ ]* 12.10 Write integration examples and document the API
    - 1 to 3 examples running the real exported ONNX file through the full pipeline on fixed bills; skipped when the model file or AWS credentials are absent; stay within the AWS budget
    - Add the ForensicsResult and ImageMeta schema, the `CONFIG_ERROR` shape and the status values to `docs/API.md`, and a test that checks the documented keys match the result builders
    - _Requirements: 12.10, 20.14_

- [ ] 13. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Property tests validate the 30 correctness properties in design.md; unit tests cover examples and edge cases
- Notebooks under `notebooks/` and the files `data/metrics/evaluation-results.json` and `data/metrics/trufor-baseline.json` are never edited by these tasks; the harness only reads them
- The test split runs once only; every threshold is locked on the validation split

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.1", "5.1", "6.1", "7.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "3.2", "5.2", "5.3", "6.2", "6.3", "6.4", "6.5", "6.6", "6.11", "7.2", "7.3"] },
    { "id": 3, "tasks": ["3.3", "3.4", "3.5", "4.1", "6.7", "6.8", "6.9", "6.10"] },
    { "id": 4, "tasks": ["4.2", "4.3"] },
    { "id": 5, "tasks": ["8"] },
    { "id": 6, "tasks": ["9.1"] },
    { "id": 7, "tasks": ["9.2", "9.3", "9.4", "9.5", "9.6", "9.7", "9.8", "9.9", "9.10", "9.11"] },
    { "id": 8, "tasks": ["10.1"] },
    { "id": 9, "tasks": ["10.2"] },
    { "id": 10, "tasks": ["11"] },
    { "id": 11, "tasks": ["12.1"] },
    { "id": 12, "tasks": ["12.2", "12.3", "12.4", "12.5", "12.6"] },
    { "id": 13, "tasks": ["12.7", "12.8", "12.9", "12.10"] },
    { "id": 14, "tasks": ["13"] }
  ]
}
```
