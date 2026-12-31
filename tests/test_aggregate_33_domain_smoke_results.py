import json
from pathlib import Path

from scripts.aggregate_33_domain_smoke_results import aggregate

REGISTRY = Path("data/research/33-domain-collector-integration-registry.json")


def _write_smoke(path: Path, *, pull_request: int, dataset_ids: list[str], status: str, rows: int = 0):
    path.write_text(json.dumps({
        "schema": "longxing.bounded-source-smoke.v1",
        "evidence_type": "bounded_source_smoke_only",
        "pull_request": pull_request,
        "dataset_ids": dataset_ids,
        "status": status,
        "sample_row_count": rows,
    }), encoding="utf-8")


def test_rollup_maps_bounded_source_smoke_to_all_33_domains_without_claiming_contract_pass(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    result_dir = tmp_path / "pr-results"
    result_dir.mkdir()
    for item in payload["items"]:
        pr = item["collectors"][0]["pull_request"]
        _write_smoke(result_dir / f"pr{pr}-{item['dataset_id']}.json",
                     pull_request=pr, dataset_ids=[item["dataset_id"]],
                     status="ACQUIRED_BOUNDED_SAMPLE", rows=1)
    report = aggregate(REGISTRY, tmp_path)
    assert report["registered_domains"] == 33
    assert report["counts"]["ACQUIRED_BOUNDED_SAMPLE"] == 33
    assert report["all_33_have_bounded_sample"] is True
    assert report["contract_pass_count"] == 0


def test_rollup_does_not_treat_empty_or_missing_smoke_as_acquired(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    item = payload["items"][0]
    result_dir = tmp_path / "pr154"
    result_dir.mkdir()
    _write_smoke(result_dir / "smoke-result.json",
                 pull_request=item["collectors"][0]["pull_request"],
                 dataset_ids=[item["dataset_id"]], status="EMPTY_UNVERIFIED")
    report = aggregate(REGISTRY, tmp_path)
    assert report["counts"]["EMPTY_UNVERIFIED"] == 1
    assert report["counts"]["MISSING_SMOKE_EVIDENCE"] == 32
    assert report["all_33_have_bounded_sample"] is False


def test_rollup_does_not_hide_failed_probe_when_another_probe_acquired_rows(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    item = payload["items"][0]
    dataset_id = item["dataset_id"]
    collector_prs = [c["pull_request"] for c in item["collectors"]]
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    _write_smoke(result_dir / f"pr{collector_prs[0]}.json",
                 pull_request=collector_prs[0], dataset_ids=[dataset_id],
                 status="ACQUIRED_BOUNDED_SAMPLE", rows=3)
    _write_smoke(result_dir / f"pr{collector_prs[1]}.json",
                 pull_request=collector_prs[1], dataset_ids=[dataset_id],
                 status="SOURCE_ERROR")
    report = aggregate(REGISTRY, tmp_path)
    result = next(x for x in report["results"] if x["dataset_id"] == dataset_id)
    assert result["smoke_status"] == "BOUNDED_PARTIAL"
    assert result["sample_rows"] == 3
    assert result["blocked_evidence_count"] == 1
    assert report["counts"]["BOUNDED_PARTIAL"] == 1
    assert report["contract_pass_count"] == 0


def test_rollup_exposes_missing_bounded_adapter_instead_of_ignoring_it(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    item = payload["items"][0]
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    pr = item["collectors"][0]["pull_request"]
    _write_smoke(result_dir / "smoke-result.json", pull_request=pr,
                 dataset_ids=[item["dataset_id"]], status="SKIPPED_NO_BOUNDED_ADAPTER")
    report = aggregate(REGISTRY, tmp_path)
    result = next(x for x in report["results"] if x["dataset_id"] == item["dataset_id"])
    assert result["smoke_status"] == "NO_BOUNDED_ADAPTER"
    assert report["counts"]["NO_BOUNDED_ADAPTER"] == 1


def test_rollup_keeps_partial_status_when_input_is_already_partial(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    item = payload["items"][0]
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    pr = item["collectors"][0]["pull_request"]
    _write_smoke(result_dir / "partial-smoke-result.json", pull_request=pr,
                 dataset_ids=[item["dataset_id"]], status="BOUNDED_PARTIAL", rows=2)
    report = aggregate(REGISTRY, tmp_path)
    result = next(x for x in report["results"] if x["dataset_id"] == item["dataset_id"])
    assert result["smoke_status"] == "BOUNDED_PARTIAL"
    assert result["sample_rows"] == 2


def test_rollup_ignores_raw_collector_json_with_dataset_id_but_no_smoke_envelope(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    dataset_id = payload["items"][0]["dataset_id"]
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    (result_dir / "raw-row.json").write_text(json.dumps({
        "dataset_id": dataset_id, "source_record_id": "record-1",
        "status": "acquired_unverified",
    }), encoding="utf-8")
    (result_dir / "raw-manifest.json").write_text(json.dumps({
        "dataset_id": dataset_id, "coverage": {"complete": False},
    }), encoding="utf-8")
    report = aggregate(REGISTRY, tmp_path)
    assert report["smoke_result_count"] == 0
    assert report["counts"]["MISSING_SMOKE_EVIDENCE"] == 33


def test_rollup_only_counts_smoke_results_bound_to_a_registered_collector_pr(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    item = payload["items"][0]
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    _write_smoke(result_dir / "unrelated.json", pull_request=9999,
                 dataset_ids=[item["dataset_id"]], status="ACQUIRED_BOUNDED_SAMPLE", rows=5)
    report = aggregate(REGISTRY, tmp_path)
    assert report["smoke_result_count"] == 1
    result = next(x for x in report["results"] if x["dataset_id"] == item["dataset_id"])
    assert result["smoke_status"] == "MISSING_SMOKE_EVIDENCE"
    assert result["evidence_prs"] == []


def test_rollup_counts_partial_rows_as_bounded_samples_without_counting_contract_pass(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    for item in payload["items"]:
        pr = item["collectors"][0]["pull_request"]
        _write_smoke(result_dir / f"pr{pr}-{item['dataset_id']}.json",
                     pull_request=pr, dataset_ids=[item["dataset_id"]],
                     status="BOUNDED_PARTIAL", rows=2)
    report = aggregate(REGISTRY, tmp_path)
    assert report["counts"]["BOUNDED_PARTIAL"] == 33
    assert report["all_33_have_bounded_sample"] is True
    assert report["contract_pass_count"] == 0


def test_partial_without_any_sample_rows_does_not_count_as_bounded_sample(tmp_path):
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    item = payload["items"][0]
    result_dir = tmp_path / "results"
    result_dir.mkdir()
    pr = item["collectors"][0]["pull_request"]
    _write_smoke(result_dir / "partial-no-rows.json", pull_request=pr,
                 dataset_ids=[item["dataset_id"]], status="BOUNDED_PARTIAL", rows=0)
    report = aggregate(REGISTRY, tmp_path)
    assert report["all_33_have_bounded_sample"] is False
