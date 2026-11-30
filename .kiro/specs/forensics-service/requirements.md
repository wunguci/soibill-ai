# Requirements Document

> **Status (29/11):** research only, not deployed. Only the result interface (tasks 1.1, 1.2) is implemented; every check returns `forensics_status` = `SKIPPED_NOT_DEPLOYED`. Scope and results: `docs/SCOPE.md`. Decisions: `docs/DECISIONS.md`.

## Introduction

This spec covers layer 4 of SoiBill: per-field image forensics (Contribution 2). A seller pastes an image of a bank transfer bill. This layer takes the prepared image and the field bounding boxes read by layer 1 (bill-reader), runs a segmentation model exported to ONNX on CPU, and returns a pixel heatmap, a forensic score for each field, an image score, and a set of image metadata features for fusion.

Flow: prepared image + field bboxes from `BillReading` → Input_Preparer → Forensics_Model (ONNX Runtime, CPU, Lambda container image) → Pixel_Score_Map → Heatmap_Builder (heatmap PNG in S3) → Field_Scorer (mean of the top 5% pixel scores inside each field bbox) → Image_Scorer (mean of the top 0.5% pixel scores of the whole Pixel_Score_Map, `agg_top0_5`) → `ForensicsResult`. In parallel, Meta_Extractor produces `ImageMeta`.

Boundaries:
- This layer does not conclude RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED. Every decision belongs to layer 5 (fusion-and-ui). This layer reports scores, thresholds and flags as evidence only.
- Layer 5 receives only `ForensicsResult`, through the data interface in Requirement 12. This layer reads `BillReading` as defined in the bill-reader spec (field bboxes in pixels of the prepared image, `image_size`) and does not change that interface.
- This layer is called by Forensics_Followup of the fusion-and-ui spec after the first verdict has been returned to the seller. Its run time therefore does not count toward the 5-second p95 of the first verdict. Its own time target is in Requirement 15. Measurements on Kaggle CPUs (notebooks 06b to 06d) gave 5.5 to 13.6 seconds for a 10-tile bill, which is why the layer does not run inside the 5-second path.
- The model is SegFormer-B2 with three SRM noise channels (6 input channels), model `soibill-forensics-v2`, fine-tuned on Kaggle in notebook 04b and exported to the fp32 ONNX file `model.onnx`. Notebooks 05b to 06d fixed the following on the validation split: the image score `agg_top0_5` (field-level aggregation H1 was not supported); the fp32 runtime (INT8 rejected, max score drift 0.097); full tiles (field-only tiles rejected in 06c, catch rate fell from 54% to 38%); one ONNX session using all vCPUs (parallel sessions were slower in 06d). This spec does not change notebooks. This spec covers the inference service that consumes the exported model, and the evaluation requirements that read the notebook outputs in `data/metrics/*.json`.
- The original TruFor model is a baseline on Kaggle only, because of its non-commercial license. It never ships in the product.
- Code locations: `src/soibill/forensics/` (`model.py`, `inference.py`, `heatmap.py`, `threshold.py`, plus `scoring.py` and `image_meta.py` added by this spec), handler `aws/lambda/handler_forensics.py`, container image `aws/lambda/Dockerfile`, resources in `aws/template.yaml`. The existing files are empty skeletons, and `data/metrics/evaluation-results.json` and `data/metrics/trufor-baseline.json` currently hold empty objects.
- Data uses only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa. The datasets used are non-commercial, and the slides state this. Wording is non-accusatory: user-facing and log text uses phrases such as "suspected edit", and never "fake bill", "scam" or "fraud".

## Glossary

- **Forensics_Service**: Layer 4 of SoiBill, consisting of Forensics_Handler, Input_Preparer, Forensics_Model, Heatmap_Builder, Field_Scorer, Image_Scorer, Threshold_Store and Meta_Extractor.
- **Forensics_Handler**: The Lambda `aws/lambda/handler_forensics.py`, the entry point of Forensics_Service.
- **Input_Preparer**: The component that loads the image from Upload_Bucket, applies the size limit and builds the model input.
- **Forensics_Model**: The segmentation model exported to ONNX and run by ONNX Runtime on CPU. It maps an image to one tampering probability per pixel.
- **Model_Path**: The location of the ONNX file, read from the `FORENSICS_MODEL_PATH` environment variable.
- **Model_Version**: A string identifying the exported model, read from the `model` key of Runtime_Plan (`soibill-forensics-v2`), recorded in `ForensicsResult`.
- **Inference_Contract**: The file `src/soibill/forensics/inference_contract.json`, a copy of `data/metrics/inference_contract.json` written by notebook 04b. It states the ONNX input (`image`, float32, shape n×3×512×512, RGB in 0..1 without normalization), the output (`logits`, n×1×512×512, sigmoid to be applied), the tiling and the image score.
- **Prepared_Image**: The image after the bill-reader rule that limits the long side to 2,000 pixels, with width and height equal to `image_size` of the `BillReading`.
- **Pixel_Score_Map**: A two-dimensional array of real numbers in the range 0.0 to 1.0 with one value per pixel of the Prepared_Image (same height and width).
- **Heatmap**: The 8-bit single-channel PNG rendering of the Pixel_Score_Map, with the same height and width as the Prepared_Image.
- **Heatmap_Key**: The S3 object key of the Heatmap, in the form `heatmaps/chk_<random>.png`.
- **Upload_Bucket**: The S3 bucket named in the `UPLOAD_BUCKET` environment variable.
- **Field_Key**: One of the nine Field_Key entries defined in the bill-reader spec.
- **Scored_Field**: One of the five Field_Key entries `amount_vnd`, `datetime`, `txn_id`, `receiver_name`, `receiver_account_last4`.
- **Field_Bbox**: The Bbox of a Scored_Field in the `BillReading`, in the form `[x_min, y_min, x_max, y_max]` in pixels of the Prepared_Image.
- **Usable_Bbox**: A Field_Bbox that is present, belongs to a Verified_Field with `status` = READ, and, after clipping to the image boundary, has `x_min` < `x_max` and `y_min` < `y_max`.
- **Top_Fraction**: The fraction 0.05 (5%) of the pixels inside a Usable_Bbox that have the highest values in the Pixel_Score_Map.
- **Forensic_Score**: The mean of the Pixel_Score_Map values over the Top_Fraction pixels inside the Usable_Bbox of a Scored_Field. When the bbox has n pixels, the number of pixels used is `ceil(0.05 * n)`, and at least 1.
- **Key_Field_Group**: One of four groups used for the image score: `amount_vnd`, `datetime`, `txn_id` and `receiver`. The `receiver` group consists of `receiver_name` and `receiver_account_last4`.
- **Group_Score**: The score of a Key_Field_Group. For `amount_vnd`, `datetime` and `txn_id`, it is the Forensic_Score of that field. For `receiver`, it is the largest Forensic_Score among the available fields `receiver_name` and `receiver_account_last4`.
- **Image_Score**: The mean of the highest `max(1, floor(0.005 * N))` values of the whole Pixel_Score_Map, where N is the number of pixels of the Prepared_Image, rounded to 4 decimal places. This is `agg_top0_5` of notebooks 05b to 06d.
- **Image_Key_Field**: The Key_Field_Group with the largest Group_Score, used to point the seller and fusion at the most suspicious key field. It does not take part in the Image_Score.
- **Runtime_Plan**: The file `src/soibill/forensics/runtime_plan.json` that records the ONNX file, precision, tile size, overlap and session settings chosen in notebooks 06b to 06d.
- **Domain**: A named image source type for which a threshold is calibrated, one of `soibill_vn_synthetic`, `real_phone_screenshot` and `document_scan`.
- **Threshold_Set**: The per-Domain thresholds `field_threshold`, `image_threshold` and `pixel_threshold` and the per-Domain `tile_policy`, locked on the validation split and stored in `src/soibill/forensics/thresholds.json` (Threshold_Store).
- **Above_Threshold**: The boolean that is true when a score is greater than or equal to the matching threshold of the Domain. It is evidence for layer 5 and is not a conclusion.
- **Forensics_Status**: One value of {`OK`, `PARTIAL`, `NO_KEY_FIELDS`, `MODEL_UNAVAILABLE`, `INVALID_INPUT`}.
- **Missing_Key_Fields**: The list of Key_Field_Group names that have no Group_Score, in the fixed order `amount_vnd`, `datetime`, `txn_id`, `receiver`.
- **Meta_Extractor**: The component in `src/soibill/forensics/image_meta.py` that computes ImageMeta from the image file.
- **ImageMeta**: The metadata features of one image (Requirement 11).
- **Phone_Screen_Resolutions**: The list of common phone screen widths and heights in pixels, stored in `src/soibill/config.py`.
- **ForensicsResult**: The output of Forensics_Service (Requirement 12).
- **Log_Masker**: The function in `src/soibill/utils/` that masks account numbers and names before writing logs.
- **GLOBAL_SEED**: The fixed random seed of the project, read from the environment.
- **Random_Postprocess**: The random post-processing step applied to every evaluation image: JPEG recompression like chat apps, resize, border crop and partial screen recapture.
- **Forgery_Type**: One of F1 (classic edit), F2 (AI inpainting, generated with Amazon Nova Canvas), F3 (template-built bill) and F4 (real transaction with a raised amount).
- **AIForge_Doc**: The AIForge-Doc dataset in `data/raw/aiforge-doc/`.
- **DocTamper**: The DocTamper dataset in `data/raw/doctamper/` and `data/doctamper-extracted/`.
- **Find_It_Again**: The Find it again! dataset in `data/raw/find-it-again/`, with 35 forged and 218 genuine documents (253 total).
- **SoiBill_VN**: The generated dataset in `data/soibill-vn/generated/`.
- **TruFor_Baseline**: The TruFor model run on Kaggle only, whose results are in `data/metrics/trufor-baseline.json`.
- **Reference_Points**: The published baselines for image-level AUC: TruFor 0.751, DocTamper 0.563, GPT-4o 0.509.
- **AUC**: The area under the ROC curve at image level, with genuine bills as negatives and edited bills as positives.
- **Locked_Threshold**: A threshold chosen on the validation split and not changed afterwards.
- **Evaluation_Harness**: The measurement and test code of forensics-service. It reads `data/metrics/*.json` written by the notebooks and runs the Hypothesis properties.
- **SoiBill**: The whole five-layer system; layer 4 is Forensics_Service.

## Requirements

### Requirement 1: Receive and validate the forensics request

**User Story:** As the SoiBill orchestrator, I want Forensics_Service to accept the bill image and the field boxes in one request and reject malformed requests clearly, so that a bad request never produces a misleading score.

#### Acceptance Criteria

1. WHEN Forensics_Handler receives a request with `image_key` (an object key in Upload_Bucket), `image_size` (positive integer `width` and `height`), `domain` (a Domain value) and `fields` (an object with the five Scored_Field keys, each holding `bbox` and `status`), THE Forensics_Handler SHALL accept the request and pass it to Input_Preparer.
2. IF a required request key is missing, `image_size` contains a non-positive or non-integer value, `domain` is not one of the three Domain values, `fields` lacks any of the five Scored_Field keys, a Scored_Field entry lacks `bbox` or `status`, `status` is not READ or UNREADABLE, or `bbox` is neither null nor a list of exactly four finite numbers, THEN THE Forensics_Handler SHALL return a ForensicsResult with `forensics_status` = `INVALID_INPUT`, `image_score` = null, `heatmap_key` = null, and not call Forensics_Model.
3. IF the object `image_key` does not exist in Upload_Bucket or cannot be decoded as a PNG or JPG image, THEN THE Forensics_Handler SHALL return a ForensicsResult with `forensics_status` = `INVALID_INPUT` within 5 seconds and not call Forensics_Model.
4. WHEN the decoded image has a long side greater than 2,000 pixels, THE Input_Preparer SHALL downscale it while preserving the width/height ratio (a maximum deviation of 1 pixel due to rounding) so that the long side equals exactly 2,000 pixels, using the same rule as the bill-reader spec.
5. IF the width and height of the Prepared_Image differ from `image_size`, THEN THE Forensics_Handler SHALL return a ForensicsResult with `forensics_status` = `INVALID_INPUT` and not call Forensics_Model.
6. THE Forensics_Handler SHALL read the Upload_Bucket name from the `UPLOAD_BUCKET` environment variable and contain no hard-coded bucket name in the code.
7. WHEN Forensics_Handler receives a request, THE Forensics_Handler SHALL return a valid ForensicsResult according to Requirement 12 and not throw an exception out of Forensics_Handler, for every outcome described in this requirement, except that IF a required environment variable is missing or empty, THEN THE Forensics_Handler SHALL return `CONFIG_ERROR` according to Requirement 14, criterion 6.

### Requirement 2: Prepare the model input

**User Story:** As the research team, I want the model input prepared in the same way as during training, so that the exported model scores real bills as it did on the validation split.

#### Acceptance Criteria

1. WHEN Input_Preparer receives a decoded image, THE Input_Preparer SHALL convert the image to 3-channel RGB, with the alpha channel of a PNG image composited on a white background.
2. THE Input_Preparer SHALL build the model input as float32 RGB values in the range 0.0 to 1.0 (8-bit value divided by 255), in channel order RGB and layout n×3×512×512, as stated in Inference_Contract, and SHALL apply no mean or standard-deviation normalization, because the exported graph normalizes internally.
3. THE Input_Preparer SHALL NOT compute the SRM noise channels, because the exported graph computes them from the RGB input. IF the input name, shape or data type of the loaded ONNX session differs from Inference_Contract, THEN THE Forensics_Service SHALL treat the model as not loadable (`MODEL_UNAVAILABLE`, cause `LOAD_ERROR`).
4. WHEN the Prepared_Image has a width or height greater than the model input size, THE Input_Preparer SHALL cover the whole image with tiles of the model input size, with tiles of 512 by 512 pixels and an overlap of 64 pixels, as recorded in Runtime_Plan and required by the `tile_policy` value `full` of Threshold_Store. Along each axis the tile origins SHALL be the multiples of 448 that keep the tile inside the padded image, plus one tile aligned with the far edge, as in the notebooks. Any tile that extends past the right or bottom edge SHALL be zero-padded as in criterion 6. Forensics_Model SHALL be run on every tile, so that every pixel of the Prepared_Image is covered by at least one tile.
5. WHEN tile outputs overlap, THE Forensics_Service SHALL combine the overlapping pixel scores by taking their mean.
6. WHEN the Prepared_Image has a width or height smaller than the model input size, THE Input_Preparer SHALL pad the image with zero values on the right and bottom, along each dimension that is smaller, up to the model input size. THE Forensics_Service SHALL then crop the output back to the Prepared_Image height and width before the Pixel_Score_Map is returned.
7. THE Input_Preparer SHALL not save the Prepared_Image or any tile to storage.

### Requirement 3: Run the segmentation model on CPU

**User Story:** As the SoiBill system, I want a pixel-level tampering probability from a model that can ship in the product, so that every score is based on a locally run model with an allowed license.

#### Acceptance Criteria

1. WHEN Input_Preparer returns a model input, THE Forensics_Model SHALL run the ONNX model with ONNX Runtime on CPU and return a Pixel_Score_Map with the same height and width as the Prepared_Image, with every value a real number in the range 0.0 to 1.0.
2. THE Forensics_Model SHALL apply the sigmoid function to every tile output (`logits`) before tiles are merged, as stated in Inference_Contract, and the final Pixel_Score_Map SHALL contain only values in the range 0.0 to 1.0.
3. IF the model output contains NaN or infinite values, THEN THE Forensics_Service SHALL return a ForensicsResult with `forensics_status` = `MODEL_UNAVAILABLE` and cause category `INVALID_OUTPUT` according to Requirement 10, and SHALL NOT apply the sigmoid of criterion 2 to those values.
4. THE Forensics_Model SHALL load the ONNX file from Model_Path once at global process scope, and later invocations in the same execution environment SHALL reuse the loaded session without reloading it.
5. THE Forensics_Model SHALL run in the Lambda container image declared in `aws/lambda/Dockerfile`, which includes ONNX Runtime and the exported model file.
6. THE Forensics_Service SHALL ship in the product only a model that was fine-tuned by the project on the allowed datasets, and SHALL not include the original TruFor weights or code in the container image or in `src/soibill/`.
7. THE Forensics_Model SHALL record the Model_Version in every ForensicsResult that was computed by the model.
8. THE Forensics_Model SHALL produce a bit-identical Pixel_Score_Map (zero difference in every pixel) for two runs on the same image with the same ONNX file, the same ONNX Runtime version and the same Lambda memory configuration.
9. THE Forensics_Model SHALL run the fp32 file `model.onnx` in one ONNX Runtime session with `intra_op_num_threads` equal to the number of vCPUs available to the function, `inter_op_num_threads` = 1 and one tile per run, as recorded in Runtime_Plan, and SHALL NOT use a quantized model or several concurrent sessions.

### Requirement 4: Build the heatmap

**User Story:** As a seller, I want to see which region of the bill image looks edited, so that I can understand the score of the field that is highlighted.

#### Acceptance Criteria

1. WHEN Forensics_Model returns a Pixel_Score_Map, THE Heatmap_Builder SHALL build a Heatmap whose height and width equal the height and width of the Prepared_Image.
2. THE Heatmap_Builder SHALL map each Pixel_Score_Map value `v` to the 8-bit value `round(255 * v)`, so that a higher tampering probability gives a higher heatmap value.
3. WHEN a Scored_Field has the highest Forensic_Score among the Scored_Fields of the image, THE Heatmap SHALL have a maximum pixel value inside the Usable_Bbox of that field that is greater than or equal to the maximum pixel value inside the Usable_Bbox of every other Scored_Field.
4. FOR ALL Pixel_Score_Map arrays with values in the range 0.0 to 1.0, THE Heatmap_Builder SHALL produce a Heatmap in which, for each pixel, the absolute difference between the Pixel_Score_Map value and the decoded Heatmap value divided by 255 is at most 0.5/255 (quantization round-trip).
5. THE Heatmap_Builder SHALL encode the Heatmap as a lossless PNG file.
6. THE Heatmap_Builder SHALL not draw field boxes, text or scores into the Heatmap, so that the front end can overlay them from `ForensicsResult`.

### Requirement 5: Store the heatmap temporarily on S3

**User Story:** As a seller, I want the heatmap kept only for a short time, so that data derived from my bill does not persist longer than necessary.

#### Acceptance Criteria

1. WHEN the Heatmap is built, THE Forensics_Handler SHALL save the Heatmap to Upload_Bucket under the key `heatmaps/chk_<random>.png`, where `<random>` is generated randomly with at least 128 bits of entropy and contains neither the original file name nor any name or account number.
2. THE Upload_Bucket SHALL delete every object under the prefix `heatmaps/` 7 days after the object creation date, by the lifecycle rule declared in `aws/template.yaml`, so that the AWS SAM infrastructure command recreates exactly this rule without manual configuration.
3. IF writing the Heatmap to Upload_Bucket fails or does not complete within 3 seconds, THEN THE Forensics_Handler SHALL set `heatmap_key` = null, keep the computed scores in the ForensicsResult, add the flag `HEATMAP_NOT_STORED` to `flags`, and delete any object it may have partially written under the attempted key, and SHALL NOT change `forensics_status`.
4. IF the `UPLOAD_BUCKET` environment variable is not set or is empty, THEN THE Forensics_Handler SHALL refuse to process the request and return the error code `CONFIG_ERROR` according to Requirement 14, criterion 6.
5. WHEN Forensics_Handler writes a log entry for a heatmap save, THE Forensics_Handler SHALL record only the object key and the success or failure result, not the image content.
6. THE Forensics_Service SHALL not use any user image for training or for any update of the model.

### Requirement 6: Compute the per-field score

**User Story:** As the fusion layer, I want one score per key field of the bill, so that a small edit inside one field is not diluted by the large unchanged background.

#### Acceptance Criteria

1. WHEN a Scored_Field has a Usable_Bbox, THE Field_Scorer SHALL compute the Forensic_Score as the mean of the highest `ceil(0.05 * n)` values of the Pixel_Score_Map inside the Usable_Bbox, where n is the number of pixels of the Usable_Bbox after clipping, and the number of values used is at least 1.
2. THE Field_Scorer SHALL clip each Field_Bbox to the image boundary (`0 <= x_min`, `x_max <= width`, `0 <= y_min`, `y_max <= height`) before computing the Forensic_Score, SHALL round coordinates outward to integers (floor for `x_min` and `y_min`, ceiling for `x_max` and `y_max`) before clipping, and SHALL use the pixel range `[x_min, x_max)` by `[y_min, y_max)`.
3. THE Field_Scorer SHALL return a Forensic_Score that is a real number in the range 0.0 to 1.0, rounded to 4 decimal places, and SHALL apply the rounding after the mean is computed. WHEN a rounded Forensic_Score is compared with a threshold, THE Forensics_Service SHALL use the rounded value.
4. FOR ALL pairs of Pixel_Score_Map arrays `A` and `B` of the same shape in which every value of `B` is greater than or equal to the matching value of `A`, THE Field_Scorer SHALL return a Forensic_Score for `B` that is greater than or equal to the Forensic_Score for `A` (monotonicity of the top-5% mean).
5. WHEN every pixel inside a Usable_Bbox has the same value `v`, THE Field_Scorer SHALL return a Forensic_Score equal to `v`.
6. THE Field_Scorer SHALL compute the Forensic_Score of each Scored_Field independently, so that the score of one field does not change when another field is missing.
7. THE Field_Scorer SHALL compute the Forensic_Score using only the Pixel_Score_Map and the Usable_Bbox, and SHALL not use the text, the value or the `line_id` of the field.

### Requirement 7: Handle missing or unreadable field boxes

**User Story:** As an operator, I want a bill with an unreadable field to still receive a result for the remaining fields, so that one OCR failure does not block the whole forensics check.

#### Acceptance Criteria

1. IF the `bbox` of a Scored_Field is null, the `status` of that field is not READ, or the bbox is empty after clipping, THEN THE Field_Scorer SHALL set `forensic_score` = null and `above_threshold` = null for that field, and THE Forensics_Service SHALL return that field in `fields` with `bbox` equal to the unclipped value received in the request (null when the request value is null).
2. IF a Scored_Field has `forensic_score` = null, THEN THE Forensics_Service SHALL choose `image_key_field` from the Key_Field_Group entries that still have a Group_Score, SHALL not replace the missing score with 0.0 or with any other value, and SHALL compute the Image_Score unchanged, because the Image_Score does not depend on field boxes.
3. IF at least one and at most three of the four Key_Field_Group entries have no Group_Score, THEN THE Forensics_Service SHALL set `forensics_status` = `PARTIAL` and list the missing groups in `missing_key_fields`.
4. IF none of the four Key_Field_Group entries has a Group_Score, THEN THE Forensics_Service SHALL set `forensics_status` = `NO_KEY_FIELDS` and `image_key_field` = null, SHALL still compute `image_score` and `image_above_threshold` from the whole Pixel_Score_Map, and SHALL still build and store the Heatmap.
5. IF a Scored_Field has `forensic_score` = null, THEN THE Forensics_Service SHALL add one flag naming that field to `flags`: `FIELD_BBOX_MISSING` when the request `bbox` is null or the field `status` is not READ, or `FIELD_BBOX_OUT_OF_IMAGE` when the request `bbox` is non-null with `status` = READ but empty after clipping. The flag SHALL be added for `receiver_name` and `receiver_account_last4` individually, even when the `receiver` group still has a Group_Score and `forensics_status` = `OK`.
6. WHEN all four Key_Field_Group entries have a Group_Score, THE Forensics_Service SHALL set `forensics_status` = `OK`, `missing_key_fields` = an empty list and not add a `FIELD_BBOX_MISSING` flag for a key group.
7. IF a bbox is outside the image so that the clipped bbox is empty, THEN THE Field_Scorer SHALL treat the field as missing according to criterion 1 and add the flag `FIELD_BBOX_OUT_OF_IMAGE`.

### Requirement 8: Compute the image score

**User Story:** As the fusion layer, I want one image-level score computed exactly as on the validation split, so that the locked thresholds keep their false alarm rate.

#### Acceptance Criteria

1. WHEN Forensics_Model returns a Pixel_Score_Map, THE Image_Scorer SHALL set the Image_Score to the mean of the highest `max(1, floor(0.005 * N))` values of the whole Pixel_Score_Map, where N is its number of pixels (`agg_top0_5`).
2. THE Image_Scorer SHALL round the Image_Score to 4 decimal places after the mean is computed, and WHEN the Image_Score is compared with `image_threshold`, THE Forensics_Service SHALL use the rounded value.
3. THE Image_Scorer SHALL compute the Image_Score from the Pixel_Score_Map only, so that it does not depend on the field boxes, the Group_Scores, the field statuses or the Domain.
4. THE Image_Scorer SHALL use the same formula, tile grid and merge rule as the notebooks that locked the thresholds (05b, 06b), so that for an image of the validation split the Image_Score matches the `new_image` value in `data/metrics/val_scores_fp32.csv` within 0.0001.
5. WHEN at least one Key_Field_Group has a Group_Score, THE Forensics_Service SHALL set `image_key_field` to the Key_Field_Group with the largest Group_Score, and with equal scores SHALL select the first group in the order `amount_vnd`, `datetime`, `txn_id`, `receiver`. WHEN no Key_Field_Group has a Group_Score, `image_key_field` SHALL be null.
6. THE Image_Scorer SHALL compute the Group_Score of `receiver` as the largest Forensic_Score among the available fields `receiver_name` and `receiver_account_last4`.
7. IF `image_score` is null (Requirement 10), THEN THE Forensics_Service SHALL set `image_key_field` to null.

### Requirement 9: Calibrated per-domain thresholds

**User Story:** As the research team, I want thresholds locked on the validation split, so that the alarm rate on genuine bills stays at or below 1% and the numbers are honest.

#### Acceptance Criteria

1. THE Threshold_Store SHALL hold, for each of the three Domain values, one `field_threshold`, one `image_threshold` and one `pixel_threshold`, each a real number in the range 0.0 to 1.0, and one `tile_policy` object, together with the `GLOBAL_SEED`, the validation split file, the model name, the runtime precision and the date (YYYY-MM-DD) on which they were locked.
2. THE Threshold_Store SHALL hold `image_threshold` and `field_threshold` values chosen so that, on the validation split of that Domain after Random_Postprocess, the share of genuine bills with a score greater than or equal to the threshold is at most 1%. The rule SHALL be that of notebook 06: scores rounded to 4 decimal places, threshold = the (k+1)-th highest genuine score plus 0.0001, with k = floor(0.01 × number of genuine bills). For `soibill_vn_synthetic` only bills of kind `genuine` count as genuine (F3 bills are excluded). For `real_phone_screenshot`, which has no validation bills, the values SHALL be a copy of `soibill_vn_synthetic` and SHALL be marked provisional in the file.
3. THE Threshold_Store SHALL hold `pixel_threshold` values chosen on the validation split to maximize pixel-level F1 of the binarized Pixel_Score_Map against the ground-truth mask.
4. THE Forensics_Service SHALL read thresholds only from Threshold_Store and SHALL contain no threshold values written directly into the scoring code.
5. WHEN a ForensicsResult is built for a Domain, THE Forensics_Service SHALL set `above_threshold` for each field to true when `forensic_score` is greater than or equal to `field_threshold`, and `image_above_threshold` to true when `image_score` is greater than or equal to `image_threshold`.
6. IF a score is null, THEN THE Forensics_Service SHALL set the matching `above_threshold` to null and SHALL not set it to false.
7. IF the Threshold_Store file is missing, cannot be parsed, lacks an entry for the request's Domain, holds a threshold that is not a real number in the range 0.0 to 1.0, or holds a `tile_policy` whose `mode` is not `full`, THEN THE Forensics_Service SHALL return `forensics_status` = `MODEL_UNAVAILABLE` with cause category `THRESHOLDS_UNAVAILABLE`, set `image_score`, every `forensic_score`, `heatmap_key` and every `above_threshold` to null, and SHALL NOT use a default threshold.
8. THE Threshold_Store SHALL NOT be modified by any test split run. IF the lock date in the Threshold_Store is later than the date of the test run, THEN THE Evaluation_Harness SHALL refuse the threshold file and report an error naming the file and both dates.
9. THE Forensics_Service SHALL set `above_threshold` for evidence only, and SHALL not use the word RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED in any field it generates.

### Requirement 10: Handle model failure explicitly

**User Story:** As an operator, I want an explicit "unavailable" status when the model cannot run, so that layer 5 never mistakes a failure for a low score.

#### Acceptance Criteria

1. IF the ONNX file cannot be loaded, ONNX Runtime raises an error, the model output contains NaN or infinite values, the model run for one image (all tiles combined) does not finish within the inference limit of 20 seconds, or the Threshold_Store is missing, cannot be parsed, or lacks the request Domain, THEN THE Forensics_Service SHALL stop the run and return a ForensicsResult with `forensics_status` = `MODEL_UNAVAILABLE`, `image_score` = null, every `forensic_score` = null, every `above_threshold` = null, `heatmap_key` = null and `image_above_threshold` = null.
2. IF `forensics_status` = `MODEL_UNAVAILABLE`, THEN THE Forensics_Service SHALL still return `image_meta` and `timings_ms` computed from the image when the image was decoded, and SHALL still contain the nine top-level keys of Requirement 12 with `model_version` = null when no model was loaded.
3. THE Forensics_Service SHALL not return a score of 0.0, a default score or the last cached score as a substitute for a failed model run.
4. IF the model fails because of a memory or timeout condition on one tile, THEN THE Forensics_Service SHALL return `MODEL_UNAVAILABLE` for the whole image and SHALL not return scores based on a partial set of tiles.
5. WHEN `forensics_status` = `MODEL_UNAVAILABLE`, THE Forensics_Handler SHALL write one log line with the cause category (`LOAD_ERROR`, `RUNTIME_ERROR`, `INVALID_OUTPUT`, `TIMEOUT` or `THRESHOLDS_UNAVAILABLE`) and no image content.
6. THE Forensics_Handler SHALL not throw an exception out of the handler for any condition in this requirement.

### Requirement 11: Image metadata features

**User Story:** As the fusion layer, I want simple facts about the image file, so that I can combine them with the pixel scores when I judge the bill.

#### Acceptance Criteria

1. WHEN Forensics_Handler receives an accepted image, THE Meta_Extractor SHALL compute an ImageMeta with exactly the keys `width`, `height`, `format`, `matches_phone_screen`, `jpeg_recompression_count`, `exif_present` and `exif_software`.
2. THE Meta_Extractor SHALL set `width` and `height` to the pixel size of the image before downscaling, `format` to `PNG` or `JPG` as determined from the file content, and SHALL not use the file name extension.
3. THE Meta_Extractor SHALL set `matches_phone_screen` to true when the pair (width, height) or the pair (height, width) of the image before downscaling equals one entry of Phone_Screen_Resolutions, and to false otherwise.
4. WHEN the image is a JPG, THE Meta_Extractor SHALL set `jpeg_recompression_count` to an integer in the range 0 to 5, equal to the number of detected earlier JPEG compression passes (0 means a single compression), estimated from the JPEG quantization tables and double-quantization traces of the DCT coefficients, and SHALL report 5 when the estimate is greater than 5.
5. WHEN the image is a PNG, or the recompression count cannot be estimated, THE Meta_Extractor SHALL set `jpeg_recompression_count` to null.
6. WHEN the image contains an EXIF block, THE Meta_Extractor SHALL set `exif_present` to true and `exif_software` to the value of the Software tag as a string of at most 64 characters, or to null when the tag is absent.
7. WHEN the image contains no EXIF block, THE Meta_Extractor SHALL set `exif_present` to false and `exif_software` to null.
8. THE Meta_Extractor SHALL not copy GPS location, device serial number, owner name or any other EXIF tag, except the Software tag, into ImageMeta or into any log line.
9. IF the EXIF block is corrupted, THEN THE Meta_Extractor SHALL set `exif_present` to false and `exif_software` to null. IF the JPEG data is corrupted so that the recompression count cannot be estimated, THEN THE Meta_Extractor SHALL set `jpeg_recompression_count` to null. In both cases THE Meta_Extractor SHALL still return all seven ImageMeta keys and SHALL not raise an exception.
10. THE Meta_Extractor SHALL compute ImageMeta without calling Forensics_Model, so that ImageMeta is still available when `forensics_status` = `MODEL_UNAVAILABLE`.
11. FOR ALL valid ImageMeta objects, THE Meta_Extractor SHALL satisfy `deserialize(serialize(m)) == m` (JSON round-trip).

### Requirement 12: ForensicsResult output data interface

**User Story:** As a developer of the fusion-and-ui layer, I want a stable ForensicsResult object, so that I can use the forensics result without depending on the model details.

#### Acceptance Criteria

1. WHEN Forensics_Service finishes processing a request, THE Forensics_Service SHALL return a ForensicsResult in JSON form with exactly nine top-level keys: `fields`, `forensics`, `forensics_status`, `missing_key_fields`, `flags`, `image_meta`, `model_version`, `domain` and `timings_ms`.
2. THE Forensics_Service SHALL return `fields` as a list of exactly five entries, one for each Scored_Field, in the fixed order `amount_vnd`, `datetime`, `txn_id`, `receiver_name`, `receiver_account_last4`, where each entry has the keys `name`, `bbox`, `forensic_score` and `above_threshold`.
3. THE Forensics_Service SHALL return `forensics` as an object with exactly the keys `image_score`, `heatmap_key`, `image_key_field`, `image_threshold` and `image_above_threshold`. `image_score` is a real number in the range 0.0 to 1.0 or null. `heatmap_key` is a string or null. `image_key_field` is one Key_Field_Group name or null (null when `image_score` is null). `image_threshold` is the `image_threshold` of the request Domain from Threshold_Store, or null when the Threshold_Store is unavailable or `forensics_status` = `INVALID_INPUT`.
4. THE Forensics_Service SHALL set `forensics_status` to exactly one value of Forensics_Status.
5. WHEN `forensics_status` is `MODEL_UNAVAILABLE` or `INVALID_INPUT`, THE Forensics_Service SHALL still return all nine top-level keys, with `fields` containing five entries whose `forensic_score` and `above_threshold` are null, `model_version` null when no model was loaded, and `forensics.image_score`, `forensics.heatmap_key`, `forensics.image_key_field` and `forensics.image_above_threshold` null. This applies to every request except one rejected with `CONFIG_ERROR` (Requirements 5.4 and 14.6). A request rejected with `CONFIG_ERROR` SHALL return a JSON object with the single key `error_code` set to `CONFIG_ERROR`, and criteria 1 to 4 and 6 SHALL not apply to it.
6. THE Forensics_Service SHALL set `timings_ms` with the keys `load`, `meta`, `inference`, `score`, `store` and `total`, each a non-negative integer in milliseconds, with `total` not less than the largest of the other values.
7. THE Forensics_Service SHALL name every key of ForensicsResult in lowercase snake_case.
8. FOR ALL valid ForensicsResult objects, THE Forensics_Service SHALL satisfy `deserialize(serialize(r)) == r` (JSON round-trip), without losing or changing the values, types or order of the `fields` list.
9. THE Forensics_Service SHALL not include the pixel arrays, the image content, any account number or any person name in ForensicsResult.
10. THE Forensics_Service SHALL document the schema of ForensicsResult in `docs/API.md`.

### Requirement 13: No verdict and non-accusatory wording

**User Story:** As the product owner, I want the forensics layer to report evidence only, so that every decision stays in Python code of layer 5 and the wording never accuses a person.

#### Acceptance Criteria

1. THE Forensics_Service SHALL ensure that no string value in ForensicsResult, and no flag, error message or log line written by Forensics_Service, contains the substrings RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED (case-sensitive).
2. THE Forensics_Service SHALL not call any LLM, so that every value in ForensicsResult is computed by Python code and the ONNX model.
3. THE Forensics_Service SHALL ensure that no error message, flag, log line or user-facing text contains the phrases "fake bill", "scam" or "fraud" (case-insensitive).
4. THE Forensics_Service SHALL describe a high score in user-facing text as "suspected edit" and describe a missing score as "could not be checked".
5. THE Forensics_Service SHALL ensure that a low Image_Score alone is never described in any message as proof that the image is unedited.

### Requirement 14: Logging, security and configuration

**User Story:** As an operator, I want logs that do not expose personal data and code that contains no secrets, so that the system meets the project's security requirements.

#### Acceptance Criteria

1. WHEN Forensics_Service writes a log line containing an account number, `receiver_name` or `receiver_account_last4`, THE Log_Masker SHALL mask those values before the log line is written, according to the masking rules of the bill-reader spec.
2. THE Forensics_Service SHALL not write to the log the image content, the Pixel_Score_Map, the Heatmap content or the bbox coordinates together with a field value.
3. THE Forensics_Service SHALL read `AWS_REGION`, `UPLOAD_BUCKET`, `FORENSICS_MODEL_PATH` and `GLOBAL_SEED` from environment variables, using the keys in `.env.example`.
4. THE Forensics_Service SHALL contain no access keys, secrets or credentials in the source code, in the Threshold_Store file or in the container image, and scanning these locations for AWS access key patterns or secret values SHALL return 0 results.
5. THE Forensics_Handler SHALL run under the organizer-provided role `hackathon-bedrock-lambda`, passed as the stack parameter `ExecutionRoleArn` (fusion-and-ui Requirement 16 criterion 11). The sandbox account does not allow creating or changing IAM roles, so every function shares this role, whose own policy grants only Amazon Nova, Titan Embeddings, Guardrails and CloudWatch Logs. Access to project resources SHALL be granted only by resource-based policies declared in `aws/template.yaml`. THE Forensics_Handler code SHALL use only `s3:GetObject` and `s3:PutObject` on Upload_Bucket objects and CloudWatch Logs.
6. IF one or more required environment variables (`AWS_REGION`, `UPLOAD_BUCKET`, `FORENSICS_MODEL_PATH`, `GLOBAL_SEED`) are missing or empty when Lambda starts, THEN THE Forensics_Handler SHALL log the name of each missing variable (without logging the value of any variable), refuse to process the request and return the error code `CONFIG_ERROR`.
7. THE Upload_Bucket SHALL delete the uploaded images 7 days after upload, according to the bill-reader spec, and THE Forensics_Service SHALL create no other persistent copy of the image or of the model input.
8. THE Forensics_Service SHALL call no paid AWS service other than S3 and CloudWatch Logs at inference time.

### Requirement 15: Performance, cold start and cost

**User Story:** As the project owner, I want the forensics label to reach the seller soon after the first verdict, at a known cost, so that the follow-up stays useful and within budget.

#### Acceptance Criteria

1. WHILE Lambda is in the warm state, THE Forensics_Service SHALL complete each bill of the validation split sample of 20 SoiBill-VN bills with a p95 of `total` not exceeding 15,000 ms on the deployed Lambda, measured from the moment Forensics_Handler receives the request to the moment it returns the ForensicsResult, over exactly 20 measured invocations (one per bill) run after at least 1 warm-up invocation that is excluded from the statistics, with p95 computed by the nearest-rank method. IF the target is not met, THEN THE Evaluation_Harness SHALL report the measured p95 as a negative result, and the model, tile policy and thresholds SHALL NOT be changed to meet it.
2. WHEN Lambda starts cold, THE Forensics_Handler SHALL load the ONNX session, the Threshold_Store and the Runtime_Plan at global process scope and run one warm-up inference on a blank image of the model input size before the first request is served, and SHALL complete a cold-start invocation, including this loading and warm-up, within the timeout declared in `aws/template.yaml` (30 seconds).
3. WHEN Lambda starts cold, THE Forensics_Handler SHALL write to the log `cold_start` = true together with the start-up time in milliseconds, and the p95 report SHALL separate the warm-invocation group from the cold-invocation group.
4. THE Input_Preparer SHALL limit the long side of the Prepared_Image to 2,000 pixels, so that the number of tiles (at most 20) and the inference time are bounded.
5. THE `aws/template.yaml` SHALL declare for Forensics_Handler a timeout of 30 seconds and a memory size of 3,008 MB, the largest value the sandbox account allows (6,144 MB and 10,240 MB were rejected, measured 2026-11-27 with 2 vCPU at 3,008 MB). THE ONNX session SHALL use 2 intra-op threads. THE measured p95 SHALL be recorded in `data/metrics/`, and a miss of criterion 1 SHALL be reported as a negative result.
6. WHEN Forensics_Service finishes a request, THE Forensics_Service SHALL write to the log the values of `timings_ms`, the number of tiles, the number of ONNX threads and the `forensics_status`.
7. THE Forensics_Service SHALL keep the average Lambda cost for forensics at no more than 0.0030 USD per bill, computed from the billed duration and memory measured on the validation sample of 20 bills.

### Requirement 16: Measurement rules and datasets

**User Story:** As a research team, I want every forensics number produced under the project's measurement rules, so that reported numbers are honest and comparable with published baselines.

#### Acceptance Criteria

1. THE Evaluation_Harness SHALL use only the validation split to lock every threshold and configuration, and SHALL run the test split exactly once.
2. IF a run on the test split has completed, THEN THE Evaluation_Harness SHALL refuse to start a second test-split run, SHALL exit with a non-zero status and an error message stating that the test split has already been used, and SHALL leave the existing test results and the record of the first run unchanged. The record of a completed run SHALL be the presence of a test-run entry in the report, and SHALL not be cleared by the Evaluation_Harness.
3. WHEN a dataset is downloaded or generated, THE Evaluation_Harness SHALL check that the README of that dataset records `GLOBAL_SEED` and the download date (format YYYY-MM-DD), and SHALL report an error naming each dataset whose README lacks one of them.
4. WHEN measuring on any split, THE Evaluation_Harness SHALL apply the same Random_Postprocess, using the same `GLOBAL_SEED`, to every image, genuine and edited alike, before measuring.
5. WHEN a number is reported, THE Evaluation_Harness SHALL print the matching Reference_Points next to it, and SHALL state whether the number is higher than, equal to or lower than each Reference_Point.
6. THE Evaluation_Harness SHALL record every negative result in the report, and SHALL state clearly each comparison in which Forensics_Service is not better than its baseline.
7. THE Evaluation_Harness SHALL read the notebook outputs from `data/metrics/evaluation-results.json` and `data/metrics/trufor-baseline.json`, and SHALL not modify those files or any notebook.
8. IF `data/metrics/evaluation-results.json` or `data/metrics/trufor-baseline.json` is empty (an empty object or zero bytes), is not valid JSON, or lacks a key needed for a report line, THEN THE Evaluation_Harness SHALL mark that line as `NOT_AVAILABLE`, name the missing key or the file-level cause, SHALL not fill the line with a default or estimated value, and SHALL still produce the remaining report lines.
9. THE Evaluation_Harness SHALL use only data with the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa for the bill images it generates, and SHALL not use real bank logos or names.
10. THE Evaluation_Harness SHALL state in the report that AIForge_Doc, DocTamper and Find_It_Again are non-commercial datasets, for use on the slides.
11. WHEN reporting AUC, THE Evaluation_Harness SHALL report the value with 3 decimal places and the number of genuine and edited images behind it.

### Requirement 17: Evidence for H1, field-level aggregation

**User Story:** As a research team, I want to show whether scoring per field beats scoring the whole image with the same model, so that Contribution 2 is supported by a controlled comparison.

#### Acceptance Criteria

1. WHEN testing H1, THE Evaluation_Harness SHALL compute the image-level AUC of four aggregation methods on the same Pixel_Score_Map outputs of the same model: field-level (the largest Group_Score, computed from the Usable_Bbox of the ground-truth field boxes), whole-image top-0.5% mean (the Image_Score of Requirement 8), whole-image mean (the mean of all Pixel_Score_Map values), and whole-image max (the maximum of all Pixel_Score_Map values).
2. THE Evaluation_Harness SHALL report the four AUC values on the validation split and on the test split in one table, together with the Reference_Points, and SHALL state that the validation result of notebook 05b did not support H1 and that the product therefore uses the whole-image top-0.5% mean.
3. IF the field-level AUC is not higher than each of the three whole-image AUC values on the test split, THEN THE Evaluation_Harness SHALL state in the report that H1 is not supported, as a negative result, and SHALL report the four AUC values to 3 decimal places with the number of genuine and edited images, according to Requirement 16 criterion 11.
4. THE Evaluation_Harness SHALL use the same genuine and edited images, the same Random_Postprocess and the same model file for the four methods.
5. THE Evaluation_Harness SHALL report the difference between the field-level AUC and the best whole-image AUC, with the number of images used.

### Requirement 18: Evidence for H2 and the milestone

**User Story:** As a research team, I want the fine-tuned model compared with TruFor and the published baselines, so that the claim of improvement is checked and reported honestly.

#### Acceptance Criteria

1. WHEN testing H2, THE Evaluation_Harness SHALL report the image-level AUC of the fine-tuned model on the AIForge_Doc test split, next to TruFor 0.751, DocTamper 0.563 and GPT-4o 0.509.
2. THE Evaluation_Harness SHALL report the image-level AUC of the TruFor_Baseline measured by this project on the same split with the same Random_Postprocess, taken from `data/metrics/trufor-baseline.json`, next to the published value 0.751.
3. IF the fine-tuned model AUC on the AIForge_Doc test split is less than or equal to 0.751 (the published TruFor value), THEN THE Evaluation_Harness SHALL state in the report that H2 is not supported, as a negative result.
4. WHEN the milestone date of 27 November is reached, THE Evaluation_Harness SHALL report whether the fine-tuned model's image-level AUC on the validation split is strictly higher than the TruFor_Baseline's image-level AUC on the same split, both with the same Random_Postprocess and both to 3 decimal places.
5. IF the fine-tuned model does not beat the TruFor_Baseline on the validation split by the milestone date, THEN THE Forensics_Service SHALL still ship the project's own fine-tuned model in the product, and THE Evaluation_Harness SHALL report the result as a negative result.
6. THE Evaluation_Harness SHALL report the pixel-level F1 on the validation split at the calibrated `pixel_threshold` and at 0.5, and SHALL state which of the two is higher.
7. THE Evaluation_Harness SHALL report the image-level AUC on Find_It_Again (35 forged and 218 genuine documents) for the fine-tuned model and for the TruFor_Baseline, next to the published values, and SHALL state that this set holds forgeries made by humans.

### Requirement 19: Evidence for H3, K1, K2 and per-forgery-type results

**User Story:** As a research team, I want the drop on unseen tools and templates and the cost of locked thresholds reported openly, so that the results show where the layer fails.

#### Acceptance Criteria

1. WHEN testing H3 and K1, THE Evaluation_Harness SHALL report the AUC on a held-out tool or unseen template (the brand Ngân hàng Lúa and the images generated with Amazon Nova Canvas, type F2), next to the AUC on the seen tools and templates, and SHALL report the drop as the difference of the two AUC values.
2. IF the held-out AUC is lower than the seen AUC, THEN THE Evaluation_Harness SHALL report the drop as a negative result K1, with the number of images in each group.
3. WHEN testing K2, THE Evaluation_Harness SHALL report, on the test split, the catch rate (the share of edited images with an Image_Score greater than or equal to the threshold) at the Locked_Threshold of Requirement 9, and the catch rate at the threshold that is optimal on the test split (the threshold that maximizes Youden's J = true positive rate - false positive rate on the test split), with the false alarm rate on genuine bills at both thresholds, each rate stated as a percentage with 1 decimal place together with the number of edited and genuine images behind it.
4. IF the false alarm rate on genuine bills at the Locked_Threshold on the test split is greater than 1%, THEN THE Evaluation_Harness SHALL report that the 1% target was not met, as a negative result K2.
5. THE Evaluation_Harness SHALL report the optimal-on-test threshold only for comparison, and SHALL not write it into the Threshold_Store.
6. THE Evaluation_Harness SHALL report a per-Forgery_Type table with one row for each of F1, F2, F3 and F4, giving the image-level AUC, the catch rate at the Locked_Threshold, the pixel-level F1 where a mask exists, and the number of images.
7. IF a Forgery_Type has fewer than 30 edited images, THEN THE Evaluation_Harness SHALL mark the row as `LOW_SAMPLE` and report the number of images next to the values.
8. THE Evaluation_Harness SHALL report the Image_Score and the Heatmap check for F4 (real transaction with a raised amount) separately, and SHALL report the share of F4 images in which the highest Forensic_Score belongs to `amount_vnd`.
9. WHEN reporting results on the validation sample, THE Evaluation_Harness SHALL check that, for the edited images with a ground-truth mask on `amount_vnd`, the Heatmap value inside the `amount_vnd` bbox is higher than the mean Heatmap value outside all Scored_Field boxes, and SHALL report the share of images that satisfy this check.
10. IF the Evaluation_Harness reports any result of criteria 1 to 9 for a split that is not the one named in that criterion, or a test-split result before the single permitted test run of Requirement 16, criterion 1 has been performed, THEN THE Evaluation_Harness SHALL refuse to report that result and SHALL print an error naming the criterion and the split.

### Requirement 20: Correctness properties for property-based testing

**User Story:** As a developer, I want the test properties stated as requirements, so that the test suite catches boundary bugs that fixed examples miss.

#### Acceptance Criteria

1. FOR ALL Pixel_Score_Map arrays with values in the range 0.0 to 1.0 and all Usable_Bbox values inside the image, THE Field_Scorer SHALL return a Forensic_Score in the range 0.0 to 1.0 (range property).
2. FOR ALL Pixel_Score_Map arrays with values in the range 0.0 to 1.0, THE Image_Scorer SHALL return an Image_Score equal to the mean of the highest `max(1, floor(0.005 * N))` values, not lower than the mean of the whole map and not higher than its maximum (top-k invariant).
3. FOR ALL pairs of Pixel_Score_Map arrays `A` and `B` of the same shape with `B >= A` pixel by pixel, THE Field_Scorer SHALL return a Forensic_Score for `B` that is greater than or equal to the Forensic_Score for `A` (monotonicity of the top-5% mean).
4. FOR ALL image shapes with height and width from 1 to 2,000 pixels, THE Heatmap_Builder SHALL return a Heatmap with the same shape as the Prepared_Image, and the Pixel_Score_Map returned by the pipeline SHALL have the same shape (shape property).
5. FOR ALL valid ForensicsResult objects, THE Forensics_Service SHALL satisfy `deserialize(serialize(r)) == r` (JSON round-trip).
6. FOR ALL valid ImageMeta objects, THE Meta_Extractor SHALL satisfy `deserialize(serialize(m)) == m` (JSON round-trip).
7. FOR ALL images and bbox sets, THE Forensics_Service SHALL return identical `forensics_status`, `forensic_score` and `image_score` values, and a Heatmap whose decoded pixel values are identical, for two runs with the same ONNX file, the same Threshold_Store and the same inputs, with `timings_ms` and `heatmap_key` excluded from the comparison (determinism).
8. FOR ALL bbox sets in which a Scored_Field has a null bbox, THE Image_Scorer SHALL return the same Image_Score as for the same image with every bbox present, the Forensics_Service SHALL never return a missing field as a score of 0.0, and SHALL set `forensics_status` to `PARTIAL` or `NO_KEY_FIELDS` according to Requirement 7.
9. FOR ALL bboxes with coordinates in the range -500 to 3,000 (including `x_min` >= `x_max`, `y_min` >= `y_max` and boxes partly or fully outside the image), THE Field_Scorer SHALL either return a Forensic_Score in the range 0.0 to 1.0 or `null`, and SHALL not raise an exception.
10. FOR ALL Pixel_Score_Map arrays, THE Heatmap_Builder SHALL satisfy the quantization round-trip of Requirement 4, criterion 4.
11. FOR ALL Pixel_Score_Map arrays in which every pixel inside a Usable_Bbox has the same value `v`, THE Field_Scorer SHALL return `v` (constant property).
12. FOR ALL ForensicsResult objects, no string value in `fields`, `forensics`, `flags`, `missing_key_fields` or `image_meta` SHALL contain the substring RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED, and `forensics_status` SHALL be one value of Forensics_Status.
13. THE Evaluation_Harness SHALL run the above properties using the Hypothesis library with at least 100 examples per property and a fixed `GLOBAL_SEED`.
14. THE Evaluation_Harness SHALL test S3 calls and the ONNX session with mock objects, and use 1 to 3 integration examples for the real execution path with the exported model.
15. IF a property fails, THEN THE Evaluation_Harness SHALL report the test as failed, print the shrunk counterexample and `GLOBAL_SEED`, and SHALL not skip that property.
