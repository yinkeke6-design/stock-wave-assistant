import json
import pytest
from scripts.collect_lhb_institutional_history import collect


def test_collect_records_and_marks_pit_unready(tmp_path):
    def provider(start_date, end_date):
        assert start_date == "20260101"
        assert end_date == "20260131"
        return [{"代码": "600000", "上榜原因": "测试"}]
    result = collect("20260101", "20260131", tmp_path, provider=provider)
    assert result["status"] == "acquired_unverified"
    assert result["row_count"] == 1
    assert result["strict_pit_ready"] is False
    row = json.loads((tmp_path / "lhb_detail.jsonl").read_text().splitlines()[0])
    assert row["source"] == "AkShare.stock_lhb_detail_em"


def test_empty_is_unverified(tmp_path):
    result = collect("20260101", "20260131", tmp_path, provider=lambda **kw: [])
    assert result["status"] == "empty_unverified"
    assert result["row_count"] == 0


def test_invalid_range_rejected(tmp_path):
    with pytest.raises(ValueError):
        collect("20260201", "20260101", tmp_path, provider=lambda **kw: [])


def test_successful_range_is_checkpointed_and_idempotent(tmp_path):
    calls = {"n": 0}
    def provider(start_date, end_date):
        calls["n"] += 1
        return [{"代码": "600000", "上榜原因": "测试"}]
    first = collect("20260101", "20260131", tmp_path, provider=provider)
    second = collect("20260101", "20260131", tmp_path, provider=provider)
    assert calls["n"] == 1
    assert first["status"] == "acquired_unverified"
    assert second["status"] == "skipped_completed"
    assert len((tmp_path / "lhb_detail.jsonl").read_text().splitlines()) == 1
    state = json.loads((tmp_path / "collector_state.json").read_text())
    assert state["completed_ranges"] == ["20260101:20260131"]


def test_empty_range_is_retryable(tmp_path):
    calls = {"n": 0}
    def empty_then_rows(start_date, end_date):
        calls["n"] += 1
        if calls["n"] == 1:
            return []
        return [{"代码": "600000", "上榜原因": "测试"}]
    first = collect("20260101", "20260131", tmp_path, provider=empty_then_rows, retries=1)
    second = collect("20260101", "20260131", tmp_path, provider=empty_then_rows, retries=1)
    assert first["status"] == "empty_unverified"
    assert second["status"] == "acquired_unverified"
    assert calls["n"] == 2


def test_test_pause_hook_runs_only_after_durable_checkpoint(monkeypatch, tmp_path):
    import scripts.collect_lhb_institutional_history as module

    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))

    result = collect(
        "20260101",
        "20260131",
        tmp_path,
        provider=lambda **kwargs: [{"代码": "600000", "上榜原因": "测试"}],
    )

    assert result["status"] == "acquired_unverified"
    assert pauses == [0.25]
    checkpoint = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert checkpoint["completed_ranges"] == ["20260101:20260131"]
