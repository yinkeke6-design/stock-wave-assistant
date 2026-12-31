import hashlib
import io
import json

from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS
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
        "collector_commit_sha": "a" * 40,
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


def test_missing_live_kill_resume_evidence_blocks(tmp_path):
    manifest = complete_manifest()
    manifest["tests"]["forced_kill_resume_passed"] = False
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("forced_kill_resume_passed" in item for item in result["errors"])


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


def test_forced_resume_boolean_without_evidence_file_is_blocked(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    manifest["tests"].pop("forced_kill_resume_evidence", None)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("forced_kill_resume_evidence" in item for item in result["errors"])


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


def test_coverage_reconciliation_requires_hashed_authoritative_universe_snapshot(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    coverage_path = tmp_path / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    coverage.pop("universe_source_snapshot", None)
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    manifest["coverage"]["evidence"] = [file_ref(coverage_path)]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("universe_source_snapshot" in item for item in result["errors"])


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
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, "a" * 40, opener)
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
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, "a" * 40, opener)
    assert any("not completed with success" in item for item in errors)
    assert any("different repository" in item for item in errors)
    assert any("URL does not match" in item for item in errors)


def test_strict_validation_blocks_when_github_run_authentication_is_not_available(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    result = validate_with_github(path, verify_github_runs=True, repository=None, token=None)
    assert result["status"] == "BLOCKED"
    assert any("GITHUB_REPOSITORY and GITHUB_TOKEN" in item for item in result["errors"])


def test_github_run_verification_rejects_success_from_different_commit():
    errors = []
    payload = {
        "id": 1001,
        "status": "completed",
        "conclusion": "success",
        "html_url": "https://github.com/owner/repo/actions/runs/1001",
        "repository": {"full_name": "owner/repo"},
        "head_sha": "b" * 40,
    }
    opener = lambda request, timeout: io.BytesIO(json.dumps(payload).encode("utf-8"))
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, "a" * 40, opener)
    assert any("head_sha does not match collector_commit_sha" in item for item in errors)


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
    verify_github_action_run("1001", "owner/repo", "token", "unit_test", errors, "a" * 40, opener)
    assert errors == []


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


def test_fixed_registry_has_exact_contract_v2_tier_counts():
    """Prevent tier drift from re-imposing T1-only requirements on all 33 domains."""
    from collections import Counter

    assert len(DATASET_ACCEPTANCE_TIERS) == 33
    assert Counter(DATASET_ACCEPTANCE_TIERS.values()) == {
        "T1_CORE_FACTS": 12,
        "T2_CORPORATE_CONTEXT": 15,
        "T3_MARKET_AUXILIARY": 6,
    }
    assert set(DATASET_ACCEPTANCE_TIERS.values()) == {
        "T1_CORE_FACTS",
        "T2_CORPORATE_CONTEXT",
        "T3_MARKET_AUXILIARY",
    }


def test_fixed_registry_rejects_duplicate_or_unregistered_domain_drift():
    """All registered dataset IDs must be unique, non-empty stable identifiers."""
    dataset_ids = list(DATASET_ACCEPTANCE_TIERS)
    assert len(dataset_ids) == len(set(dataset_ids))
    assert all(isinstance(dataset_id, str) and dataset_id.strip() for dataset_id in dataset_ids)


def test_every_registered_t2_domain_accepts_declared_limited_coverage(tmp_path):
    """The 15 T2 domains share the same bounded-coverage contract without T1 PIT."""
    t2_domains = sorted(
        dataset_id for dataset_id, tier in DATASET_ACCEPTANCE_TIERS.items()
        if tier == "T2_CORPORATE_CONTEXT"
    )
    assert len(t2_domains) == 15
    for dataset_id in t2_domains:
        case_dir = tmp_path / dataset_id
        case_dir.mkdir()
        manifest = complete_manifest()
        manifest["dataset_id"] = dataset_id
        manifest["acceptance_tier"] = "T2_CORPORATE_CONTEXT"
        manifest["strict_pit_ready"] = False
        manifest["coverage"] = {
            "complete": False,
            "limitations": ["Bounded provider history; not asserted as full history."],
        }
        manifest["pagination"]["mode"] = "date_window"
        manifest["timestamp_limitations"] = [
            "Provider does not guarantee first-publication or system-known timestamps."
        ]
        path = write_artifact(case_dir, manifest)
        normalized = case_dir / "normalized.jsonl"
        row = json.loads(normalized.read_text(encoding="utf-8"))
        row["source_public_at"] = "UNKNOWN"
        row["known_at"] = "UNKNOWN"
        row.pop("source_public_at_evidence", None)
        row.pop("known_at_evidence", None)
        normalized.write_text(json.dumps(row) + "\n", encoding="utf-8")
        manifest["files"]["normalized"] = file_ref(normalized)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        result = validate(path)
        assert result["status"] == "PASS", f"{dataset_id}: {result['errors']}"


def test_every_registered_t3_domain_accepts_lightweight_feed_contract(tmp_path):
    """All six T3 domains must not inherit T1/T2 full-history or kill-resume gates."""
    t3_domains = sorted(
        dataset_id for dataset_id, tier in DATASET_ACCEPTANCE_TIERS.items()
        if tier == "T3_MARKET_AUXILIARY"
    )
    assert len(t3_domains) == 6
    for dataset_id in t3_domains:
        case_dir = tmp_path / dataset_id
        case_dir.mkdir()
        manifest = complete_manifest()
        manifest["dataset_id"] = dataset_id
        manifest["acceptance_tier"] = "T3_MARKET_AUXILIARY"
        manifest["strict_pit_ready"] = False
        manifest["coverage"] = {
            "complete": False,
            "limitations": ["Available provider update window only; not full history."],
        }
        manifest["tests"].pop("forced_kill_resume_passed")
        manifest["tests"].pop("forced_kill_resume_run_id", None)
        manifest["tests"].pop("forced_kill_resume_evidence", None)
        path = write_artifact(case_dir, manifest)
        manifest.pop("pagination")
        path.write_text(json.dumps(manifest), encoding="utf-8")
        result = validate(path)
        assert result["status"] == "PASS", f"{dataset_id}: {result['errors']}"


def test_github_run_verification_accepts_current_in_progress_run_only():
    errors = []
    payload = {
        "id": 1001,
        "status": "in_progress",
        "conclusion": None,
        "html_url": "https://github.com/owner/repo/actions/runs/1001",
        "repository": {"full_name": "owner/repo"},
        "head_sha": "a" * 40,
    }
    opener = lambda request, timeout: io.BytesIO(json.dumps(payload).encode("utf-8"))
    verify_github_action_run(
        "1001", "owner/repo", "token", "unit_test", errors, "a" * 40,
        opener, current_run_id="1001",
    )
    assert errors == []


def test_github_run_verification_rejects_other_in_progress_run():
    errors = []
    payload = {
        "id": 1001,
        "status": "in_progress",
        "conclusion": None,
        "html_url": "https://github.com/owner/repo/actions/runs/1001",
        "repository": {"full_name": "owner/repo"},
        "head_sha": "a" * 40,
    }
    opener = lambda request, timeout: io.BytesIO(json.dumps(payload).encode("utf-8"))
    verify_github_action_run(
        "1001", "owner/repo", "token", "unit_test", errors, "a" * 40,
        opener, current_run_id="2002",
    )
    assert any("neither completed-success nor the current in-progress run" in item for item in errors)
