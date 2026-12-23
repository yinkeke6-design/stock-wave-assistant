#!/usr/bin/env python3
"""Validate a collector artifact against the shared 33-domain acceptance gate.

This tool is deliberately read-only. It never calls a provider or starts collection.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

BAD_STATUSES = {"failed", "empty_unverified", "partial_failed", "partial_pages_pending"}
GOOD_STATUSES = {"acquired", "acquired_unverified", "candidate_rows_acquired", "completed"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate(manifest_path: Path) -> dict[str, Any]:
    errors: list[str] = []
    manifest_path = manifest_path.resolve()
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "BLOCKED", "errors": [f"manifest unreadable: {exc}"]}

    for field in ("dataset_id", "tasks", "counts", "coverage_complete", "strict_pit_ready", "data_file", "data_sha256"):
        if field not in manifest:
            errors.append(f"missing required manifest field: {field}")

    if not isinstance(manifest.get("dataset_id"), str) or not manifest.get("dataset_id", "").strip():
        errors.append("dataset_id must be a non-empty string")

    tasks = manifest.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append("tasks must be a non-empty list")
        tasks = []
    bad_tasks = [
        {"index": i, "status": task.get("status", "missing")}
        for i, task in enumerate(tasks)
        if not isinstance(task, dict) or task.get("status") not in GOOD_STATUSES
    ]
    if bad_tasks:
        errors.append(f"tasks not positively acquired: {bad_tasks[:20]}")

    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        errors.append("counts must be an object")
    else:
        for key in ("failed", "empty_unverified"):
            if counts.get(key, 0) != 0:
                errors.append(f"counts.{key} must be zero, got {counts.get(key)}")

    if manifest.get("coverage_complete") is not True:
        errors.append("coverage_complete is not true")
    if manifest.get("strict_pit_ready") is not True:
        errors.append("strict_pit_ready is not true")

    data_name = manifest.get("data_file")
    expected_hash = manifest.get("data_sha256")
    if isinstance(data_name, str) and data_name:
        data_path = (manifest_path.parent / data_name).resolve()
        if manifest_path.parent not in data_path.parents:
            errors.append("data_file must remain inside the manifest directory")
        elif not data_path.is_file():
            errors.append(f"data_file missing: {data_name}")
        elif not isinstance(expected_hash, str) or sha256(data_path) != expected_hash:
            errors.append("data_file SHA-256 mismatch")
    else:
        errors.append("data_file must be a non-empty relative filename")

    return {
        "dataset_id": manifest.get("dataset_id"),
        "status": "PASS" if not errors else "BLOCKED",
        "task_count": len(tasks),
        "errors": errors,
        "strict_pit_ready": manifest.get("strict_pit_ready") is True,
        "coverage_complete": manifest.get("coverage_complete") is True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="path to manifest.json")
    args = parser.parse_args()
    result = validate(args.manifest)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
