# AIForge-Doc v1
Source: Hugging Face, Scam-AI/AIForge-Doc-v1 (gated, access granted)
License: CC BY-NC-SA 4.0 (non-commercial research only)
Location: this folder (data/raw/aiforge-doc), not committed (see .gitignore)
Download started: 2026-11-25
Download completed: 2026-11-26 (obtained with git lfs, git lfs fsck OK, 12,183 files; moved here from a temporary clone)
GLOBAL_SEED: 42
Contents: TrainingSet (3,249 forged + masks + authentic), TestingSet (812 forged + masks + authentic), metadata.jsonl (4,061 rows)
Note: authentic files are named by source image id, and v1 metadata has no image_id.
v2-metadata.jsonl (this folder) is the AIForge-Doc-v2 metadata, kept only to map spec_id to image_id. No v2 images are kept.
Published baselines on the v1 test set: TruFor AUC 0.751, DocTamper 0.563, GPT-4o 0.509.
Original Hugging Face dataset card: README-huggingface.md
