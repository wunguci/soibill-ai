# DocTamper Extracted

Extracted from DocTamperV1-FCD (2.000 ảnh, 2.000 mask).

## Structure

```
images/     - JPG images (2.000 files)
masks/      - Binary masks (2.000 files)
```

## Generate

```bash
python scripts/extract-doctamper.py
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
        self.img_files = sorted(self.img_dir.glob('*.jpg'))
    
    def __len__(self):
        return len(self.img_files)
    
    def __getitem__(self, idx):
        img_path = self.img_files[idx]
        mask_path = self.mask_dir / f'{img_path.stem}.bin'
        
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
