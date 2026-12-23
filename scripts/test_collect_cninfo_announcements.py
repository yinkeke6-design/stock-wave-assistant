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


def test_market_columns_are_exchange_specific(monkeypatch):
    from urllib.parse import parse_qs
    seen = []
    def fake_request(url, data=None, **kwargs):
        seen.append(parse_qs(data.decode("utf-8")))
        return b'{"announcements":[],"totalRecord":0,"totalpages":0}'
    monkeypatch.setattr(m, "request_bytes", fake_request)
    for market, column in (("sz", "szse"), ("sh", "sse"), ("bj", "bjse")):
        m.query_page(market, date(2024, 1, 1), date(2024, 1, 31), 1, 30)
    assert [x[0]["column"][0] for x in seen] == ["szse", "sse", "bjse"]
    assert all(x[0]["plate"] == [""] for x in seen)


def test_collector_keeps_pit_fields_unverified_and_paginates_past_totalpages(tmp_path, monkeypatch):
    from types import SimpleNamespace
    pages = {
        1: {"announcements": [{
            "announcementId": "a1", "secCode": "600000",
            "announcementTitle": "one", "announcementTime": "1710000000000",
            "adjunctUrl": "one.pdf"}], "totalRecord": 2, "totalpages": 1},
        2: {"announcements": [{
            "announcementId": "a2", "secCode": "600001",
            "announcementTitle": "two", "announcementTime": "1710000001000",
            "adjunctUrl": "two.pdf"}], "totalRecord": 2, "totalpages": 1},
        3: {"announcements": [], "totalRecord": 2, "totalpages": 1},
    }
    requested = []
    def fake_query(market, lo, hi, page, page_size):
        requested.append(page)
        return pages[page]
    monkeypatch.setattr(m, "query_page", fake_query)
    monkeypatch.setattr(m, "request_bytes", lambda *a, **k: b"%PDF-1.4\nmock")
    args = SimpleNamespace(
        start_date="2024-03-01", end_date="2024-03-01", markets="sz",
        output=str(tmp_path / "out"), page_size=30, max_pages=10, delay=0.0)
    assert m.run_collection(args) == 0
    manifest = __import__("json").loads((tmp_path / "out" / "manifest.json").read_text("utf-8"))
    assert requested == [1, 2, 3]
    assert len(manifest["records"]) == 2
    assert manifest["queried_windows"][0]["terminal_empty_page_seen"] is True
    assert manifest["queried_windows"][0]["complete"] is True
    assert all(row["first_public_at"] is None and row["known_at"] is None for row in manifest["records"])
    assert manifest["strict_pit_ready"] is False


def test_incomplete_window_is_resumed_instead_of_skipped(tmp_path, monkeypatch):
    from types import SimpleNamespace
    output = tmp_path / "resume"
    output.mkdir()
    (output / "manifest.json").write_text(__import__("json").dumps({
        "schema_version": 1, "source": "CNINFO", "queried_windows": [{
            "market": "sz", "start": "2024-03-01", "end": "2024-03-01",
            "pages_ok": 1, "records_seen": 30, "next_page": 2, "complete": False}],
        "records": [], "errors": []}), "utf-8")
    called = []
    def fake_query(market, lo, hi, page, page_size):
        called.append(page)
        return {"announcements": [], "totalRecord": 0, "totalpages": 0}
    monkeypatch.setattr(m, "query_page", fake_query)
    args = SimpleNamespace(start_date="2024-03-01", end_date="2024-03-01",
                           markets="sz", output=str(output), page_size=30,
                           max_pages=10, delay=0.0)
    # Existing checkpoint must be revisited at page 2, not silently skipped.
    m.run_collection(args)
    assert called == [2]
