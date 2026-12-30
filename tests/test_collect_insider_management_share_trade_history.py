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


def test_completed_code_feed_tasks_are_resumed_idempotently(tmp_path):
    calls = {"management": 0, "shareholder": 0}
    def management(symbol):
        calls["management"] += 1
        return [{"变动日期": "2024-01-01", "变动人": "甲"}]
    def shareholder(symbol):
        calls["shareholder"] += 1
        return [{"公告日期": "2024-01-02", "变动股东": "乙"}]
    providers = (("management", management), ("shareholder", shareholder))
    first = collect(["600000"], tmp_path, providers=providers)
    second = collect(["600000"], tmp_path, providers=providers)
    assert calls == {"management": 1, "shareholder": 1}
    assert first["counts"]["new_rows"] == 2
    assert second["counts"]["skipped_completed"] == 2
    assert len((tmp_path / "insider_management_share_trades.jsonl").read_text().splitlines()) == 2


def test_empty_code_feed_task_remains_retryable(tmp_path):
    calls = {"n": 0}
    def empty_then_rows(symbol):
        calls["n"] += 1
        return [] if calls["n"] == 1 else [{"变动日期": "2024-01-01", "变动人": "甲"}]
    providers = (("management", empty_then_rows),)
    first = collect(["600000"], tmp_path, providers=providers)
    second = collect(["600000"], tmp_path, providers=providers)
    assert first["counts"]["empty_unverified"] == 1
    assert second["counts"]["new_rows"] == 1
    assert calls["n"] == 2


def test_empty_attempt_is_checkpointed_but_remains_retryable(tmp_path):
    result = collect(["600000"], tmp_path, providers=(("management", lambda symbol: []),))
    checkpoint = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert result["counts"]["empty_unverified"] == 1
    assert checkpoint["last_attempt"]["status"] == "empty_unverified"
    assert checkpoint["in_progress_task"] is None
    assert checkpoint["completed_tasks"] == []
    assert checkpoint["updated_at"]
