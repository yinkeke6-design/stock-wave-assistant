#!/usr/bin/env python3
"""Preflight the 33 collectors before staged full-history acquisition.

This gate validates collector capability and bounded evidence. It deliberately
does not require full-history coverage or strict PIT readiness: those are
post-collection data gates. A complete READY result unlocks staged historical
acquisition; only the later CONTRACT-v2 validator can accept the data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

try:
    from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, parse_timestamp
except ModuleNotFoundError:
    from validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, parse_timestamp

PIT_FIELDS = ("report_period", "source_public_at", "known_at", "captured_at")
PAGINATION_MODES = {"cursor", "full_dump", "date_window", "snapshot"}
FATAL_TASK_STATES = {"failed", "blocked_credentials", "blocked_provider", "source_blocked", "source_or_collector_blocked", "timeout", "collector_error"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_ref(root: Path, value: Any, label: str, errors: list[str]) -> Path | None:
    if not isinstance(value, dict) or not isinstance(value.get("path"), str) or not value["path"]:
        errors.append(f"{label} must provide a relative path and sha256")
        return None
    target = (root / value["path"]).resolve()
    if root.resolve() not in target.parents:
        errors.append(f"{label} path escapes manifest directory")
        return None
    if not target.is_file():
        errors.append(f"{label} file missing: {value['path']}")
        return None
    expected = value.get("sha256")
    if not isinstance(expected, str) or sha256(target) != expected:
        errors.append(f"{label} SHA-256 mismatch")
        return None
    return target


def read_jsonl(path: Path, label: str, errors: list[str]) -> list[dict]:
    rows = []
    try:
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                errors.append(f"{label} row {line_no} is invalid JSON")
                continue
            if not isinstance(row, dict):
                errors.append(f"{label} row {line_no} must be an object")
                continue
            rows.append(row)
    except OSError as exc:
        errors.append(f"{label} unreadable: {exc}")
    return rows


def validate_domain(manifest_path: Path, expected_id: str, expected_tier: str) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    root = manifest_path.parent
    if not manifest_path.is_file():
        return {"dataset_id": expected_id, "status": "MISSING", "errors": ["manifest.json not found"], "warnings": []}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"dataset_id": expected_id, "status": "BLOCKED", "errors": [f"manifest invalid: {type(exc).__name__}: {exc}"], "warnings": []}

    if manifest.get("dataset_id") != expected_id:
        errors.append(f"dataset_id mismatch: expected {expected_id}, got {manifest.get('dataset_id')!r}")
    if manifest.get("acceptance_tier") != expected_tier:
        errors.append(f"acceptance_tier mismatch: expected {expected_tier}, got {manifest.get('acceptance_tier')!r}")

    verify_ref(root, manifest.get("collector_entrypoint"), "collector_entrypoint", errors)
    files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    raw_path = verify_ref(root, files.get("raw"), "files.raw", errors)
    normalized_path = verify_ref(root, files.get("normalized"), "files.normalized", errors)
    raw_rows = read_jsonl(raw_path, "raw", errors) if raw_path else []
    normalized_rows = read_jsonl(normalized_path, "normalized", errors) if normalized_path else []

    raw_ids = [row.get("source_record_id") or row.get("primary_key") for row in raw_rows]
    normalized_ids = [row.get("source_record_id") or row.get("primary_key") for row in normalized_rows]
    if not raw_rows:
        errors.append("raw layer has no rows")
    if not normalized_rows:
        errors.append("normalized layer has no rows")
    if any(not isinstance(value, str) or not value.strip() for value in raw_ids):
        errors.append("raw layer contains rows without source_record_id")
    if any(not isinstance(value, str) or not value.strip() for value in normalized_ids):
        errors.append("normalized layer contains rows without source_record_id")
    if len(raw_ids) != len(set(raw_ids)):
        errors.append("raw layer contains duplicate source_record_id values")
    if set(raw_ids) != set(normalized_ids):
        errors.append("raw and normalized source_record_id sets do not match")

    unknown_counts = {field: 0 for field in ("source_public_at", "known_at")}
    for row_no, row in enumerate(normalized_rows, 1):
        missing = [field for field in PIT_FIELDS if field not in row]
        if missing:
            errors.append(f"normalized row {row_no} missing PIT schema fields: {', '.join(missing)}")
            continue
        if parse_timestamp(row.get("captured_at")) is None:
            errors.append(f"normalized row {row_no} captured_at must be timezone-aware ISO-8601")
        for field in ("source_public_at", "known_at"):
            value = row.get(field)
            if field == "source_public_at" and value in (None, "") and row.get("source_public_at_verified") is False and isinstance(row.get("source_publication_evidence"), dict):
                value = "UNKNOWN"
            if value in (None, ""):
                errors.append(f"normalized row {row_no} {field} must be a timestamp or explicit UNKNOWN")
            elif value == "UNKNOWN":
                unknown_counts[field] += 1
    for field, count in unknown_counts.items():
        if count:
            warnings.append(f"{field}=UNKNOWN for {count}/{len(normalized_rows)} bounded rows; strict PIT acceptance remains blocked until source-backed evidence is supplied")

    pagination = manifest.get("pagination") if isinstance(manifest.get("pagination"), dict) else {}
    mode = pagination.get("mode")
    durable_unit_mode = isinstance(mode, str) and mode.startswith("per-") and mode.endswith("durable checkpoint")
    if mode not in PAGINATION_MODES and not durable_unit_mode:
        errors.append(f"pagination.mode unsupported: {mode!r}")
    pages_fetched = pagination.get("pages_fetched")
    if not isinstance(pages_fetched, int) or isinstance(pages_fetched, bool) or pages_fetched < 1:
        task_count = len(manifest.get("tasks", [])) if isinstance(manifest.get("tasks"), list) else 0
        if not durable_unit_mode or task_count < 1:
            errors.append("pagination.pages_fetched must be positive, or durable-unit mode must contain recorded tasks")
    if pagination.get("resumed") is not True:
        errors.append("pagination.resumed must be true after forced interruption")
    if pagination.get("resume_verified") is not True:
        errors.append("pagination.resume_verified must be true after forced interruption")
    checkpoint_path = verify_ref(root, pagination.get("checkpoint"), "pagination.checkpoint", errors)

    tests = manifest.get("tests") if isinstance(manifest.get("tests"), dict) else {}
    for field in ("unit_tests_passed", "live_api_passed", "forced_kill_resume_passed"):
        if tests.get(field) is not True:
            errors.append(f"tests.{field} must be true")
    resume_evidence_path = verify_ref(root, tests.get("forced_kill_resume_evidence"), "tests.forced_kill_resume_evidence", errors)
    if resume_evidence_path is not None:
        try:
            resume_evidence = json.loads(resume_evidence_path.read_text(encoding="utf-8"))
        except Exception as exc:
            resume_evidence = {}
            errors.append(f"forced-resume evidence is invalid JSON: {type(exc).__name__}")
        if resume_evidence.get("forced_kill") is not True:
            errors.append("forced-resume evidence must prove a non-zero forced-kill exit")
        if resume_evidence.get("resumed") is not True:
            errors.append("forced-resume evidence must prove the resumed collector completed")
        if resume_evidence.get("duplicate_primary_keys") != 0:
            errors.append("forced-resume evidence must prove zero duplicate primary keys")
        for field in ("pre_kill_checkpoint_sha256", "post_resume_checkpoint_sha256"):
            if not isinstance(resume_evidence.get(field), str) or not resume_evidence[field]:
                errors.append(f"forced-resume evidence missing {field}")
        if checkpoint_path is not None and resume_evidence.get("post_resume_checkpoint_sha256") != sha256(checkpoint_path):
            errors.append("post-resume checkpoint hash does not match pagination.checkpoint")

    tasks = manifest.get("tasks") if isinstance(manifest.get("tasks"), list) else []
    if not tasks:
        errors.append("manifest.tasks must contain bounded task evidence")
    task_states = []
    for task in tasks:
        if not isinstance(task, dict):
            errors.append("manifest.tasks contains a non-object task")
            continue
        state = task.get("status")
        task_states.append(state)
        if state in FATAL_TASK_STATES:
            errors.append(f"fatal collector task state: {state}")
    if any(state in {"empty_unverified", "empty_response_acquired"} for state in task_states):
        warnings.append("bounded probe contains explicitly unverified empty responses; keep them retryable")
    if any(state in {"partial_pages_pending", "acquired_unverified", "candidate_rows_acquired"} for state in task_states):
        warnings.append("bounded probe is partial/unverified; this is not full-history completion")

    coverage = manifest.get("coverage") if isinstance(manifest.get("coverage"), dict) else {}
    if not isinstance(coverage.get("complete"), bool):
        errors.append("coverage.complete must be an explicit boolean")
    if coverage.get("complete") is not True:
        if not isinstance(coverage.get("limitations"), list) or not coverage.get("limitations"):
            errors.append("incomplete coverage must explain its bounded scope")
        warnings.append("full-history coverage is pending staged acquisition")
    if manifest.get("strict_pit_ready") is not True:
        warnings.append("strict PIT readiness is false; downstream research use remains gated")

    return {
        "dataset_id": expected_id,
        "acceptance_tier": expected_tier,
        "status": "READY" if not errors else "BLOCKED",
        "raw_rows": len(raw_rows),
        "normalized_rows": len(normalized_rows),
        "strict_pit_ready": manifest.get("strict_pit_ready") is True,
        "coverage_complete": coverage.get("complete") is True,
        "pagination_mode": mode,
        "checkpoint_verified": checkpoint_path is not None,
        "errors": errors,
        "warnings": warnings,
    }


def resolve_manifest_path(artifact_root: Path, dataset_id: str) -> Path:
    """Resolve a domain package from the canonical root or a nested per-PR artifact tree."""
    direct = artifact_root / dataset_id / "manifest.json"
    if direct.is_file():
        return direct
    candidates = []
    search_root = artifact_root.parent
    for candidate in search_root.rglob("manifest.json"):
        if candidate.parent.name != dataset_id:
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if payload.get("schema") == "longxing.collector-contract.v2" and payload.get("dataset_id") == dataset_id:
            candidates.append(candidate)
    return candidates[0] if len(candidates) == 1 else direct


def phase_transition(all_ready: bool) -> str:
    """READY unlocks staged acquisition; CONTRACT-v2 is a later data acceptance gate."""
    return "STAGED_HISTORICAL_ACQUISITION" if all_ready else "REPAIR_BLOCKED_COLLECTORS"


def run_suite(artifact_root: Path) -> dict:
    results = [
        validate_domain(resolve_manifest_path(artifact_root, dataset_id), dataset_id, tier)
        for dataset_id, tier in sorted(DATASET_ACCEPTANCE_TIERS.items())
    ]
    counts = {state: sum(row["status"] == state for row in results) for state in ("READY", "BLOCKED", "MISSING")}
    all_ready = counts["READY"] == len(DATASET_ACCEPTANCE_TIERS)
    return {
        "schema": "longxing.unified-33-domain-collector-preflight.v2",
        "registered_domains": len(DATASET_ACCEPTANCE_TIERS),
        "counts": counts,
        "all_ready": all_ready,
        "staged_collection_authorized": all_ready,
        "next_phase": phase_transition(all_ready),
        "full_history_started": False,
        "results": results,
    }


def write_reports(report: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "33-domain-collector-preflight.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 33域采集器预验收报告", "",
        f"- 注册域数：{report['registered_domains']}",
        f"- READY：{report['counts']['READY']}",
        f"- BLOCKED：{report['counts']['BLOCKED']}",
        f"- MISSING：{report['counts']['MISSING']}",
        f"- 采集门禁：{'允许进入分阶段历史采集' if report['staged_collection_authorized'] else '修复阻断采集器'}",
        f"- 下一阶段：{report['next_phase']}", "",
        "| 数据域 | 状态 | Raw/Normalized | 分页 | PIT | 全历史覆盖 | 阻断原因 |",
        "|---|---|---:|---|---|---|---|",
    ]
    for row in report["results"]:
        reason = "；".join(row.get("errors", [])) or "—"
        lines.append(
            f"| {row['dataset_id']} | {row['status']} | {row.get('raw_rows', 0)}/{row.get('normalized_rows', 0)} | "
            f"{row.get('pagination_mode', '—')} | {'是' if row.get('strict_pit_ready') else '否'} | "
            f"{'是' if row.get('coverage_complete') else '否'} | {reason.replace('|', '/')} |"
        )
    lines += ["", "READY只授权进入分阶段历史采集，不代表全历史已采完或严格PIT可用。历史采集完成后，必须由独立CONTRACT-v2统一验收决定PASS/BLOCKED。"]
    (output_dir / "33-domain-collector-preflight.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, default=Path("reports/collector-evidence/collectors"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/33-domain-preflight"))
    args = parser.parse_args()
    report = run_suite(args.artifact_root)
    write_reports(report, args.output_dir)
    print(json.dumps({k: report[k] for k in ("registered_domains", "counts", "all_ready", "staged_collection_authorized", "next_phase")}, ensure_ascii=False, indent=2))
    return 0 if report["all_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
