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
    assert manifest["counts"] == {"acquired": 1, "empty_unverified": 1, "failed": 0}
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
