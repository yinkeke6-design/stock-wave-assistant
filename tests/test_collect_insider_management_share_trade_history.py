import json
from scripts.collect_insider_management_share_trade_history import collect, read_codes


def test_read_codes_deduplicates(tmp_path):
    p = tmp_path / "codes.txt"
    p.write_text("600000\n600000\n000001\n", encoding="utf-8")
    assert read_codes(p) == ["000001", "600000"]


def test_collects_both_event_classes(tmp_path):
    def management(symbol):
        return [{"变动日期": "2024-01-01", "变动人": "甲", "变动数量": "增持100"}]
    def shareholder(symbol):
        return [{"公告日期": "2024-01-02", "变动股东": "乙", "变动数量": "减持200"}]
    result = collect(["600000"], tmp_path, providers=(
        ("management", management), ("shareholder", shareholder)))
    assert result["counts"]["rows"] == 2
    assert result["strict_pit_ready"] is False
    rows = [json.loads(x) for x in (tmp_path / "insider_management_share_trades.jsonl").read_text().splitlines()]
    assert {x["feed"] for x in rows} == {"management", "shareholder"}


def test_empty_is_not_zero(tmp_path):
    result = collect(["600000"], tmp_path, providers=(
        ("management", lambda **kw: []), ("shareholder", lambda **kw: [])))
    assert result["counts"]["empty_unverified"] == 2
    assert result["counts"]["rows"] == 0
