# DocTamper Extracted

Extracted from DocTamperV1-FCD (2.000 mẫu lấy ngẫu nhiên, `GLOBAL_SEED=42`).
Nội dung `images/` và `masks/` không commit (xem `.gitignore`); tạo lại bằng script.

## Structure

```
images/     - ảnh gốc, giữ nguyên bytes (jpg/png), tên theo chỉ số LMDB (000001234.jpg)
masks/      - mask xám PNG lossless, cùng tên (000001234.png), giá trị pixel thô
```

## Generate

Cần `data/raw/doctamper/DocTamperV1-FCD/data.mdb` (giải nén bằng mật khẩu trong `data/raw/doctamper/README.md`).

```bash
python scripts/extract-doctamper.py --subset DocTamperV1-FCD --n 2000
```

## Use in Training

```python
from pathlib import Path
import cv2
import torch
from torch.utils.data import Dataset, DataLoader

class DocTamperDataset(Dataset):
    def __init__(self, root_dir='data/doctamper-extracted'):
        self.img_dir = Path(root_dir) / 'images'
        self.mask_dir = Path(root_dir) / 'masks'
        self.img_files = sorted(
            p for p in self.img_dir.iterdir() if p.suffix in ('.jpg', '.png')
        )
    
    def __len__(self):
        return len(self.img_files)
    
    def __getitem__(self, idx):
        img_path = self.img_files[idx]
        mask_path = self.mask_dir / f'{img_path.stem}.png'
        
        img = cv2.imread(str(img_path))
        mask = cv2.imread(str(mask_path), 0)
        
        # Normalize
        img = torch.from_numpy(img).permute(2, 0, 1).float() / 255.0
        mask = torch.from_numpy(mask).long()
        
        return img, mask

# Usage
dataset = DocTamperDataset()
loader = DataLoader(dataset, batch_size=32, shuffle=True)
```
