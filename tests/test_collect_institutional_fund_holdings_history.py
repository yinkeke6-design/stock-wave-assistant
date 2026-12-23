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
