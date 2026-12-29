import csv
import json
from pathlib import Path

import pytest

from scripts.collect_margin_financing_history import collect, read_dates


class Frame:
    def __init__(self, rows):
        self.empty = not rows
        self._rows = rows

    def to_dict(self, orient="records"):
        assert orient == "records"
        return self._rows


def test_read_dates_requires_verified_date_column(tmp_path):
    path = tmp_path / "calendar.csv"
    path.write_text("day\n20260102\n", encoding="utf-8")
    with pytest.raises(ValueError, match="date"):
        read_dates(path)


def test_collect_preserves_rows_and_marks_empty_unverified(tmp_path):
    def sse(date):
        return Frame([{"证券代码": "600000", "融资余额": 123}]) if date == "20260105" else Frame([])

    def szse(date):
        return Frame([])

    sse.__name__ = "stock_margin_detail_sse"
    szse.__name__ = "stock_margin_detail_szse"
    manifest = collect(
        ["20260105"],
        tmp_path,
        providers=(("SSE", sse), ("SZSE", szse)),
        retries=1,
        sleep_seconds=0,
    )
    assert manifest["counts"] == {"acquired": 1, "new_rows": 1, "duplicate_rows": 0, "empty_unverified": 1, "failed": 0, "skipped_completed_tasks": 0}
    rows = [json.loads(line) for line in (tmp_path / "margin_financing_detail.jsonl").read_text().splitlines()]
    assert rows[0]["trade_date"] == "20260105"
    assert rows[0]["source_record"]["融资余额"] == 123
    assert manifest["strict_pit_ready"] is False


def test_collect_retries_and_records_failure(tmp_path):
    calls = {"n": 0}

    def broken(date):
        calls["n"] += 1
        raise ConnectionError("reset")

    broken.__name__ = "stock_margin_detail_sse"
    manifest = collect(["20260105"], tmp_path, providers=(("SSE", broken),), retries=2, sleep_seconds=0)
    assert calls["n"] == 2
    assert manifest["counts"]["failed"] == 1
    assert manifest["tasks"][0]["status"] == "failed"


def test_collect_is_idempotent_and_skips_completed_exchange_date(tmp_path):
    calls = {"n": 0}
    def sse(date):
        calls["n"] += 1
        return Frame([{"证券代码": "600000", "融资余额": 123}])
    sse.__name__ = "stock_margin_detail_sse"
    first = collect(["20260105"], tmp_path, providers=(("SSE", sse),), retries=1, sleep_seconds=0)
    second = collect(["20260105"], tmp_path, providers=(("SSE", sse),), retries=1, sleep_seconds=0)
    rows = [json.loads(line) for line in (tmp_path / "margin_financing_detail.jsonl").read_text().splitlines()]
    assert calls["n"] == 1
    assert len(rows) == 1
    assert first["counts"]["new_rows"] == 1
    assert second["counts"]["skipped_completed_tasks"] == 1
    assert second["cumulative_rows"] == 1


def test_collect_retries_empty_unverified_task_on_next_run(tmp_path):
    calls = {"n": 0}
    def sse(date):
        calls["n"] += 1
        return Frame([]) if calls["n"] == 1 else Frame([{"证券代码": "600000", "融资余额": 123}])
    sse.__name__ = "stock_margin_detail_sse"
    first = collect(["20260105"], tmp_path, providers=(("SSE", sse),), retries=1, sleep_seconds=0)
    second = collect(["20260105"], tmp_path, providers=(("SSE", sse),), retries=1, sleep_seconds=0)
    rows = [json.loads(line) for line in (tmp_path / "margin_financing_detail.jsonl").read_text().splitlines()]
    assert first["counts"]["empty_unverified"] == 1
    assert second["counts"]["new_rows"] == 1
    assert calls["n"] == 2
    assert len(rows) == 1

def test_checkpoint_pause_hook_runs_after_durable_task(monkeypatch, tmp_path):
    import scripts.collect_margin_financing_history as module

    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))

    def sse(date):
        return Frame([{"证券代码": "600000", "融资余额": 123}])

    sse.__name__ = "stock_margin_detail_sse"
    result = collect(["20260105"], tmp_path, providers=(("SSE", sse),), retries=1, sleep_seconds=0)
    assert result["counts"]["acquired"] == 1
    assert pauses == [0.25]
    state = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert len(state["completed_tasks"]) == 1
