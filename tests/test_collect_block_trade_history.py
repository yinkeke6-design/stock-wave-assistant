import json
from pathlib import Path

import pytest

from scripts.collect_block_trade_history import collect, read_dates


def test_read_dates_requires_date_column(tmp_path):
    p = tmp_path / "calendar.csv"
    p.write_text("day\n20260102\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_dates(p)


def test_collect_persists_rows_and_marks_pit_unready(tmp_path):
    def provider(symbol, start_date, end_date):
        assert symbol == "A股"
        assert start_date == end_date == "20260102"
        return [{"证券代码": "600000", "成交金额": "1000000"}]
    result = collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)
    assert result["counts"]["acquired_rows"] == 1
    assert result["strict_pit_ready"] is False
    row = json.loads((tmp_path / "block_trade_detail.jsonl").read_text().splitlines()[0])
    assert row["trade_date"] == "20260102"
    assert row["source"] == "AkShare.stock_dzjy_mrmx"


def test_empty_is_not_zero_and_failure_retries(tmp_path):
    calls = {"n": 0}
    def flaky(symbol, start_date, end_date):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary")
        return []
    result = collect(["20260102"], tmp_path, provider=flaky, retries=2, sleep_seconds=0)
    assert calls["n"] == 2
    assert result["counts"]["empty_unverified"] == 1
    assert result["counts"]["acquired_rows"] == 0
    assert result["tasks"][0]["status"] == "empty_unverified"
