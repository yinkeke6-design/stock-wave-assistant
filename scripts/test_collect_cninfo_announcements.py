import importlib.util
from datetime import date
from pathlib import Path

spec = importlib.util.spec_from_file_location("cninfo", Path("scripts/collect_cninfo_announcements.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_month_ranges_cross_year():
    got = list(m.month_ranges(date(2023, 12, 15), date(2024, 2, 3)))
    assert [(a.isoformat(), b.isoformat()) for a,b in got] == [
        ("2023-12-15", "2023-12-31"),
        ("2024-01-01", "2024-01-31"),
        ("2024-02-01", "2024-02-03")]

def test_month_ranges_single_month():
    assert list(m.month_ranges(date(2024, 2, 2), date(2024, 2, 9))) == [
        (date(2024,2,2), date(2024,2,9))]

def test_market_allowlist():
    assert set(m.MARKETS) == {"sz", "sh", "bj"}


def test_exchange_specific_column_mapping(monkeypatch):
    from urllib.parse import parse_qs
    seen = []
    def fake_request(url, data=None, **kwargs):
        seen.append(parse_qs(data.decode("utf-8"), keep_blank_values=True))
        return b'{"announcements":[],"totalRecord":0,"totalpages":0}'
    monkeypatch.setattr(m, "request_bytes", fake_request)
    for market in ("sz", "sh", "bj"):
        m.query_page(market, date(2024, 1, 1), date(2024, 1, 31), 1, 30)
    assert [x["column"][0] for x in seen] == ["szse", "sse", "bjse"]
    assert all(x["plate"] == [""] for x in seen)


def test_nonempty_short_page_continues_even_when_totalpages_says_stop():
    rows = [{"announcementId": "one"}]
    assert m.has_more_pages(rows, total_pages=1, page=1, page_size=30) is True
    assert m.has_more_pages([], total_pages=1, page=2, page_size=30) is False


def test_source_publication_timestamp_is_not_promoted_to_pit():
    fields = m.pit_fields("2024-03-20T16:00:00+00:00")
    assert fields["source_publish_timestamp"] == "2024-03-20T16:00:00+00:00"
    assert fields["first_public_at"] is None
    assert fields["known_at"] is None
    assert fields["time_semantics_verified"] is False


def test_market_mapping_rejects_unknown_market():
    import pytest
    with pytest.raises(KeyError):
        m.query_page("unknown", date(2024, 1, 1), date(2024, 1, 31), 1, 30)


def test_cninfo_exact_null_zero_result_is_normalized_to_empty(monkeypatch):
    def fake_request(url, data=None, **kwargs):
        return b'{"announcements":null,"totalRecordNum":0,"totalpages":0}'
    monkeypatch.setattr(m, "request_bytes", fake_request)
    payload = m.query_page("sz", date(2024, 1, 1), date(2024, 1, 31), 1, 30)
    assert payload["announcements"] == []


def test_cninfo_unexpected_null_response_remains_error(monkeypatch):
    import pytest
    def fake_request(url, data=None, **kwargs):
        return b'{"announcements":null,"totalRecordNum":12,"totalpages":1}'
    monkeypatch.setattr(m, "request_bytes", fake_request)
    with pytest.raises(RuntimeError, match="unexpected CNINFO announcements field"):
        m.query_page("sz", date(2024, 1, 1), date(2024, 1, 31), 1, 30)
