#!/usr/bin/env python3
"""Verify Hugging Face Dataset write access without exposing credentials."""
from __future__ import annotations
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from huggingface_hub import HfApi

REPO_ID = "yinkaka2024/longxing-stock-data"
token = os.environ.get("HF_TOKEN", "").strip()
if not token:
    raise SystemExit("Missing HF_TOKEN GitHub Actions secret.")

api = HfApi(token=token)
info = api.repo_info(repo_id=REPO_ID, repo_type="dataset")
if info is None:
    raise SystemExit("Dataset repository was not found or is not accessible.")

manifest = {
    "repository": REPO_ID,
    "repo_type": "dataset",
    "visibility": "private" if getattr(info, "private", False) else "public",
    "write_probe": "passed",
    "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    "note": "Token is read from HF_TOKEN and is never printed or written."
}
path = Path("hf_connection_probe.json")
path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
api.upload_file(
    path_or_fileobj=str(path),
    path_in_repo="manifests/connection-probe.json",
    repo_id=REPO_ID,
    repo_type="dataset",
    commit_message="chore(data): verify Hugging Face dataset write access"
)
print(f"[OK] Hugging Face Dataset write access verified: {REPO_ID}")
print(f"[INFO] Dataset visibility: {manifest['visibility']}")
