import hashlib
import json
from pathlib import Path
from scripts.normalize_coverage_evidence import normalize_coverage_evidence


def _write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_coverage_references_are_bound_to_real_files_and_hashes(tmp_path):
    root = tmp_path / "collectors"
    domain = root / "example_domain"
    _write(domain / "expected.jsonl", '{"unit_id":"u1","year":2026,"entity_id":"issuer-1"}\n')
    _write(domain / "observed.jsonl", '{"unit_id":"u1","year":2026,"entity_id":"issuer-1"}\n')
    _write(domain / "universe.json", json.dumps({
        "snapshot_schema": "longxing.official-universe-snapshot.v1",
        "source_url": "https://example.com/universe",
        "units": [{"unit_id": "u1", "year": 2026, "entity_id": "issuer-1"}],
    }))
    evidence = {
        "coverage_schema": "longxing.coverage-reconciliation.v1",
        "method": "cursor", "requested_start": "2026-01-01", "requested_end": "2026-12-31",
        "expected_units": 1, "observed_units": 1, "missing_units": 0,
        "expected_units_file": "expected.jsonl", "observed_units_file": "observed.jsonl",
        "universe_source_snapshot": "universe.json", "source_url": "https://example.com/universe",
    }
    _write(domain / "coverage-evidence.json", json.dumps(evidence))
    digest = hashlib.sha256((domain / "coverage-evidence.json").read_bytes()).hexdigest()
    _write(domain / "manifest.json", json.dumps({
        "dataset_id": "example_domain",
        "coverage": {"complete": False, "limitations": ["bounded only"],
                     "evidence": [{"path": "coverage-evidence.json", "sha256": digest}]},
    }))
    result = normalize_coverage_evidence(root)
    normalized = json.loads((domain / "coverage-evidence.json").read_text(encoding="utf-8"))
    for field, filename in (("expected_units_file", "expected.jsonl"),
                            ("observed_units_file", "observed.jsonl"),
                            ("universe_source_snapshot", "universe.json")):
        assert normalized[field] == {
            "path": filename,
            "sha256": hashlib.sha256((domain / filename).read_bytes()).hexdigest(),
        }
    manifest = json.loads((domain / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["coverage"]["complete"] is False
    assert manifest["coverage"]["evidence"][0]["sha256"] == hashlib.sha256(
        (domain / "coverage-evidence.json").read_bytes()
    ).hexdigest()
    assert result["updated_manifests"] == 1
    assert result["updated_evidence_files"] == 1


def test_missing_coverage_file_is_not_fabricated_or_marked_complete(tmp_path):
    root = tmp_path / "collectors"
    domain = root / "example_domain"
    domain.mkdir(parents=True)
    evidence = {"coverage_schema": "longxing.coverage-reconciliation.v1",
                "expected_units_file": "not-present.jsonl"}
    (domain / "coverage-evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    digest = hashlib.sha256((domain / "coverage-evidence.json").read_bytes()).hexdigest()
    (domain / "manifest.json").write_text(json.dumps({
        "dataset_id": "example_domain",
        "coverage": {"complete": False, "limitations": ["missing"],
                     "evidence": [{"path": "coverage-evidence.json", "sha256": digest}]},
    }), encoding="utf-8")
    result = normalize_coverage_evidence(root)
    normalized = json.loads((domain / "coverage-evidence.json").read_text(encoding="utf-8"))
    assert normalized["expected_units_file"] == "not-present.jsonl"
    assert result["updated_manifests"] == 0
    assert result["skipped_references"]


def test_smoke_result_manifest_hash_is_refreshed_after_normalization(tmp_path):
    root = tmp_path / "collectors"
    domain = root / "example_domain"
    _write(domain / "expected.jsonl", '{"unit_id":"u1","year":2026,"entity_id":"issuer-1"}\\n')
    _write(domain / "observed.jsonl", '{"unit_id":"u1","year":2026,"entity_id":"issuer-1"}\\n')
    _write(domain / "universe.json", json.dumps({
        "snapshot_schema": "longxing.official-universe-snapshot.v1",
        "source_url": "https://example.com/universe",
        "units": [{"unit_id": "u1", "year": 2026, "entity_id": "issuer-1"}],
    }))
    evidence = {
        "coverage_schema": "longxing.coverage-reconciliation.v1",
        "method": "cursor", "requested_start": "2026-01-01", "requested_end": "2026-12-31",
        "expected_units": 1, "observed_units": 1, "missing_units": 0,
        "expected_units_file": "expected.jsonl", "observed_units_file": "observed.jsonl",
        "universe_source_snapshot": "universe.json", "source_url": "https://example.com/universe",
    }
    _write(domain / "coverage-evidence.json", json.dumps(evidence))
    evidence_hash = hashlib.sha256((domain / "coverage-evidence.json").read_bytes()).hexdigest()
    _write(domain / "manifest.json", json.dumps({
        "dataset_id": "example_domain",
        "coverage": {"complete": False, "limitations": ["bounded only"],
                     "evidence": [{"path": "coverage-evidence.json", "sha256": evidence_hash}]},
    }))
    smoke_root = tmp_path / "smoke" / "pr1"
    _write(smoke_root / "smoke-result.json", json.dumps({
        "contract_artifact": {"dataset_id": "example_domain", "manifest_sha256": "stale"},
    }))
    normalize_coverage_evidence(root, tmp_path / "smoke")
    result = json.loads((smoke_root / "smoke-result.json").read_text(encoding="utf-8"))
    expected_hash = hashlib.sha256((domain / "manifest.json").read_bytes()).hexdigest()
    assert result["contract_artifact"]["manifest_sha256"] == expected_hash


def test_stale_coverage_evidence_hash_is_not_silently_rewritten(tmp_path):
    root = tmp_path / "collectors"
    domain = root / "example_domain"
    _write(domain / "expected.jsonl", '{"unit_id":"u1","year":2026,"entity_id":"issuer-1"}\\n')
    evidence = {
        "coverage_schema": "longxing.coverage-reconciliation.v1",
        "expected_units_file": "expected.jsonl",
    }
    _write(domain / "coverage-evidence.json", json.dumps(evidence))
    _write(domain / "manifest.json", json.dumps({
        "dataset_id": "example_domain",
        "coverage": {"complete": False, "limitations": ["bounded only"],
                     "evidence": [{"path": "coverage-evidence.json", "sha256": "stale"}]},
    }))
    before = (domain / "coverage-evidence.json").read_bytes()
    result = normalize_coverage_evidence(root)
    after = (domain / "coverage-evidence.json").read_bytes()
    assert after == before
    assert result["updated_evidence_files"] == 0
    assert result["skipped_references"]
