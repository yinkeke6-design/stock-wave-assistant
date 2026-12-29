import json
import pytest
from scripts.collect_share_capital_free_float_history import collect, read_codes


def test_codes_file_validation(tmp_path):
    p = tmp_path / "codes.txt"
    p.write_text("600000\n000001\n600000\n", encoding="utf-8")
    assert read_codes(p) == ["000001", "600000"]


def test_collect_preserves_source_rows_and_pit_gate(tmp_path):
    def provider(symbol, start_date, end_date):
        return [{"变更日期": "20240101", "总股本": "100", "流通股": "80"}]
    result = collect(["600000"], "20200101", "20261223", tmp_path, provider=provider)
    assert result["counts"]["rows"] == 1
    assert result["strict_pit_ready"] is False
    row = json.loads((tmp_path / "share_capital_change_candidates.jsonl").read_text().splitlines()[0])
    assert row["security_code"] == "600000"
    assert row["source"] == "AkShare.stock_share_change_cninfo"


def test_empty_result_not_zero(tmp_path):
    result = collect(["600000"], "20200101", "20261223", tmp_path, provider=lambda **kw: [])
    assert result["counts"]["empty_unverified"] == 1
    assert result["counts"]["rows"] == 0


def test_reject_reversed_range(tmp_path):
    with pytest.raises(ValueError):
        collect(["600000"], "20261223", "20200101", tmp_path, provider=lambda **kw: [])


def test_successful_security_task_resumes_without_duplicates(tmp_path):
    calls = {"n": 0}
    def provider(symbol, start_date, end_date):
        calls["n"] += 1
        return [{"变更日期": "20240101", "总股本": "100", "流通股": "80"}]
    first = collect(["600000"], "20200101", "20261223", tmp_path, provider=provider)
    second = collect(["600000"], "20200101", "20261223", tmp_path, provider=provider)
    assert calls["n"] == 1
    assert first["counts"]["new_rows"] == 1
    assert second["counts"]["skipped_completed"] == 1
    assert len((tmp_path / "share_capital_change_candidates.jsonl").read_text().splitlines()) == 1


def test_empty_security_task_is_retryable(tmp_path):
    calls = {"n": 0}
    def empty_then_rows(**kwargs):
        calls["n"] += 1
        return [] if calls["n"] == 1 else [{"变更日期": "20240101", "总股本": "100"}]
    first = collect(["600000"], "20200101", "20261223", tmp_path, provider=empty_then_rows, retries=1)
    second = collect(["600000"], "20200101", "20261223", tmp_path, provider=empty_then_rows, retries=1)
    assert first["counts"]["empty_unverified"] == 1
    assert second["counts"]["new_rows"] == 1
    assert calls["n"] == 2



def test_default_provider_falls_back_to_raw_cninfo_records_when_announcement_date_column_is_missing(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace
    import scripts.collect_share_capital_free_float_history as collector

    def stale_akshare_mapper(**kwargs):
        raise KeyError("公告日期")

    fake_akshare = SimpleNamespace(stock_share_change_cninfo=stale_akshare_mapper)
    monkeypatch.setitem(sys.modules, "akshare", fake_akshare)
    monkeypatch.setattr(
        collector,
        "raw_cninfo_share_change_records",
        lambda symbol, start_date, end_date: [
            {"SECCODE": symbol, "VARYDATE": "2024-01-01", "F003N": 100, "F021N": 80}
        ],
    )
    result = collect(["600000"], "20200101", "20261223", tmp_path)
    assert result["counts"]["new_rows"] == 1
    row = json.loads((tmp_path / "share_capital_change_candidates.jsonl").read_text().splitlines()[0])
    assert row["source_record"]["SECCODE"] == "600000"
    assert row["source_record"]["F003N"] == 100

def test_checkpoint_pause_hook_runs_after_durable_security_task(monkeypatch, tmp_path):
    import scripts.collect_share_capital_free_float_history as module

    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))
    result = collect(
        ["600000", "000001"],
        "20200101",
        "20261223",
        tmp_path,
        provider=lambda **kwargs: [{"变更日期": "20240101", "总股本": "100", "流通股": "80"}],
    )
    assert result["counts"]["new_rows"] == 2
    assert pauses == [0.25, 0.25]
    state = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert len(state["completed_tasks"]) == 2
