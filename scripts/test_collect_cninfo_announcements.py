import hashlib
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


def test_timezone_aware_source_publication_timestamp_is_preserved_as_pit():
    fields = m.pit_fields("2024-03-20T16:00:00+00:00")
    assert fields["source_publish_timestamp"] == "2024-03-20T16:00:00+00:00"
    assert fields["source_public_at"] == "2024-03-21T00:00:00+08:00"
    assert fields["first_public_at"] == "2024-03-21T00:00:00+08:00"
    assert fields["known_at"] is None
    assert fields["time_semantics_verified"] is True


def test_date_only_source_publication_stays_unknown():
    fields = m.pit_fields("2024-03-20")
    assert fields["source_public_at"] == "UNKNOWN"
    assert fields["first_public_at"] is None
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


def test_checkpoint_resets_when_page_size_changes():
    checkpoint = {
        "page_size": 30,
        "next_page": 8,
        "pages_ok": 7,
        "records_seen": 210,
        "unique_announcement_ids": ["a1", "a2"],
        "complete": False,
    }
    reset = m.prepare_window_checkpoint(checkpoint, 50)
    assert reset is True
    assert checkpoint["next_page"] == 1
    assert checkpoint["pages_ok"] == 0
    assert checkpoint["records_seen"] == 0
    assert checkpoint["unique_announcement_ids"] == ["a1", "a2"]
    assert checkpoint["page_size"] == 50
    assert checkpoint["checkpoint_reset_reason"] == "page_size_changed"


def test_checkpoint_keeps_page_when_page_size_is_unchanged():
    checkpoint = {
        "page_size": 30,
        "next_page": 8,
        "pages_ok": 7,
        "records_seen": 210,
        "unique_announcement_ids": ["a1"],
        "complete": False,
    }
    reset = m.prepare_window_checkpoint(checkpoint, 30)
    assert reset is False
    assert checkpoint["next_page"] == 8
    assert checkpoint["pages_ok"] == 7


def test_legacy_checkpoint_without_page_size_restarts_from_first_page():
    checkpoint = {
        "next_page": 4,
        "pages_ok": 3,
        "records_seen": 90,
        "unique_announcement_ids": ["a1"],
        "complete": False,
    }
    reset = m.prepare_window_checkpoint(checkpoint, 30)
    assert reset is True
    assert checkpoint["next_page"] == 1
    assert checkpoint["page_size"] == 30
    assert checkpoint["checkpoint_reset_reason"] == "legacy_checkpoint_missing_page_size"


def test_archived_pdf_integrity_detects_missing_and_corrupt_files(tmp_path):
    import hashlib
    good_bytes = b"%PDF-1.4\\nvalid"
    good = tmp_path / "good.pdf"
    good.write_bytes(good_bytes)
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-1.4\\nchanged")
    records = [
        {"announcementId": "good", "pdf_path": "good.pdf", "sha256": hashlib.sha256(good_bytes).hexdigest()},
        {"announcementId": "missing", "pdf_path": "missing.pdf", "sha256": hashlib.sha256(good_bytes).hexdigest()},
        {"announcementId": "corrupt", "pdf_path": "corrupt.pdf", "sha256": hashlib.sha256(good_bytes).hexdigest()},
    ]
    valid, invalid = m.validate_archived_pdf_records(tmp_path, records)
    assert [row["announcementId"] for row in valid] == ["good"]
    assert {row["record"]["announcementId"] for row in invalid} == {"missing", "corrupt"}


def test_archived_pdf_integrity_rejects_path_escape(tmp_path):
    import hashlib
    outside = tmp_path.parent / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4\\noutside")
    record = {"announcementId": "escape", "pdf_path": "../outside.pdf",
              "sha256": hashlib.sha256(outside.read_bytes()).hexdigest()}
    valid, invalid = m.validate_archived_pdf_records(tmp_path, [record])
    assert valid == []
    assert len(invalid) == 1
    assert "escapes archive root" in invalid[0]["reason"]

def test_archived_pdf_integrity_rejects_missing_announcement_id(tmp_path):
    good = tmp_path / "good.pdf"
    good.write_bytes(b"%PDF-1.4\\nvalid")
    valid, invalid = m.validate_archived_pdf_records(tmp_path, [
        {"pdf_path": "good.pdf", "sha256": hashlib.sha256(good.read_bytes()).hexdigest()}
    ])
    assert valid == []
    assert invalid[0]["reason"] == "announcementId missing"



def test_bounded_page_limit_is_partial_coverage_not_source_error():
    window = {"complete": False, "next_page": 3, "pages_ok": 2}
    result = m.mark_bounded_page_limit(window)
    assert result["bounded_limit_reached"] is True
    assert result["complete"] is False
    assert result["next_page"] == 3
