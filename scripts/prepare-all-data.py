#!/usr/bin/env python
"""
Master script to prepare all datasets and create necessary files.
For Group 1 (Forensics) to setup all data.
"""

import os
import subprocess
from pathlib import Path

def run_cmd(cmd, desc):
    """Run command and report result."""
    print(f"\n{'=' * 60}")
    print(f"→ {desc}")
    print(f"{'=' * 60}")
    result = subprocess.run(cmd, shell=True)
    if result.returncode == 0:
        print(f"{desc} - Done")
    else:
        print(f"{desc} - Failed")
    return result.returncode == 0

def main():
    print("\n" + "=" * 60)
    print("SoiBill - Data Preparation Script")
    print("=" * 60)
    
    # 1. Check DocTamper
    print("\n1. Checking DocTamper...")
    run_cmd("python scripts/check-doctamper.py", "Check DocTamper LMDB")
    
    # 2. Extract DocTamper
    print("\n2. Extracting DocTamper...")
    run_cmd("python scripts/extract-doctamper.py", "Extract DocTamper images and masks")
    
    # 3. Create data directories
    print("\n3. Creating data directories...")
    dirs = [
        "data/splits",
        "data/metrics",
        "data/soibill-vn/generated/real",
        "data/soibill-vn/generated/f1-classic-edit",
        "data/soibill-vn/generated/f2-ai-edit",
        "data/soibill-vn/generated/f3-fabricated/perfect",
        "data/soibill-vn/generated/f3-fabricated/with-errors",
        "data/soibill-vn/generated/f4-tampered-amount",
        "data/user-real",
    ]
    for d in dirs:
        Path(d).mkdir(parents=True, exist_ok=True)
    print("Created data directories")
    
    # 4. Download Kaggle datasets (optional)
    print("\n4. Kaggle datasets (optional - run if needed):")
    print("   PowerShell: .\\scripts\\prepare-kaggle.ps1")
    print("   Bash: bash scripts/prepare-kaggle.sh")
    
    # 5. Summary
    print("\n" + "=" * 60)
    print("Summary")
    print("=" * 60)
    print("\nDatasets ready:")
    print("  DocTamper (extracted): data/doctamper-extracted/")
    print("  Directories created: data/soibill-vn/, data/splits/, etc.")
    print("\nNext steps for Group 1:")
    print("  1. Create Kaggle notebook")
    print("  2. Download AIForge-Doc (when approved)")
    print("  3. Train TruFor baseline (Checkpoint 1)")
    print("\nNext steps for Group 2:")
    print("  1. Create bill templates (HTML)")
    print("  2. Generate SoiBill-VN data")
    print("\nNext steps for Group 3:")
    print("  1. Implement Layer 1 (bill reader)")
    print("  2. Implement Layer 2 (reconcile)")
    print("\nNext steps for Group 4:")
    print("  1. Setup AWS Lambda and Bedrock")
    print("  2. Frontend layout and styling")
    print("\n" + "=" * 60)

if __name__ == '__main__':
    main()
