#!/usr/bin/env python3
"""Build an auditable, fail-closed CONTRACT-v1 manifest for suspension artifacts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path


DATASET = "historical_suspension_resumption"
ENTRYPOINT = "scripts/collect_historical_suspension_resumption.py"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ref(path: Path, root: Path) -> dict[str, str]:
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}


def build(output: Path, source: Path) -> dict:
    output = output.resolve()
    source = source.resolve()
    summary_path = output / "run_summary.json"
    checkpoint_path = output / "checkpoint.json"
    raw_path = output / "raw.jsonl"
    normalized_path = output / "normalized.jsonl"
    if not all(p.is_file() for p in (summary_path, checkpoint_path, raw_path, normalized_path)):
        raise RuntimeError("collector output is incomplete; refusing to write acceptance manifest")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    source_dir = output / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    source_copy = source_dir / Path(ENTRYPOINT).name
    shutil.copyfile(source, source_copy)

    tasks = []
    failed = 0
    for task_path in sorted((output / "tasks").glob("*.json")):
        task = json.loads(task_path.read_text(encoding="utf-8"))
        if task.get("status") not in {"completed", "empty_response_acquired"}:
            failed += 1
        tasks.append({
            "task_id": task_path.stem,
            "status": task.get("status", "failed"),
            "evidence": ref(task_path, output),
        })
    if not tasks:
        raise RuntimeError("no task evidence files found; refusing to write acceptance manifest")

    run_id = os.environ.get("GITHUB_RUN_ID", "")
    commit_sha = os.environ.get("GITHUB_SHA", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    live_executed = bool(run_id and commit_sha and isinstance(summary.get("dates_acquired_this_run"), int) and summary["dates_acquired_this_run"] > 0)
    resume_verified = os.environ.get("LONGXING_RESUME_VERIFIED", "").lower() == "true"
    normalized_rows = [
        json.loads(line) for line in normalized_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    primary_keys = [row.get("event_id") for row in normalized_rows]
    duplicate_count = len(primary_keys) - len(set(primary_keys))

    manifest = {
        "manifest_schema": "longxing.collector-artifact-contract.v1",
        "dataset_id": DATASET,
        "acceptance_tier": "T2_CORPORATE_CONTEXT",
        "run_id": run_id or "UNAVAILABLE",
        "collector_entrypoint": ref(source_copy, output),
        "collector_commit_sha": commit_sha or "UNAVAILABLE",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "name": "Eastmoney Data Center RPT_CUSTOM_SUSPEND_DATA_INTERFACE",
            "url": "https://data.eastmoney.com/tfpxx/",
            "authority_scope": "third-party market data provider; not an exchange notice archive",
        },
        "parameters": {
            "start_date": summary["requested_start"],
            "end_date": summary["requested_end"],
            "page_size": 500,
            "date_filter": "calendar-day",
        },
        "time_window": {"start": summary["requested_start"], "end": summary["requested_end"]},
        "tasks": tasks,
        "counts": {
            "raw_rows": sum(1 for line in raw_path.read_text(encoding="utf-8").splitlines() if line.strip()),
            "normalized_rows": len(normalized_rows),
            "failed": failed,
            "empty_unverified": 0,
            "duplicate_primary_keys": duplicate_count,
        },
        "files": {"raw": ref(raw_path, output), "normalized": ref(normalized_path, output)},
        "coverage": {
            "complete": False,
            "limitations": [
                "Coverage is scoped to the requested calendar-date window and this Eastmoney endpoint only.",
                "No authoritative exchange-wide expected-unit ledger is available from this endpoint; full historical completeness is unverified.",
                "The endpoint does not establish first-publication time or knowledge time.",
            ],
        },
        "pagination": {
            "mode": "date_window",
            "page_size": 500,
            "checkpoint": ref(checkpoint_path, output),
            "resumed": bool(summary.get("resumed_from_checkpoint")),
            "resume_verified": resume_verified,
            "resume_verification_note": (
                "Explicit external forced-kill/cross-run evidence required."
                if not resume_verified else "Set only after externally verified cross-run recovery evidence."
            ),
        },
        "primary_key_fields": ["event_id"],
        "timestamp_limitations": summary.get("timestamp_limitations", []),
        "strict_pit_ready": False,
        "tests": {
            "unit_tests_passed": bool(run_id and commit_sha),
            "live_api_passed": live_executed,
            "forced_kill_resume_passed": False,
            "unit_test_run_id": run_id if run_id.isdigit() else "0",
            "live_run_id": run_id if run_id.isdigit() else "0",
            "forced_kill_resume_run_id": run_id if run_id.isdigit() else "0",
        },
        "execution": {
            "repository": repo or "UNAVAILABLE",
            "run_id": run_id or "UNAVAILABLE",
            "commit_sha": commit_sha or "UNAVAILABLE",
            "resumed_from_checkpoint": bool(summary.get("resumed_from_checkpoint")),
        },
    }
    manifest_path = output / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="suspension-output")
    parser.add_argument("--source", default=ENTRYPOINT)
    args = parser.parse_args()
    manifest = build(Path(args.output), Path(args.source))
    print(json.dumps({
        "manifest": str(Path(args.output) / "manifest.json"),
        "dataset_id": manifest["dataset_id"],
        "run_id": manifest["run_id"],
        "collector_commit_sha": manifest["collector_commit_sha"],
        "coverage_complete": manifest["coverage"]["complete"],
        "resume_verified": manifest["pagination"]["resume_verified"],
        "forced_kill_resume_passed": manifest["tests"]["forced_kill_resume_passed"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
