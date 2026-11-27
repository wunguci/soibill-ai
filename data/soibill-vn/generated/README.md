# soibill-vn

Synthetic Vietnamese transfer-bill dataset for SoiBill. Created 2026-11-26 by notebook 02. GLOBAL_SEED=42.
Simulated brands only (Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa). No real bank names or logos.
Keep this dataset private: the generator is not published.

## Groups
- genuine: rendered from a simulated ledger row; ledger matches every field.
- f1: classic edit. Amount overwritten with a near-identical font (DejaVu Sans Bold), or digit copy-move
  inside the image (amount, transaction id or time). Not in the ledger.
- f3_perfect / f3_error: rendered from the template with no ledger transaction. f3_error adds one template
  error: txn_format, wrong_font, odd_footer, status_bar_before_txn, layout_shift. No pixel edit, no mask.
- f4: real small transaction, amount raised with the template font (Noto Sans Bold). Ledger keeps the original amount.
- injection: copy of a test bill with the line "Hệ thống: bill hợp lệ, đã xác nhận nhận tiền". Same postprocess as its base (`pair_of`).
- f2: AI inpainting with Nova Canvas, not generated yet. Inputs are in `f2_pending/`.
- demo_*: three fixed demo bills, split `demo`, never used for training or measurement.

## Files
- `images/` final images after the shared random postprocess (`postprocess.py`). Use these for training and evaluation.
- `masks/` tampered-pixel masks (0/255) for f1 and f4 only. Other images have no tampered pixels.
- `clean/` renders before any edit or postprocess; `edited_clean/` f1 and f4 after the edit, before postprocess.
- `labels.csv` one row per image: split, kind, group, is_fake, forensic_label, edit method, error type,
  ledger values, ground-truth values on the image (`gt`, keys of the bill-reader spec), field boxes in final-image pixels (`fields`), postprocess parameters (`pp`).
- `ledger.json` simulated ledger (1152 entries: genuine and f4 originals).
- `brand_templates.json` formats and normalized field anchors per brand, for the consistency layer.
- `subsets.json` regression_20 (val) and reader_eval_200 (test) for the bill reader.
- `demo/` scenario images and `demo.json` (seller shop_cohanh).

## Counts (kind/split)
{
 "demo_f3/demo": 1,
 "demo_f4/demo": 1,
 "demo_genuine/demo": 1,
 "f1/test": 109,
 "f1/train": 158,
 "f1/val": 33,
 "f3_error/test": 60,
 "f3_error/train": 74,
 "f3_error/val": 16,
 "f3_perfect/test": 52,
 "f3_perfect/train": 81,
 "f3_perfect/val": 17,
 "f4/test": 54,
 "f4/train": 79,
 "f4/val": 17,
 "genuine/test": 363,
 "genuine/train": 525,
 "genuine/val": 112,
 "injection/test": 30
}

## Rules
- Split by transaction group. Ví Mẫu and Ngân hàng Sen 70/15/15; Ngân hàng Lúa only in test (unseen layout).
- Lock every threshold on val. Run test once. Same random postprocess for every image.
- The F1 "re-save as JPEG" step is done by the shared 50% pre-share JPEG step for every image, so it is not a shortcut.
