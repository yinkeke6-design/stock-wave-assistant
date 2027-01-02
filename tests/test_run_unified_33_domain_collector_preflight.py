import hashlib
import json
from pathlib import Path

from scripts.run_unified_33_domain_collector_preflight import validate_domain


def _write(path: Path, content: str) -> dict:
    path.write_text(content, encoding="utf-8")
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _artifact(tmp_path: Path) -> Path:
    root = tmp_path / "sample_domain"
    root.mkdir()
    entry = _write(root / "collector.py", "print('collector')\n")
    raw_row = {"dataset_id": "sample_domain", "source_record_id": "row-1", "source_record": {"date": "2026-12-23"}}
    normalized_row = {
        "dataset_id": "sample_domain", "source_record_id": "row-1", "report_period": None,
        "source_public_at": "UNKNOWN", "known_at": "UNKNOWN", "captured_at": "2026-12-30T00:00:00+00:00",
    }
    raw = _write(root / "raw.jsonl", json.dumps(raw_row) + "\n")
    normalized = _write(root / "normalized.jsonl", json.dumps(normalized_row) + "\n")
    checkpoint = _write(root / "checkpoint.json", json.dumps({"completed": ["task-1"]}) + "\n")
    manifest = {
        "dataset_id": "sample_domain", "acceptance_tier": "T2_CORPORATE_CONTEXT",
        "collector_entrypoint": entry, "files": {"raw": raw, "normalized": normalized},
        "pagination": {"mode": "date_window", "pages_fetched": 1, "resumed": True,
                       "resume_verified": True, "checkpoint": checkpoint},
        "tests": {"unit_tests_passed": True, "live_api_passed": True},
        "tasks": [{"task_id": "task-1", "status": "acquired", "row_count": 1}],
        "coverage": {"complete": False, "universe": "bounded test scope",
                     "limitations": ["bounded sample only"]},
        "timestamp_limitations": ["Source does not provide historical first-known-at time."],
        "strict_pit_ready": False,
    }
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_preflight_accepts_bounded_collector_ready_but_not_full_history(tmp_path):
    result = validate_domain(_artifact(tmp_path), "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "READY", result["errors"]
    assert result["coverage_complete"] is False
    assert result["strict_pit_ready"] is False
    assert result["warnings"]


def test_preflight_accepts_explicit_unknown_without_requiring_time_archaeology(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    manifest.pop("timestamp_limitations")
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "READY", result["errors"]
    assert any("source_public_at unavailable/UNKNOWN for 1/1 bounded rows" in warning for warning in result["warnings"])
    assert any("known_at unavailable/UNKNOWN for 1/1 bounded rows" in warning for warning in result["warnings"])
    assert result["strict_pit_ready"] is False


def test_preflight_does_not_block_collection_when_source_pit_times_are_absent(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    normalized_path = path.parent / "normalized.jsonl"
    row = json.loads(normalized_path.read_text())
    row.pop("source_public_at")
    row.pop("known_at")
    normalized_path.write_text(json.dumps(row) + "\n")
    manifest["files"]["normalized"]["sha256"] = hashlib.sha256(normalized_path.read_bytes()).hexdigest()
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "READY", result["errors"]
    assert any("source_public_at unavailable/UNKNOWN" in warning for warning in result["warnings"])
    assert any("known_at unavailable/UNKNOWN" in warning for warning in result["warnings"])
    assert result["strict_pit_ready"] is False


def test_preflight_blocks_unverified_checkpoint_resume(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["pagination"]["resume_verified"] = False
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "BLOCKED"
    assert any("resume_verified" in error for error in result["errors"])


def test_preflight_blocks_raw_normalized_identity_mismatch(tmp_path):
    path = _artifact(tmp_path)
    root = path.parent
    raw = root / "raw.jsonl"
    row = json.loads(raw.read_text())
    row["source_record_id"] = "different-row"
    raw.write_text(json.dumps(row) + "\n")
    manifest = json.loads(path.read_text())
    manifest["files"]["raw"]["sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "BLOCKED"
    assert any("source_record_id sets do not match" in error for error in result["errors"])


def test_preflight_accepts_durable_per_date_feed_checkpoint_without_http_page_count(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["pagination"]["mode"] = "per-date-per-feed durable checkpoint"
    manifest["pagination"].pop("pages_fetched")
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "READY", result["errors"]
    assert result["pagination_mode"] == "per-date-per-feed durable checkpoint"


def test_preflight_rejects_arbitrary_pagination_description(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["pagination"]["mode"] = "some vague pagination approach"
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "BLOCKED"
    assert any("pagination.mode unsupported" in error for error in result["errors"])


def test_preflight_accepts_complete_coverage_without_artificial_limitations(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["coverage"] = {"complete": True, "universe": "reconciled full provider universe"}
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "READY", result["errors"]
    assert result["coverage_complete"] is True


def test_resolve_manifest_path_finds_contract_package_nested_by_pull_request(tmp_path):
    from scripts.run_unified_33_domain_collector_preflight import resolve_manifest_path
    artifact_root = tmp_path / "reports" / "bounded-smoke" / "collectors"
    nested = artifact_root.parent / "by-pr" / "33-domain-bounded-source-smoke-pr149" / "collectors" / "sample_domain"
    nested.mkdir(parents=True)
    manifest = nested / "manifest.json"
    manifest.write_text(json.dumps({
        "schema": "longxing.collector-contract.v2",
        "dataset_id": "sample_domain",
    }), encoding="utf-8")
    assert resolve_manifest_path(artifact_root, "sample_domain") == manifest


def test_resolve_manifest_path_does_not_select_ambiguous_nested_packages(tmp_path):
    from scripts.run_unified_33_domain_collector_preflight import resolve_manifest_path
    artifact_root = tmp_path / "reports" / "bounded-smoke" / "collectors"
    for pr in (149, 150):
        nested = artifact_root.parent / "by-pr" / f"33-domain-bounded-source-smoke-pr{pr}" / "collectors" / "sample_domain"
        nested.mkdir(parents=True)
        (nested / "manifest.json").write_text(json.dumps({
            "schema": "longxing.collector-contract.v2",
            "dataset_id": "sample_domain",
        }), encoding="utf-8")
    assert resolve_manifest_path(artifact_root, "sample_domain") == artifact_root / "sample_domain" / "manifest.json"



def test_all_ready_unlocks_staged_history_without_claiming_contract_pass():
    from scripts.run_unified_33_domain_collector_preflight import phase_transition

    assert phase_transition(True) == "STAGED_HISTORICAL_ACQUISITION"


def test_any_blocked_collector_keeps_staged_history_locked():
    from scripts.run_unified_33_domain_collector_preflight import phase_transition

    assert phase_transition(False) == "REPAIR_BLOCKED_COLLECTORS"


def test_staged_history_phase_is_not_contract_acceptance():
    from scripts.run_unified_33_domain_collector_preflight import phase_transition

    phase = phase_transition(True)
    assert phase == "STAGED_HISTORICAL_ACQUISITION"
    assert phase != "CONTRACT_V2_PASS"


def test_preflight_does_not_require_artificial_forced_process_kill(tmp_path):
    path = _artifact(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["tests"].pop("forced_kill_resume_passed", None)
    manifest["tests"].pop("forced_kill_resume_evidence", None)
    path.write_text(json.dumps(manifest))
    result = validate_domain(path, "sample_domain", "T2_CORPORATE_CONTEXT")
    assert result["status"] == "READY", result["errors"]
