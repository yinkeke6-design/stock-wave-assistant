from __future__ import annotations
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "collect_exchange_trading_calendar",
    Path(__file__).with_name("collect_exchange_trading_calendar.py"),
)
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


class FakeResult:
    def __init__(self, fields, rows, error_code="0", error_msg=""):
        self.fields = fields
        self.rows = list(rows)
        self.error_code = error_code
        self.error_msg = error_msg

    def next(self):
        return bool(self.rows)

    def get_row_data(self):
        return self.rows.pop(0)


class FakeBaoStock:
    def __init__(self, result=None, login_code="0"):
        self.result = result or FakeResult(
            ["calendar_date", "is_trading_day"],
            [["2024-01-01", "0"], ["2024-01-02", "1"], ["2024-01-03", "1"]],
        )
        self.login_code = login_code
        self.logged_out = False
        self.query_args = None

    def login(self):
        return type("Login", (), {"error_code": self.login_code, "error_msg": "login failed"})()

    def query_trade_dates(self, **kwargs):
        self.query_args = kwargs
        return self.result

    def logout(self):
        self.logged_out = True


def test_collect_preserves_provider_calendar_and_hash(tmp_path):
    client = FakeBaoStock()
    out = tmp_path / "calendar.json"
    result = m.collect("2024-01-01", "2024-01-03", out, client=client)
    assert client.logged_out is True
    assert client.query_args == {"start_date": "2024-01-01", "end_date": "2024-01-03"}
    assert result["row_count"] == 3
    assert result["trading_day_count"] == 2
    assert result["non_trading_day_count"] == 1
    assert len(result["sha256"]) == 64
    assert len(result["records_sha256"]) == 64
    import json, hashlib
    manifest = json.loads((tmp_path / "trading-calendar-manifest.json").read_text(encoding="utf-8"))
    assert manifest["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert manifest["row_count"] == 3


def test_duplicate_dates_fail_closed(tmp_path):
    client = FakeBaoStock(FakeResult(
        ["calendar_date", "is_trading_day"],
        [["2024-01-02", "1"], ["2024-01-02", "1"]],
    ))
    try:
        m.collect("2024-01-01", "2024-01-03", tmp_path / "calendar.json", client=client)
        assert False, "duplicate dates must fail"
    except RuntimeError as exc:
        assert "duplicate" in str(exc)
    assert client.logged_out is True


def test_invalid_trading_day_flag_fails_closed(tmp_path):
    client = FakeBaoStock(FakeResult(
        ["calendar_date", "is_trading_day"],
        [["2024-01-02", "yes"]],
    ))
    try:
        m.collect("2024-01-01", "2024-01-03", tmp_path / "calendar.json", client=client)
        assert False, "invalid flags must fail"
    except RuntimeError as exc:
        assert "invalid is_trading_day" in str(exc)


def test_login_failure_does_not_query_or_claim_empty_calendar(tmp_path):
    client = FakeBaoStock(login_code="10001001")
    try:
        m.collect("2024-01-01", "2024-01-03", tmp_path / "calendar.json", client=client)
        assert False, "login failure must fail"
    except RuntimeError as exc:
        assert "login failed" in str(exc)
    assert client.query_args is None


def test_missing_calendar_date_fails_closed(tmp_path):
    client = FakeBaoStock(FakeResult(
        ["calendar_date", "is_trading_day"],
        [["2024-01-01", "0"], ["2024-01-03", "1"]],
    ))
    try:
        m.collect("2024-01-01", "2024-01-03", tmp_path / "calendar.json", client=client)
        assert False, "missing calendar date must fail"
    except RuntimeError as exc:
        assert "incomplete calendar range" in str(exc)
