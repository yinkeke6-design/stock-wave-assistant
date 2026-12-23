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
