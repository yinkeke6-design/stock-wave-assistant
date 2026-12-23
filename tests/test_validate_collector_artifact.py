import hashlib
import json

from scripts.validate_collector_artifact import validate


def write_artifact(root, manifest):
    data = root / "rows.jsonl"
    data.write_text('{"id":1}\n', encoding="utf-8")
    manifest["data_file"] = "rows.jsonl"
    manifest["data_sha256"] = hashlib.sha256(data.read_bytes()).hexdigest()
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def complete_manifest():
    return {
        "dataset_id": "example_domain",
        "tasks": [{"status": "completed"}],
        "counts": {"failed": 0, "empty_unverified": 0},
        "coverage_complete": True,
        "strict_pit_ready": True,
    }


def test_complete_verified_artifact_passes(tmp_path):
    result = validate(write_artifact(tmp_path, complete_manifest()))
    assert result["status"] == "PASS"
    assert result["errors"] == []


def test_empty_unverified_blocks_even_when_coverage_claimed(tmp_path):
    manifest = complete_manifest()
    manifest["tasks"] = [{"status": "empty_unverified"}]
    manifest["counts"]["empty_unverified"] = 1
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("empty_unverified" in item for item in result["errors"])


def test_missing_pit_and_coverage_are_blocked(tmp_path):
    manifest = complete_manifest()
    manifest["strict_pit_ready"] = False
    manifest["coverage_complete"] = False
    result = validate(write_artifact(tmp_path, manifest))
    assert result["status"] == "BLOCKED"
    assert any("strict_pit_ready" in item for item in result["errors"])
    assert any("coverage_complete" in item for item in result["errors"])


def test_hash_mismatch_is_blocked(tmp_path):
    manifest = complete_manifest()
    path = write_artifact(tmp_path, manifest)
    (tmp_path / "rows.jsonl").write_text('{"id":2}\n', encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert "data_file SHA-256 mismatch" in result["errors"]


def test_path_traversal_is_blocked(tmp_path):
    manifest = complete_manifest()
    manifest["data_file"] = "../outside.jsonl"
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = validate(path)
    assert result["status"] == "BLOCKED"
    assert any("inside the manifest directory" in item for item in result["errors"])
