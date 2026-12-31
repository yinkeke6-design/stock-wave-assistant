import json

from scripts.run_unified_33_domain_acceptance import run_suite, write_reports
from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS


def test_suite_enumerates_every_registered_domain_and_fails_closed_when_missing(tmp_path):
    report = run_suite(tmp_path)
    assert report["registered_domains"] == 33
    assert len(report["results"]) == 33
    assert report["counts"] == {"PASS": 0, "BLOCKED": 0, "MISSING": 33}
    assert report["all_pass"] is False
    assert {item["dataset_id"] for item in report["results"]} == set(DATASET_ACCEPTANCE_TIERS)


def test_manifest_in_wrong_domain_directory_cannot_pass(tmp_path):
    dataset_id = sorted(DATASET_ACCEPTANCE_TIERS)[0]
    domain_dir = tmp_path / dataset_id
    domain_dir.mkdir()
    (domain_dir / "manifest.json").write_text(json.dumps({
        "dataset_id": "not-the-registered-domain",
        "acceptance_tier": DATASET_ACCEPTANCE_TIERS[dataset_id],
    }), encoding="utf-8")
    report = run_suite(tmp_path)
    result = next(item for item in report["results"] if item["dataset_id"] == dataset_id)
    assert result["status"] == "BLOCKED"
    assert any("dataset_id mismatch" in error for error in result["errors"])


def test_report_files_are_written(tmp_path):
    report = run_suite(tmp_path / "artifacts")
    out = tmp_path / "reports"
    write_reports(report, out)
    payload = json.loads((out / "33-domain-acceptance.json").read_text(encoding="utf-8"))
    assert payload["registered_domains"] == 33
    assert payload["contract_version"] == "v2"
    assert payload["schema"] == "longxing.unified-33-domain-acceptance.v2"
    report_text = (out / "33-domain-acceptance.md").read_text(encoding="utf-8")
    assert "CONTRACT-v2" in report_text
    assert "MISSING：33" in report_text
