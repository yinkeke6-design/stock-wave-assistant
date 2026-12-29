import json

import pytest

from scripts.collect_index_constituents_weights_history import collect


def test_constituent_and_weight_snapshots(tmp_path):
    def members(symbol):
        return [{"日期": "2024-01-04", "指数代码": symbol, "成分券代码": "600000"}]

    def weights(symbol):
        return [{"日期": "2024-01-04", "指数代码": symbol, "成分券代码": "600000", "权重": 1.2}]

    result = collect(["000300"], tmp_path, providers={"constituents": members, "weights": weights})
    rows = [json.loads(line) for line in (tmp_path / "index_constituents_weights.jsonl").read_text().splitlines()]
    assert result["counts"]["rows"] == 2
    assert {row["feed"] for row in rows} == {"constituents", "weights"}
    assert all(row["source_date"] == "2024-01-04" for row in rows)
    assert all(row["source_record_id"] for row in rows)
    assert result["strict_pit_ready"] is False
    assert (tmp_path / "collector_state.json").is_file()


def test_empty_is_unverified_and_retryable(tmp_path):
    calls = []
    def empty(**kwargs):
        calls.append(1)
        return []
    first = collect(["000300"], tmp_path, providers={"constituents": empty})
    second = collect(["000300"], tmp_path, providers={"constituents": empty})
    assert first["counts"]["empty_unverified"] == 1
    assert second["counts"]["empty_unverified"] == 1
    assert len(calls) == 2


def test_completed_tasks_resume_without_duplicate_rows(tmp_path):
    calls = []
    def members(symbol):
        calls.append(symbol)
        return [{"日期": "2024-01-04", "指数代码": symbol, "成分券代码": "600000"}]
    first = collect(["000300"], tmp_path, providers={"constituents": members})
    second = collect(["000300"], tmp_path, providers={"constituents": members})
    assert len(calls) == 1
    assert first["counts"]["new_rows"] == 1
    assert second["counts"]["skipped_completed"] == 1
    rows = (tmp_path / "index_constituents_weights.jsonl").read_text().splitlines()
    assert len(rows) == 1


def test_checkpoint_pause_hook_follows_durable_write(monkeypatch, tmp_path):
    import scripts.collect_index_constituents_weights_history as module

    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))
    result = collect(
        ["000300"],
        tmp_path,
        providers={"constituents": lambda symbol: [{"日期": "2024-01-04", "指数代码": symbol, "成分券代码": "600000"}]},
    )
    assert result["counts"]["new_rows"] == 1
    assert pauses == [0.25]
    state = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert state["completed_tasks"] == ["000300:constituents"]
