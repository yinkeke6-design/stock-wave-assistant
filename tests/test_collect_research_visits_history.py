import json
from scripts.collect_research_visits_history import collect

def test_dates_are_kept_separate(tmp_path):
    def provider(date):
        assert date == '19900101'
        return [{'代码':'600000','接待日期':'2024-03-01','公告日期':'2024-03-02'}]
    result=collect('19900101',tmp_path,provider=provider)
    row=json.loads((tmp_path/'research_visits.jsonl').read_text().splitlines()[0])
    assert result['row_count']==1
    assert row['visit_date']=='2024-03-01' and row['announcement_date']=='2024-03-02'
    assert row['first_public_at'] is None and result['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    result=collect('19900101',tmp_path,provider=lambda date: [])
    assert result['status']=='empty_unverified' and result['row_count']==0

def test_failures_are_recorded(tmp_path):
    def fail(date): raise RuntimeError('provider unavailable')
    result=collect('19900101',tmp_path,provider=fail,retries=2,sleep_seconds=0)
    assert result['status']=='failed' and result['attempts']==2

def test_date_range_checkpoint_resume_and_empty_retry(tmp_path):
    calls = []
    def provider(date):
        calls.append(date)
        if date == "19900102":
            return []
        visit_date = f"{date[:4]}-{date[4:6]}-{date[6:]}"
        return [{"代码": "600000", "接待日期": visit_date, "公告日期": "1990-01-02", "机构": "机构A"}]
    first = collect("19900101", tmp_path, provider=provider, end_date="19900103", sleep_seconds=0)
    assert first["counts"]["candidate_dates"] == 2
    assert first["counts"]["empty_unverified"] == 1
    assert first["counts"]["rows"] == 2
    assert set(calls) == {"19900101", "19900102", "19900103"}

    calls.clear()
    second = collect("19900101", tmp_path, provider=provider, end_date="19900103", sleep_seconds=0)
    assert second["counts"]["skipped_completed"] == 2
    assert second["counts"]["empty_unverified"] == 1
    assert calls == ["19900102"]
    assert len((tmp_path / "research_visits.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_completed_partition_hash_mismatch_is_recollected(tmp_path):
    calls = []
    def provider(date):
        calls.append(date)
        return [{"代码": "600000", "接待日期": "1990-01-01", "公告日期": "1990-01-02"}]
    collect("19900101", tmp_path, provider=provider)
    partition = tmp_path / "by-date" / "19900101.jsonl"
    partition.write_text("corrupted\n", encoding="utf-8")
    calls.clear()
    result = collect("19900101", tmp_path, provider=provider)
    assert calls == ["19900101"]
    assert result["counts"]["candidate_dates"] == 1
    assert result["counts"]["rows"] == 1

 
def test_checkpoint_pause_hook_runs_after_date_commit(monkeypatch, tmp_path):
    import json
    import scripts.collect_research_visits_history as module

    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))
    result = collect(
        "20261223", tmp_path,
        provider=lambda date: [{"代码": "600000", "接待日期": "2026-12-23", "公告日期": "2026-12-23"}],
    )
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert result["row_count"] == 1
    assert "20261223" in checkpoint["completed_dates"]
    assert pauses[-1] == 0.25
