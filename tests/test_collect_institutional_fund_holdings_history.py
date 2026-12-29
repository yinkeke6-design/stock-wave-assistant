import json
import pytest
from scripts.collect_institutional_fund_holdings_history import (
    CATEGORIES, collect, quarter_ends
)


def test_quarter_ends():
    assert quarter_ends(2024, 2024) == ["20240331", "20240630", "20240930", "20241231"]


def test_collect_keeps_period_and_category_separate(tmp_path):
    def provider(symbol, date):
        return [{"股票代码": "600000", "股票简称": "浦发银行", "持股总数": 100}]
    result = collect(["20241231"], ("基金持仓", "QFII持仓"), tmp_path, provider=provider)
    assert result["counts"]["rows"] == 2
    assert result["strict_pit_ready"] is False
    rows = [json.loads(x) for x in (tmp_path / "institutional_holdings.jsonl").read_text().splitlines()]
    assert {x["holder_category"] for x in rows} == {"基金持仓", "QFII持仓"}
    assert {x["report_period"] for x in rows} == {"20241231"}


def test_empty_is_not_zero(tmp_path):
    result = collect(["20241231"], ("基金持仓",), tmp_path, provider=lambda **kw: [])
    assert result["counts"]["empty_unverified"] == 1
    assert result["counts"]["rows"] == 0


def test_reject_unknown_category(tmp_path):
    with pytest.raises(ValueError):
        collect(["20241231"], ("未知",), tmp_path, provider=lambda **kw: [])


def test_quarter_ends_excludes_future_reporting_periods():
    from datetime import date
    assert quarter_ends(2026, 2026, as_of=date(2026, 12, 24)) == [
        "20260331", "20260630", "20260930"
    ]


def test_completed_tasks_resume_without_requery_or_duplicate_rows(tmp_path):
    calls = {"n": 0}
    def provider(symbol, date):
        calls["n"] += 1
        return [{"股票代码": "600000", "股票简称": "浦发银行", "持股总数": 100}]
    first = collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    second = collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    rows = [json.loads(x) for x in (tmp_path / "institutional_holdings.jsonl").read_text().splitlines()]
    assert calls["n"] == 1
    assert len(rows) == 1
    assert second["counts"]["skipped_completed"] == 1
    assert second["cumulative_rows"] == 1
    assert rows[0]["normalized_record"]["security_code"] == "600000"


def test_empty_provider_task_is_retryable(tmp_path):
    calls = {"n": 0}
    def provider(symbol, date):
        calls["n"] += 1
        return [] if calls["n"] == 1 else [{"股票代码": "600000", "持股总数": 100}]
    first = collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    second = collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    rows = [json.loads(x) for x in (tmp_path / "institutional_holdings.jsonl").read_text().splitlines()]
    assert first["counts"]["empty_unverified"] == 1
    assert second["counts"]["new_rows"] == 1
    assert calls["n"] == 2
    assert len(rows) == 1


def test_resume_requeries_when_completed_task_rows_are_truncated(tmp_path):
    calls = {"n": 0}
    def provider(symbol, date):
        calls["n"] += 1
        return [
            {"股票代码": "600000", "股票简称": "浦发银行", "持股总数": 100},
            {"股票代码": "000001", "股票简称": "平安银行", "持股总数": 200},
        ]
    first = collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    data = tmp_path / "institutional_holdings.jsonl"
    original = data.read_text(encoding="utf-8").splitlines()
    assert len(original) == 2
    data.write_text(original[0] + "\n", encoding="utf-8")
    resumed = collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    rows = [json.loads(x) for x in data.read_text(encoding="utf-8").splitlines()]
    assert calls["n"] == 2
    assert len(rows) == 2
    assert resumed["counts"]["skipped_completed"] == 0
    state = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert state["completed_task_row_counts"]["20241231|基金持仓"] == 2


def test_legacy_checkpoint_without_row_hashes_is_requeried(tmp_path):
    (tmp_path / "collector_state.json").write_text(json.dumps({
        "schema_version": 1,
        "completed_tasks": ["20241231|基金持仓"],
        "completed_task_row_counts": {"20241231|基金持仓": 1}
    }), encoding="utf-8")
    calls = {"n": 0}
    def provider(symbol, date):
        calls["n"] += 1
        return [{"股票代码": "600000", "持股总数": 100}]
    collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    assert calls["n"] == 1


def test_same_count_source_row_corruption_fails_closed(tmp_path):
    def provider(symbol, date):
        return [
            {"股票代码": "600000", "持股总数": 100},
            {"股票代码": "000001", "持股总数": 200},
        ]
    collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)
    data = tmp_path / "institutional_holdings.jsonl"
    rows = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines()]
    rows[0]["source_record"]["持股总数"] = 999
    data.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="source_record_hash mismatch"):
        collect(["20241231"], ("基金持仓",), tmp_path, provider=provider)

def test_max_tasks_bounds_live_smoke_without_changing_full_default(tmp_path):
    calls = []
    def provider(symbol, date):
        calls.append((date, symbol))
        return [{"股票代码": "600000", "持股总数": 100}]
    result = collect(
        ["20241231", "20250331"], ("基金持仓", "QFII持仓"),
        tmp_path, provider=provider, max_tasks=1,
    )
    assert len(calls) == 1
    assert result["scheduled_task_count"] == 1
    assert result["task_limit"] == 1
    assert result["counts"]["rows"] == 1
    assert result["strict_pit_ready"] is False

