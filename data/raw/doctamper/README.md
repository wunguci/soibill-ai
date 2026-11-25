# DocTamper

Source: Kaggle (dinmkeljiame/doctamper)
Password: IntSig_DLVC_411
License: Non-commercial research only
Downloaded: 2024-11-24
Repo: https://github.com/qcf-568/DocTamper

## Datasets

- **DocTamperV1-FCD**: Financial/Receipt documents (use to SoiBill) - 4.001 images
- **DocTamperV1-SCD**: Scene document - 3.000+ images
- **DocTamperV1-TestingSet**: Testing set
- **DocTamperV1-TrainingSet**: Training set

## Extracted Data

Extracted images: `../../doctamper-extracted/images/` (2.000 images, keep original bytes)
Extracted masks: `../../doctamper-extracted/masks/` (2.000 mask, PNG lossless)
Seed: `GLOBAL_SEED=42` (randomly select 2,000 indices)

Command: `python scripts/extract-doctamper.py`

## Usage

Visualize images:
```bash
cd /d/workspace/techday_momo/DocTamper
python vizlmdb.py --input /d/workspace/techday_momo/soibill-ai/data/raw/doctamper/DocTamperV1-FCD --i 0
```

Load extracted data in Python:
```python
from pathlib import Path
import cv2

img_dir = Path('data/doctamper-extracted/images')
mask_dir = Path('data/doctamper-extracted/masks')

for img_file in sorted(img_dir.iterdir())[:10]:
    img = cv2.imread(str(img_file))
    mask = cv2.imread(str(mask_dir / f'{img_file.stem}.png'), 0)
```

Dataloader: https://github.com/qcf-568/DocTamper/blob/main/models/eval_dtd.py

## Training

Loss function với ignore_index:
```python
import cv2
import torch.nn as nn

loss_fn = nn.CrossEntropyLoss(ignore_index=100)
gt_mask = cv2.imread(mask_path, 0)
gt_mask[gt_mask < 8] = 0
gt_mask[gt_mask > 160] = 1
gt_mask[gt_mask > 1] = 100
loss = loss_fn(pred, gt_mask)
```

## Notes for SoiBill

- Use DocTamperV1-FCD for pretraining (financial documents similar to bills)
- Extract only needed subset to save disk space (2.000 images extracted by default)
- Fine-tune on AIForge-Doc + SoiBill-VN after pretraining
