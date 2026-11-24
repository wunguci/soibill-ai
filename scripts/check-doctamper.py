#!/usr/bin/env python
"""Check DocTamper LMDB database structure and count images."""

import lmdb
import os
from pathlib import Path

def check_doctamper():
    doctamper_root = Path('data/raw/doctamper')
    
    if not doctamper_root.exists():
        print(f"DocTamper root not found: {doctamper_root}")
        return
    
    print("=== DocTamper Structure ===\n")
    
    # List subdirectories
    subdirs = [d for d in doctamper_root.iterdir() if d.is_dir()]
    print(f"Found {len(subdirs)} subdirectories:")
    for subdir in sorted(subdirs):
        print(f"  - {subdir.name}")
    
    # Check LMDB databases
    print("\n=== LMDB Database Info ===\n")
    
    fcd_path = doctamper_root / 'DocTamperV1-FCD'
    if fcd_path.exists():
        try:
            env = lmdb.open(str(fcd_path), readonly=True)
            total = env.stat()['entries']
            print(f"DocTamperV1-FCD:")
            print(f"  Total entries: {total}")
            
            # Sample first few keys
            txn = env.begin()
            cursor = txn.cursor()
            keys = []
            for i, (key, _) in enumerate(cursor):
                if i < 5:
                    keys.append(key.decode('utf-8'))
            txn.abort()
            
            print(f"  Sample keys: {keys[:3]}")
            env.close()
        except Exception as e:
            print(f"Error reading DocTamperV1-FCD: {e}")
    
    cc_path = doctamper_root / 'DocTamperV1-CC'
    if cc_path.exists():
        try:
            env = lmdb.open(str(cc_path), readonly=True)
            total = env.stat()['entries']
            print(f"\nDocTamperV1-CC:")
            print(f"  Total entries: {total}")
            env.close()
        except Exception as e:
            print(f"Error reading DocTamperV1-CC: {e}")

if __name__ == '__main__':
    check_doctamper()
