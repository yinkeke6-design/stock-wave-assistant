import json
from pathlib import Path

from scripts.aggregate_collector_acceptance import aggregate
from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS


def test_empty_artifact_root_reports_every_domain_not_run(tmp_path):
    result = aggregate(tmp_path, verify_github_runs=False)
    assert result["registered_domain_count"] == 33
    assert result["counts"] == {"PASS": 0, "BLOCKED": 0, "NOT_RUN": 33}
    assert result["all_registered_domains_pass"] is False


def test_unknown_manifest_is_reported_as_blocked(tmp_path):
    folder = tmp_path / "unknown"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps({"dataset_id": "not_registered"}))
    result = aggregate(tmp_path, verify_github_runs=False)
    assert result["counts"]["NOT_RUN"] == 33
    assert result["counts"]["BLOCKED"] == 1
    assert result["domains"][-1]["dataset_id"] == "__UNREGISTERED_OR_UNREADABLE_MANIFESTS__"


def test_duplicate_manifests_block_domain_instead_of_picking_one(tmp_path):
    dataset_id = next(iter(DATASET_ACCEPTANCE_TIERS))
    for name in ("run-a", "run-b"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps({"dataset_id": dataset_id}))
    result = aggregate(tmp_path, verify_github_runs=False)
    domain = next(item for item in result["domains"] if item["dataset_id"] == dataset_id)
    assert domain["status"] == "BLOCKED"
    assert domain["manifest_count"] == 2


def test_unreadable_manifest_is_not_silently_ignored(tmp_path):
    folder = tmp_path / "broken"
    folder.mkdir()
    (folder / "manifest.json").write_text("{")
    result = aggregate(tmp_path, verify_github_runs=False)
    assert result["counts"]["BLOCKED"] == 1
    assert result["domains"][-1]["status"] == "BLOCKED"
