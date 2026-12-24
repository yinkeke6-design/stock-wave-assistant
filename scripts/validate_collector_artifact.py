#!/usr/bin/env python3
"""Read-only CONTRACT-v1 validator for the 33 core data collector artifacts."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

GOOD_STATUSES = {"acquired", "completed"}
PIT_FIELDS = ("report_period", "source_public_at", "known_at", "captured_at")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def contained_file(root: Path, value: Any, label: str, errors: list[str]) -> Path | None:
    if not isinstance(value, dict) or not isinstance(value.get("path"), str) or not value["path"]:
        errors.append(f"{label} must provide a relative path and sha256")
        return None
    target = (root / value["path"]).resolve()
    if root not in target.parents:
        errors.append(f"{label} path must remain inside the manifest directory")
        return None
    if not target.is_file():
        errors.append(f"{label} file missing: {value['path']}")
        return None
    expected = value.get("sha256")
    if not isinstance(expected, str) or sha256(target) != expected:
        errors.append(f"{label} SHA-256 mismatch")
        return None
    return target


def validate(manifest_path: Path) -> dict[str, Any]:
    errors: list[str] = []
    manifest_path = manifest_path.resolve()
    root = manifest_path.parent
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "BLOCKED", "errors": [f"manifest unreadable: {exc}"]}

    # C1 + C5: reproducible collector/run provenance.
    for field in ("dataset_id", "run_id", "collector_entrypoint", "created_at",
                  "source", "parameters", "time_window", "tasks", "counts",
                  "coverage", "pagination", "files", "tests", "strict_pit_ready"):
        if field not in manifest:
            errors.append(f"missing required manifest field: {field}")
    if not isinstance(manifest.get("dataset_id"), str) or not manifest.get("dataset_id", "").strip():
        errors.append("dataset_id must be a non-empty string")
    if not isinstance(manifest.get("collector_entrypoint"), str) or not manifest.get("collector_entrypoint", "").strip():
        errors.append("collector_entrypoint must be a non-empty string")
    if not isinstance(manifest.get("parameters"), dict) or not manifest.get("parameters"):
        errors.append("parameters must be a non-empty object")
    if not isinstance(manifest.get("source"), dict) or not manifest.get("source", {}).get("name"):
        errors.append("source.name must identify the actual source")
    window = manifest.get("time_window")
    if not isinstance(window, dict) or not window.get("start") or not window.get("end"):
        errors.append("time_window must include start and end")

    tasks = manifest.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append("tasks must be a non-empty list")
        tasks = []
    bad_tasks = [
        {"index": i, "status": task.get("status", "missing") if isinstance(task, dict) else "invalid"}
        for i, task in enumerate(tasks)
        if not isinstance(task, dict) or task.get("status") not in GOOD_STATUSES
    ]
    if bad_tasks:
        errors.append(f"tasks not positively acquired: {bad_tasks[:20]}")
    for index, task in enumerate(tasks):
        if isinstance(task, dict):
            contained_file(root, task.get("evidence"), f"tasks[{index}].evidence", errors)

    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        errors.append("counts must be an object")
    else:
        for key in ("failed", "empty_unverified"):
            if counts.get(key, 0) != 0:
                errors.append(f"counts.{key} must be zero, got {counts.get(key)}")

    # C2: full requested range plus a persisted, verified cross-run resume checkpoint.
    coverage = manifest.get("coverage")
    if not isinstance(coverage, dict) or coverage.get("complete") is not True:
        errors.append("coverage.complete is not true")
    if not isinstance(coverage, dict) or not coverage.get("universe"):
        errors.append("coverage must identify the covered universe")
    elif not isinstance(coverage.get("evidence"), list) or not coverage["evidence"]:
        errors.append("coverage.evidence must contain hashed evidence files")
    else:
        for index, evidence in enumerate(coverage["evidence"]):
            contained_file(root, evidence, f"coverage.evidence[{index}]", errors)
    pagination = manifest.get("pagination")
    if not isinstance(pagination, dict):
        errors.append("pagination must be an object")
    else:
        if not pagination.get("mode"):
            errors.append("pagination.mode is required")
        if pagination.get("resume_verified") is not True or pagination.get("resumed") is not True:
            errors.append("cross-run checkpoint resume has not been verified")
        contained_file(root, pagination.get("checkpoint"), "checkpoint", errors)

    # C4: retain immutable source payload and a separately normalized dataset.
    files = manifest.get("files")
    raw_path = normalized_path = None
    if not isinstance(files, dict):
        errors.append("files must contain raw and normalized entries")
    else:
        raw_path = contained_file(root, files.get("raw"), "raw", errors)
        normalized_path = contained_file(root, files.get("normalized"), "normalized", errors)

    # C6: inspect every normalized row; capture time cannot substitute for PIT time.
    if normalized_path is not None:
        try:
            with normalized_path.open(encoding="utf-8") as stream:
                row_count = 0
                for line_no, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    row_count += 1
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        errors.append(f"normalized row {line_no} is not valid JSON")
                        continue
                    if not isinstance(row, dict):
                        errors.append(f"normalized row {line_no} must be an object")
                        continue
                    for field in PIT_FIELDS:
                        if field not in row:
                            errors.append(f"normalized row {line_no} missing PIT field: {field}")
                    for field in ("source_public_at", "known_at", "captured_at"):
                        value = row.get(field)
                        if not isinstance(value, str) or not value.strip() or value.upper() in {"UNKNOWN", "UNAVAILABLE", "NULL"}:
                            errors.append(f"normalized row {line_no} has no evidenced {field}")
                    for field in ("source_public_at_evidence", "known_at_evidence"):
                        evidence = row.get(field)
                        if not isinstance(evidence, dict) or not evidence.get("source_url") or not evidence.get("source_record_id"):
                            errors.append(f"normalized row {line_no} missing auditable {field}")
                if row_count == 0:
                    errors.append("normalized data contains no rows")
        except OSError as exc:
            errors.append(f"normalized file unreadable: {exc}")

    if manifest.get("strict_pit_ready") is not True:
        errors.append("strict_pit_ready is not true")

    # C7: tests alone are insufficient; require a real source run and kill/resume proof.
    tests = manifest.get("tests")
    if not isinstance(tests, dict):
        errors.append("tests must be an object")
    else:
        for key in ("unit_tests_passed", "live_api_passed", "forced_kill_resume_passed"):
            if tests.get(key) is not True:
                errors.append(f"tests.{key} is not true")
        for key in ("unit_test_run_id", "live_run_id"):
            if not tests.get(key):
                errors.append(f"tests.{key} is required")

    return {
        "dataset_id": manifest.get("dataset_id"),
        "status": "PASS" if not errors else "BLOCKED",
        "task_count": len(tasks),
        "raw_file_verified": raw_path is not None,
        "normalized_file_verified": normalized_path is not None,
        "strict_pit_ready": manifest.get("strict_pit_ready") is True,
        "coverage_complete": isinstance(coverage, dict) and coverage.get("complete") is True,
        "errors": errors,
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
