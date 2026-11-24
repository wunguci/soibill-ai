#!/usr/bin/env python
"""Extract images and masks from DocTamper LMDB database."""

import lmdb
import os
import io
from pathlib import Path
from PIL import Image

def extract_doctamper(max_images=20000, subset='DocTamperV1-FCD'):
    """Extract images and masks from DocTamper LMDB to filesystem."""
    
    doctamper_path = Path('data/raw/doctamper') / subset
    output_dir = Path('data/doctamper-extracted')
    
    if not doctamper_path.exists():
        print(f"Path not found: {doctamper_path}")
        return
    
    # Create output directories
    img_dir = output_dir / 'images'
    mask_dir = output_dir / 'masks'
    img_dir.mkdir(parents=True, exist_ok=True)
    mask_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"=== Extracting {subset} ===")
    print(f"Output: {output_dir.absolute()}\n")
    
    # Open LMDB
    env = lmdb.open(str(doctamper_path), readonly=True)
    txn = env.begin()
    
    img_count = 0
    mask_count = 0
    
    # Iterate through LMDB entries
    cursor = txn.cursor()
    for key, value in cursor:
        key_str = key.decode('utf-8')
        
        # Key format: typically 'image_<id>' or 'mask_<id>'
        # Extract based on key pattern
        
        try:
            if 'image' in key_str:
                img_id = key_str.replace('image_', '').replace('image', '')
                if not img_id:
                    img_id = str(img_count)
                
                # Try to load as image
                try:
                    img = Image.open(io.BytesIO(value))
                    img_path = img_dir / f'{img_id}.jpg'
                    img.save(img_path, 'JPEG')
                    img_count += 1
                except:
                    # If not image, save as binary
                    img_path = img_dir / f'{img_id}.bin'
                    with open(img_path, 'wb') as f:
                        f.write(value)
                    img_count += 1
                
                if img_count % 1000 == 0:
                    print(f'  Extracted {img_count} images...')
                
                if img_count >= max_images:
                    break
            
            elif 'mask' in key_str or 'label' in key_str:
                mask_id = key_str.replace('mask_', '').replace('label_', '').replace('mask', '').replace('label', '')
                if not mask_id:
                    mask_id = str(mask_count)
                
                # Save mask as binary
                mask_path = mask_dir / f'{mask_id}.bin'
                with open(mask_path, 'wb') as f:
                    f.write(value)
                mask_count += 1
        
        except Exception as e:
            print(f"  Warning: Failed to process {key_str}: {e}")
            continue
    
    txn.abort()
    env.close()
    
    print(f"\nDone!")
    print(f"  Images extracted: {img_count}")
    print(f"  Masks extracted: {mask_count}")
    print(f"  Output directory: {output_dir.absolute()}")

if __name__ == '__main__':
    extract_doctamper(max_images=20000, subset='DocTamperV1-FCD')
