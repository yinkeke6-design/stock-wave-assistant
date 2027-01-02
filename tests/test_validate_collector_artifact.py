import hashlib
import io
import json
from datetime import datetime

from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, parse_raw_source_timestamp, parse_timestamp
from scripts.validate_collector_artifact import validate as validate_with_github
from scripts.validate_collector_artifact import verify_github_action_run


def validate(path):
    return validate_with_github(path, verify_github_runs=False)


def file_ref(path):
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def write_artifact(root, manifest):
    collector = root / "collector.py"
    collector.write_text("def main():\n    return 0\n", encoding="utf-8")
    manifest["collector_entrypoint"] = file_ref(collector)
    raw = root / "raw.jsonl"
    raw.write_text(json.dumps({"source_record_id": "report-1", "published_at": "2026-10-28T18:00:00+08:00"}) + "\n", encoding="utf-8")
    normalized = root / "normalized.jsonl"
    normalized.write_text(
        json.dumps({
            "id": "row-1",
            "source_record_id": "report-1",
            "report_period": "2026Q3",
            "source_public_at": "2026-10-28T18:00:00+08:00",
            "known_at": "2026-10-28T18:00:00+08:00",
            "captured_at": "2026-12-24T00:00:00+08:00",
            "source_public_at_evidence": {},
            "known_at_evidence": {},
        }) + "\n",
        encoding="utf-8",
    )
    checkpoint = root / "checkpoint.json"
    checkpoint.write_text('{"cursor":"next-page"}', encoding="utf-8")
    raw_line = raw.read_bytes()
    raw_record_hash = hashlib.sha256(raw_line).hexdigest()
    evidence = root / "evidence.json"
    evidence_payload = {
        "source_url": "https://www.sse.com.cn/report",
        "source_record_id": "report-1",
        "raw_record_sha256": raw_record_hash,
        "source_public_at": "2026-10-28T18:00:00+08:00",
        "raw_timestamp_field": "published_at",
        "known_at": "2026-10-28T18:00:00+08:00",
    }
    evidence.write_text(json.dumps(evidence_payload), encoding="utf-8")
    coverage = root / "coverage.json"
    expected_units = root / "expected-units.jsonl"
    observed_units = root / "observed-units.jsonl"
    unit_rows = [
        {"unit_id": "1990:000001", "year": 1990, "entity_id": "000001"},
        {"unit_id": "2026:600000", "year": 2026, "entity_id": "600000"},
    ]
    expected_units.write_text("".join(json.dumps(row) + "\n" for row in unit_rows), encoding="utf-8")
    observed_units.write_text("".join(json.dumps(row) + "\n" for row in unit_rows), encoding="utf-8")
    universe_snapshot = root / "universe-snapshot.json"
    universe_snapshot.write_text(json.dumps({
        "snapshot_schema": "longxing.official-universe-snapshot.v1",
        "source_url": "https://www.sse.com.cn/report",
        "units": unit_rows,
    }), encoding="utf-8")
    coverage.write_text(json.dumps({
        "coverage_schema": "longxing.coverage-reconciliation.v1",
        "method": "cursor",
        "requested_start": "1990-01-01",
        "requested_end": "2026-12-23",
        "expected_units": 2,
        "observed_units": 2,
        "missing_units": 0,
        "expected_units_file": file_ref(expected_units),
        "observed_units_file": file_ref(observed_units),
        "universe_source_snapshot": file_ref(universe_snapshot),
        "source_url": "https://www.sse.com.cn/report",
    }), encoding="utf-8")
    resume_evidence = root / "resume-evidence.json"
    resume_evidence.write_text(json.dumps({
        "resume_schema": "longxing.forced-resume-evidence.v1",
        "run_id": "1003",
        "forced_kill": True,
        "resumed": True,
        "duplicate_primary_keys": 0,
        "pre_kill_checkpoint_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        "post_resume_checkpoint_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
    }), encoding="utf-8")
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row_evidence = {**file_ref(evidence), "source_url": evidence_payload["source_url"], "source_record_id": "report-1"}
    row["source_public_at_evidence"] = row_evidence
    row["known_at_evidence"] = row_evidence
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"] = {"raw": file_ref(raw), "normalized": file_ref(normalized)}
    manifest["pagination"].update({
        "pages_fetched": 2,
        "end_of_stream": True,
    })
    manifest["pagination"]["checkpoint"] = file_ref(checkpoint)
    manifest["coverage"]["evidence"] = [file_ref(coverage)]
    manifest["tests"]["forced_kill_resume_run_id"] = "1003"
    manifest["tests"]["forced_kill_resume_evidence"] = file_ref(resume_evidence)
    for task in manifest.get("tasks", []):
        if isinstance(task, dict):
            task["evidence"] = file_ref(evidence)
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def complete_manifest():
    return {
        "dataset_id": "company_products_technology_patents",
        "acceptance_tier": "T1_CORE_FACTS",
        "run_id": "run-123",
        "collector_entrypoint": "scripts/collect_example.py",
        "created_at": "2026-12-24T00:00:00+08:00",
        "source": {"name": "official-example-api", "version": "v1"},
        "parameters": {"start": "1990-01-01", "end": "2026-12-23"},
        "time_window": {"start": "1990-01-01", "end": "2026-12-23"},
        "tasks": [{"status": "completed"}],
        "counts": {"failed": 0, "empty_unverified": 0, "duplicate_primary_keys": 0},
        "coverage": {
            "complete": True,
            "universe": "all-covered-securities",
            "evidence": ["official universe snapshot and date-range reconciliation"],
        },
        "pagination": {
            "mode": "cursor",
            "resumed": True,
            "resume_verified": True,
        },
        "files": {},
        "primary_key_fields": ["id"],
        "tests": {
            "unit_tests_passed": True,
            "unit_test_run_id": "1001",
            "live_api_passed": True,
            "live_run_id": "1002",
            "forced_kill_resume_passed": True,
        },
        "strict_pit_ready": True,
    }


def test_complete_verified_artifact_passes(tmp_path):
    result = validate(write_artifact(tmp_path, complete_manifest()))
    assert result["status"] == "PASS"
    assert result["errors"] == []
    assert result["raw_file_verified"] is True
    assert result["normalized_file_verified"] is True


def test_empty_unverified_blocks_even_when_coverage_claimed(tmp_path):
    manifest = complete_manifest()
    manifest["tasks"] = [{"status": "empty_unverified"}]
    manifest["counts"]["empty_unverified"] = 1
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("empty_unverified" in item for item in result["errors"])


def test_missing_checkpoint_resume_blocks(tmp_path):
    manifest = complete_manifest()
    manifest["pagination"]["resume_verified"] = False
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("checkpoint resume" in item for item in result["errors"])


def test_missing_raw_normalized_layer_blocks(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["files"].pop("normalized")
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("normalized" in item for item in result["errors"])


def test_missing_pit_or_coverage_blocks(tmp_path):
    manifest = complete_manifest()
    manifest["strict_pit_ready"] = False
    manifest["coverage"]["complete"] = False
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    normalized.write_text('{"id":"row-1","captured_at":"2026-12-24"}\n', encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("strict_pit_ready" in item for item in result["errors"])
    assert any("coverage.complete" in item for item in result["errors"])
    assert any("source_public_at" in item for item in result["errors"])


def test_hash_mismatch_is_blocked(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    (tmp_path / "raw.jsonl").write_text('{"source_id":"tampered"}\n', encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert "raw SHA-256 mismatch" in result["errors"]


def test_path_traversal_is_blocked(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["files"]["raw"]["path"] = "../outside.jsonl"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("raw path must remain inside" in item for item in result["errors"])


def test_forced_kill_is_not_a_universal_acceptance_requirement(tmp_path):
    manifest = complete_manifest()
    manifest["tests"].pop("forced_kill_resume_passed", None)
    manifest["tests"].pop("forced_kill_resume_run_id", None)
    manifest["tests"].pop("forced_kill_resume_evidence", None)
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "PASS", result["errors"]


def test_candidate_rows_acquired_does_not_pass_contract(tmp_path):
    manifest = complete_manifest()
    manifest["tasks"] = [{"status": "candidate_rows_acquired"}]
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("candidate_rows_acquired" in item for item in result["errors"])


def test_acquired_unverified_does_not_pass_contract(tmp_path):
    manifest = complete_manifest()
    manifest["tasks"] = [{"status": "acquired_unverified"}]
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("acquired_unverified" in item for item in result["errors"])


def test_missing_coverage_evidence_file_blocks(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["coverage"]["evidence"] = [{"path": "missing.json", "sha256": "0" * 64}]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("coverage.evidence[0] file missing" in item for item in result["errors"])


def test_task_without_evidence_file_blocks(tmp_path):
    manifest = complete_manifest()
    manifest["tasks"] = [{"status": "completed"}]
    path = write_artifact(tmp_path, manifest)
    manifest["tasks"][0]["evidence"] = None
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("tasks[0].evidence" in item for item in result["errors"])


def test_pit_timestamp_without_provenance_blocks(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row.pop("known_at_evidence")
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("known_at_evidence" in item for item in result["errors"])

def test_pit_provenance_must_bind_to_raw_record(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["source_record_id"] = "fabricated-record"
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("does not match normalized row" in item for item in result["errors"])


def test_pit_provenance_rejects_unhashed_or_non_https_source(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["known_at_evidence"]["source_url"] = "file:///tmp/fake"
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("canonical HTTPS URL" in item for item in result["errors"])


def test_pit_provenance_rejects_evidence_for_different_raw_content(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    evidence = tmp_path / "evidence.json"
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    payload["raw_record_sha256"] = "0" * 64
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    row_path = tmp_path / "normalized.jsonl"
    row = json.loads(row_path.read_text(encoding="utf-8"))
    evidence_ref = {**file_ref(evidence), "source_url": payload["source_url"], "source_record_id": "report-1"}
    row["source_public_at_evidence"] = evidence_ref
    row["known_at_evidence"] = evidence_ref
    row_path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(row_path)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("not cryptographically bound" in item for item in result["errors"])

def test_duplicate_normalized_primary_key_blocks(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    first = json.loads(normalized.read_text(encoding="utf-8"))
    duplicate = dict(first)
    duplicate["source_record_id"] = "report-1"
    normalized.write_text(json.dumps(first) + "\n" + json.dumps(duplicate) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("duplicate normalized primary key" in item for item in result["errors"])


def test_missing_primary_key_contract_blocks(tmp_path):
    manifest = complete_manifest()
    manifest.pop("primary_key_fields")
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("primary_key_fields" in item for item in result["errors"])


def test_nonzero_duplicate_count_blocks(tmp_path):
    manifest = complete_manifest()
    manifest["counts"]["duplicate_primary_keys"] = 1
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("counts.duplicate_primary_keys" in item for item in result["errors"])


def test_reserved_example_source_hostname_is_rejected(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    evidence = tmp_path / "evidence.json"
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    payload["source_url"] = "https://data.example.gov/report"
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    reference = {**file_ref(evidence), "source_url": payload["source_url"], "source_record_id": "report-1"}
    row["source_public_at_evidence"] = reference
    row["known_at_evidence"] = reference
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("reserved/example hostname" in item or "trusted authority allowlist" in item for item in result["errors"])


def test_private_ip_source_url_is_rejected(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    reference = row["known_at_evidence"]
    reference["source_url"] = "https://127.0.0.1/private"
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("private, loopback" in item for item in result["errors"])

def test_untrusted_but_https_domain_is_rejected(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["known_at_evidence"]["source_url"] = "https://sse.com.cn.attacker.example/report"
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("trusted authority allowlist" in item or "reserved/example hostname" in item for item in result["errors"])

def test_inconsistent_pit_time_order_is_rejected(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["known_at"] = "2026-10-27T18:00:00+08:00"
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("known_at precedes source_public_at" in item for item in result["errors"])

def test_evidence_timestamp_mismatch_is_rejected(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    evidence = tmp_path / "evidence.json"
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    payload["known_at"] = "2026-10-29T18:00:00+08:00"
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    reference = {**file_ref(evidence), "source_url": payload["source_url"], "source_record_id": "report-1"}
    row["known_at_evidence"] = reference
    row["source_public_at_evidence"] = reference
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("evidence timestamp" in item for item in result["errors"])


def test_coverage_claim_without_reconciliation_evidence_is_blocked(tmp_path):
    """A generic hashed file cannot stand in for structured C2 reconciliation."""
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["coverage"]["evidence"] = [file_ref(tmp_path / "checkpoint.json")]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("coverage reconciliation evidence" in item for item in result["errors"])


def test_checkpoint_resume_does_not_require_forced_kill_evidence_file(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["tests"].pop("forced_kill_resume_passed", None)
    manifest["tests"].pop("forced_kill_resume_run_id", None)
    manifest["tests"].pop("forced_kill_resume_evidence", None)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "PASS", result["errors"]


def test_coverage_counts_cannot_hide_missing_expected_units(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    observed = tmp_path / "observed-units.jsonl"
    observed.write_text("", encoding="utf-8")
    coverage["observed_units_file"] = file_ref(observed)
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("reconciliation mismatch" in item or "observed_units count" in item for item in result["errors"])


def test_collector_entrypoint_string_without_hashed_source_file_is_blocked(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["collector_entrypoint"] = "scripts/collect_example.py"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("collector_entrypoint" in item for item in result["errors"])


def test_pit_publication_time_must_match_timestamp_in_raw_record(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    raw = tmp_path / "raw.jsonl"
    raw.write_text(json.dumps({
        "source_record_id": "report-1",
        "published_at": "2026-10-27T18:00:00+08:00",
    }) + "\n", encoding="utf-8")
    manifest["files"]["raw"] = file_ref(raw)
    evidence = tmp_path / "evidence.json"
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    payload["raw_timestamp_field"] = "published_at"
    payload["source_public_at"] = "2026-10-28T18:00:00+08:00"
    payload["raw_record_sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row_ref = {**file_ref(evidence), "source_url": payload["source_url"], "source_record_id": "report-1"}
    row["source_public_at_evidence"] = row_ref
    row["known_at_evidence"] = row_ref
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("raw source timestamp" in item for item in result["errors"])


def test_coverage_reconciliation_accepts_source_native_evidence_without_universe_snapshot(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage.pop("universe_source_snapshot", None)
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "PASS", result["errors"]


def test_github_run_verification_rejects_fake_numeric_run_id():
    errors = []
    payload = {
        "id": 999,
        "status": "completed",
        "conclusion": "success",
        "html_url": "https://github.com/owner/repo/actions/runs/1001",
        "repository": {"full_name": "owner/repo"},
        "head_sha": "a" * 40,
    }
    opener = lambda request, timeout: io.BytesIO(json.dumps(payload).encode("utf-8"))
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, opener)
    assert any("different run id" in item for item in errors)


def test_github_run_verification_requires_success_run_from_same_repository():
    errors = []
    payload = {
        "id": 1001,
        "status": "completed",
        "conclusion": "failure",
        "html_url": "https://github.com/other/repo/actions/runs/1001",
        "repository": {"full_name": "other/repo"},
        "head_sha": "a" * 40,
    }
    opener = lambda request, timeout: io.BytesIO(json.dumps(payload).encode("utf-8"))
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, opener)
    assert any("not completed with success" in item for item in errors)
    assert any("different repository" in item for item in errors)
    assert any("URL does not match" in item for item in errors)


def test_strict_validation_blocks_when_github_run_authentication_is_not_available(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    result = validate_with_github(path, verify_github_runs=True, repository=None, token=None)
    assert result["status"] == "BLOCKED"
    assert any("GITHUB_REPOSITORY and GITHUB_TOKEN" in item for item in result["errors"])


def test_github_run_verification_accepts_verified_success_run():
    errors = []
    payload = {
        "id": 1001,
        "status": "completed",
        "conclusion": "success",
        "html_url": "https://github.com/owner/repo/actions/runs/1001",
        "repository": {"full_name": "owner/repo"},
        "head_sha": "a" * 40,
    }
    opener = lambda request, timeout: io.BytesIO(json.dumps(payload).encode("utf-8"))
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, opener)
    assert errors == []



def test_v2_separates_complete_collection_from_unready_strict_pit(tmp_path):
    manifest = complete_manifest()
    manifest["strict_pit_ready"] = False
    path = write_artifact(tmp_path, manifest)

    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["source_public_at"] = "UNKNOWN"
    row["known_at"] = "UNKNOWN"
    row.pop("source_public_at_evidence", None)
    row.pop("known_at_evidence", None)
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["collection_status"] == "PASS", result["collection_errors"]
    assert result["pit_status"] == "NOT_READY"
    assert result["status"] == "PASS"
    assert result["strict_pit_ready"] is False
    assert result["pit_errors"]

def test_t2_accepts_documented_unknown_publication_times_and_partial_coverage(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "universe": "available provider date windows",
        "limitations": ["Provider endpoint has no page/cursor; sampled dates do not prove full history."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest["strict_pit_ready"] = False
    manifest["tasks"][0]["status"] = "skipped_completed"
    manifest["timestamp_limitations"] = [
        "The third-party endpoint does not expose first-publication or known-at timestamps."
    ]
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["source_public_at"] = "UNKNOWN"
    row["known_at"] = "UNKNOWN"
    row["observed_at"] = "2026-12-26T15:00:00+00:00"
    row.pop("source_public_at_evidence", None)
    row.pop("known_at_evidence", None)
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate(path)
    assert result["status"] == "PASS", result["errors"]
    assert result["acceptance_tier"] == "T2_CORPORATE_CONTEXT"
    assert result["strict_pit_ready"] is False
    assert result["coverage_complete"] is False


def test_t2_unknown_timestamps_without_explanation_block(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Sampled windows only; not full history."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest.pop("timestamp_limitations", None)
    path = write_artifact(tmp_path, manifest)
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("timestamp_limitations" in item for item in result["errors"])


def test_registry_prevents_weakening_a_core_domain(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "announcement_fulltext_pdf_archive"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    path = write_artifact(tmp_path, manifest)
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("is assigned T1_CORE_FACTS" in item for item in result["errors"])


def test_t3_auxiliary_feed_does_not_require_strict_pit_or_kill_resume(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "market_daily_breadth_turnover_sentiment_history"
    manifest["acceptance_tier"] = "T3_MARKET_AUXILIARY"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Derived daily indicators are bounded by available input history."],
    }
    manifest["tests"].pop("forced_kill_resume_passed")
    path = write_artifact(tmp_path, manifest)
    manifest.pop("pagination")
    manifest["tests"].pop("forced_kill_resume_run_id", None)
    manifest["tests"].pop("forced_kill_resume_evidence", None)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "PASS", result["errors"]
    assert result["acceptance_tier"] == "T3_MARKET_AUXILIARY"


def test_acceptance_registry_covers_exactly_33_domains():
    assert len(DATASET_ACCEPTANCE_TIERS) == 33
    assert set(DATASET_ACCEPTANCE_TIERS.values()) == {
        "T1_CORE_FACTS", "T2_CORPORATE_CONTEXT", "T3_MARKET_AUXILIARY"
    }


def test_unknown_dataset_id_is_blocked_even_if_manifest_selects_t3(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "unregistered_dataset"
    manifest["acceptance_tier"] = "T3_MARKET_AUXILIARY"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Unregistered test dataset."],
    }
    manifest["tests"].pop("forced_kill_resume_passed", None)
    manifest["tests"].pop("forced_kill_resume_run_id", None)
    path = write_artifact(tmp_path, manifest)
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("not registered in the fixed 33-domain" in item for item in result["errors"])


def test_t2_all_acquired_empty_responses_can_produce_empty_normalized_file(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Provider returned parseable empty payloads; zero-event meaning is not independently verified."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest["tasks"] = [{"status": "empty_response_acquired"}]
    manifest["timestamp_limitations"] = ["Provider does not expose first-publication or known-at timestamps."]
    path = write_artifact(tmp_path, manifest)

    raw = tmp_path / "raw.jsonl"
    normalized = tmp_path / "normalized.jsonl"
    raw.write_text("", encoding="utf-8")
    normalized.write_text("", encoding="utf-8")
    manifest["files"]["raw"] = file_ref(raw)
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate(path)
    assert result["status"] == "PASS", result["errors"]
    assert result["normalized_file_verified"] is True
    assert result["coverage_complete"] is False


def test_t2_empty_normalized_file_with_unverified_task_remains_blocked(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Some provider responses could not be verified."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest["tasks"] = [{"status": "empty_unverified"}]
    manifest["counts"]["empty_unverified"] = 1
    manifest["timestamp_limitations"] = ["Provider does not expose first-publication or known-at timestamps."]
    path = write_artifact(tmp_path, manifest)

    raw = tmp_path / "raw.jsonl"
    normalized = tmp_path / "normalized.jsonl"
    raw.write_text("", encoding="utf-8")
    normalized.write_text("", encoding="utf-8")
    manifest["files"]["raw"] = file_ref(raw)
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("empty-response tasks" in item for item in result["errors"])


def test_t2_captured_at_must_be_valid_even_when_observed_at_is_valid(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Sampled windows only; not full history."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest["tasks"][0]["status"] = "skipped_completed"
    manifest["timestamp_limitations"] = ["Provider does not expose first-publication or known-at timestamps."]
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["source_public_at"] = "UNKNOWN"
    row["known_at"] = "UNKNOWN"
    row["observed_at"] = "2026-12-26T15:00:00+00:00"
    row["captured_at"] = "UNKNOWN"
    row.pop("source_public_at_evidence", None)
    row.pop("known_at_evidence", None)
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("requires timezone-aware captured_at" in item for item in result["errors"])


def test_t2_rejects_malformed_non_unknown_publication_timestamp(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "limitations": ["Sampled provider windows only."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest["tasks"][0]["status"] = "skipped_completed"
    manifest["timestamp_limitations"] = ["Source publication and system-known timestamps are not guaranteed."]
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["source_public_at"] = "published sometime in 2026"
    row["known_at"] = "UNKNOWN"
    row["observed_at"] = "2026-12-26T15:00:00+00:00"
    row.pop("source_public_at_evidence", None)
    row.pop("known_at_evidence", None)
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("must be UNKNOWN or a timezone-aware ISO-8601" in item for item in result["errors"])


def test_contract_v2_keeps_t2_source_timestamp_policy_without_fabricated_strict_pit(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["timestamp_limitations"] = [
        "Use publication timestamps already supplied by the source; retain UNKNOWN only when the source has no such field."
    ]
    result = validate_with_github(
        write_artifact(tmp_path, manifest),
        verify_github_runs=False,
        contract_version="v2",
    )
    assert result["contract_version"] == "v2"
    assert result["status"] == "PASS", result["errors"]
    assert result["collection_status"] == "PASS"
    assert result["pit_status"] == "LIMITED"
    assert result["strict_pit_ready"] is False


def test_contract_v2_accepts_date_window_pagination_for_t2(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["pagination"]["mode"] = "date_window"
    manifest["timestamp_limitations"] = ["This provider does not supply original first-publication timestamps."]
    manifest["strict_pit_ready"] = False
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["method"] = "date_window"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]


def test_contract_v2_accepts_reconciled_date_window_for_t1(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "announcement_fulltext_pdf_archive"
    manifest["acceptance_tier"] = "T1_CORE_FACTS"
    manifest["pagination"]["mode"] = "date_window"
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["method"] = "date_window"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]
    assert result["pit_status"] == "STRICT_READY"


def test_contract_v2_accepts_snapshot_pagination_for_t3(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "block_trade_history"
    manifest["acceptance_tier"] = "T3_MARKET_AUXILIARY"
    manifest["pagination"]["mode"] = "snapshot"
    manifest["strict_pit_ready"] = False
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["method"] = "snapshot"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]
    assert result["collection_status"] == "PASS"
    assert result["pit_status"] == "NOT_APPLICABLE"


def test_raw_unix_epoch_milliseconds_are_verified_without_losing_precision():
    source_time = "2026-10-28T18:00:00+08:00"
    epoch_ms = int(datetime.fromisoformat(source_time).timestamp() * 1000)
    expected = parse_timestamp(source_time)
    assert parse_raw_source_timestamp(epoch_ms) == expected
    assert parse_raw_source_timestamp(str(epoch_ms)) == expected
    assert parse_raw_source_timestamp(1234567890) is None

def test_contract_v2_accepts_durable_task_pagination_for_t3(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "market_daily_breadth_turnover_sentiment_history"
    manifest["acceptance_tier"] = "T3_MARKET_AUXILIARY"
    manifest["pagination"]["mode"] = "per-date-per-feed durable checkpoint"
    manifest["pagination"].pop("pages_fetched", None)
    manifest["strict_pit_ready"] = False
    manifest["tasks"] = [{"task_id": "date-feed-1", "status": "acquired"}]
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["method"] = "per-date-per-feed durable checkpoint"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]


def test_contract_v2_accepts_source_appropriate_durable_units_for_t1(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "announcement_fulltext_pdf_archive"
    manifest["acceptance_tier"] = "T1_CORE_FACTS"
    manifest["pagination"]["mode"] = "per-security-per-quarter durable checkpoint"
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["method"] = manifest["pagination"]["mode"]
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]


def test_contract_v2_accepts_single_page_cursor_and_source_reconciliation_without_universe_snapshot(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["pagination"]["pages_fetched"] = 1
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage.pop("universe_source_snapshot", None)
    coverage.pop("expected_units_file", None)
    coverage.pop("observed_units_file", None)
    coverage["expected_units"] = 1
    coverage["observed_units"] = 1
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]

def test_t2_coverage_evidence_accepts_trusted_market_data_provider_host(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["timestamp_limitations"] = ["Provider does not expose original first-public timestamps."]
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["source_url"] = "https://datacenter.eastmoney.com/api/data"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    snapshot_path = tmp_path / "universe-snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["source_url"] = coverage["source_url"]
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    coverage["universe_source_snapshot"] = file_ref(snapshot_path)
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "PASS", result["errors"]


def test_t1_coverage_evidence_rejects_third_party_market_provider_host(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["source_url"] = "https://datacenter.eastmoney.com/api/data"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    snapshot_path = tmp_path / "universe-snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["source_url"] = coverage["source_url"]
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    coverage["universe_source_snapshot"] = file_ref(snapshot_path)
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "BLOCKED"
    assert any("not allowlisted for acceptance tier T1_CORE_FACTS" in item for item in result["errors"])



def test_contract_v2_rejects_unreconciled_complete_t2_coverage(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["timestamp_limitations"] = ["Source publication timestamps are not always exposed."]
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage["observed_units"] = coverage["expected_units"] + 1
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["status"] == "BLOCKED"
    assert any("observed_units does not reconcile" in item for item in result["errors"])


def test_contract_v2_rejects_partial_t2_history_even_with_documented_limitations(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "universe": "available provider date windows",
        "limitations": ["Sampled dates do not prove full history."],
    }
    manifest["pagination"]["mode"] = "date_window"
    manifest["timestamp_limitations"] = ["Provider does not expose first-publication timestamps."]
    result = validate_with_github(
        write_artifact(tmp_path, manifest),
        verify_github_runs=False,
        contract_version="v2",
    )
    assert result["status"] == "BLOCKED"
    assert any("request_execution_complete" in item for item in result["errors"])


def test_contract_v2_accepts_complete_date_request_execution_without_event_or_pit_claim(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "historical_suspension_resumption"
    manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
    manifest["strict_pit_ready"] = False
    manifest["timestamp_limitations"] = ["Provider does not expose first-publication timestamps."]
    manifest["coverage"] = {
        "complete": False,
        "request_execution_complete": True,
        "calendar_dates_enumerated": 8793,
        "date_requests_completed": 8793,
        "event_coverage_verified": False,
        "limitations": ["Provider empty responses do not prove zero events."],
    }
    manifest["pagination"]["mode"] = "date_window"
    result = validate_with_github(
        write_artifact(tmp_path, manifest),
        verify_github_runs=False,
        contract_version="v2",
    )
    assert result["collection_status"] == "PASS", result["collection_errors"]
    assert result["request_execution_complete"] is True
    assert result["coverage_complete"] is False
    assert result["pit_status"] == "LIMITED"
    assert result["status"] == "PASS"


def test_contract_v2_rejects_partial_t3_history(tmp_path):
    manifest = complete_manifest()
    manifest["dataset_id"] = "market_daily_breadth_turnover_sentiment_history"
    manifest["acceptance_tier"] = "T3_MARKET_AUXILIARY"
    manifest["strict_pit_ready"] = False
    manifest["coverage"] = {
        "complete": False,
        "universe": "available daily observations",
        "limitations": ["Bounded sample only."],
    }
    manifest["pagination"]["mode"] = "date_window"
    result = validate_with_github(
        write_artifact(tmp_path, manifest),
        verify_github_runs=False,
        contract_version="v2",
    )
    assert result["status"] == "BLOCKED"
    assert any("requires reconciled full-history coverage for every domain" in item for item in result["errors"])


def test_pit_provenance_accepts_compact_reference_when_hashed_payload_binds_source(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    for field in ("source_public_at_evidence", "known_at_evidence"):
        reference = row[field]
        row[field] = {"path": reference["path"], "sha256": reference["sha256"]}
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "PASS", result["errors"]


def test_pit_provenance_still_rejects_payload_source_record_mismatch(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    evidence = tmp_path / "evidence.json"
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    payload["source_record_id"] = "other-record"
    evidence.write_text(json.dumps(payload), encoding="utf-8")
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row["source_public_at_evidence"] = {"path": "evidence.json", "sha256": file_ref(evidence)["sha256"]}
    row["known_at_evidence"] = {"path": "evidence.json", "sha256": file_ref(evidence)["sha256"]}
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("does not match normalized row" in item for item in result["errors"])


def test_source_native_timestamps_do_not_require_per_row_evidence_files_for_collection(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    normalized = tmp_path / "normalized.jsonl"
    row = json.loads(normalized.read_text(encoding="utf-8"))
    row.pop("source_public_at_evidence", None)
    row.pop("known_at_evidence", None)
    normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest["files"]["normalized"] = file_ref(normalized)
    manifest["strict_pit_ready"] = False
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["collection_status"] == "PASS", result["collection_errors"]
    assert result["pit_status"] == "NOT_READY"
    assert any("row-level" in item for item in result["pit_errors"])


def test_source_completion_signal_can_replace_unavailable_provider_totals(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    coverage = tmp_path / "coverage.json"
    payload = json.loads(coverage.read_text(encoding="utf-8"))
    payload.pop("expected_units")
    payload.pop("observed_units")
    payload.pop("missing_units")
    payload.pop("expected_units_file")
    payload.pop("observed_units_file")
    payload["completion_signal"] = {"type": "cursor_exhausted", "confirmed": True}
    coverage.write_text(json.dumps(payload), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage)]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_with_github(path, verify_github_runs=False, contract_version="v2")
    assert result["collection_status"] == "PASS", result["collection_errors"]
