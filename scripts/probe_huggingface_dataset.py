#!/usr/bin/env python3
"""Verify Hugging Face Dataset write access without exposing credentials."""
from __future__ import annotations
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from huggingface_hub import HfApi

repo_id = "yinkaka2024/longxing-stock-data"
token = os.environ.get("HF_TOKEN", "").strip()
if not token:
    raise SystemExit("Missing HF_TOKEN GitHub Actions secret.")

api = HfApi(token=token)
info = api.repo_info(repo_id=repo_id, repo_type="dataset")
if info is None:
    raise SystemExit("Dataset repository was not found or is not accessible.")

probe = {
    "repository": repo_id,
    "repo_type": "dataset",
    "visibility": "private" if getattr(info, "private", False) else "public",
    "write_probe": "pending",
    "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    "note": "Credential is read from HF_TOKEN; token value is never printed or written."
}
tmp = Path("hf_probe.json")
tmp.write_text(json.dumps(probe, ensure_ascii=False, indent=2), encoding="utf-8")
api.upload_file(
    path_or_fileobj=str(tmp),
    path_in_repo="manifests/connection-probe.json",
    repo_id=repo_id,
    repo_type="dataset",
    commit_message="chore(data): verify Hugging Face dataset write access"
)
print(f"[OK] Hugging Face Dataset write access verified: {repo_id}")
print(f"[INFO] Repository visibility: {probe['visibility']}")
