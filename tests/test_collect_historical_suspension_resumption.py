import json
import pytest
from scripts.collect_historical_suspension_resumption import collect, normalize_date


def test_normalize_date():
    assert normalize_date("2026-01-02") == "20260102"
    with pytest.raises(ValueError):
        normalize_date("2026-1-2")


def test_collect_candidates_and_pit_gate(tmp_path):
    def provider(date):
        return [{"代码": "600000", "停牌时间": date, "停牌原因": "重大事项"}]
    result = collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)
    assert result["counts"]["rows"] == 1
    assert result["strict_pit_ready"] is False
    row = json.loads((tmp_path / "suspension_resumption_candidates.jsonl").read_text().splitlines()[0])
    assert row["query_date"] == "20260102"
    assert row["source"] == "AkShare.stock_tfp_em"


def test_empty_response_is_unverified(tmp_path):
    result = collect(["20260102"], tmp_path, provider=lambda **kw: [])
    assert result["counts"]["empty_unverified"] == 1
    assert result["counts"]["rows"] == 0
