import json
from scripts import probe_bse_official_universe as probe

def response(total_pages, rows):
    return ("callback(" + json.dumps([{"totalPages": total_pages, "content": rows}]) + ");").encode()

def row(code):
    return {"xxzqdm": code, "xxzqjc": "测试证券" + code, "xxgprq": "2020-01-01"}

def test_official_bse_pagination_writes_raw_pages_checkpoint_and_hashes(tmp_path):
    pages = {
        0: (response(2, [row("920001"), row("920002")]), {"ETag": "a"}),
        1: (response(2, [row("920003")]), {"Last-Modified": "Wed, 01 Jan 2020 00:00:00 GMT"}),
    }
    report = probe.collect(tmp_path, page_fetcher=lambda page: pages[page])
    assert report["source_authenticity_verified"] is True
    assert report["current_universe_complete"] is True
    assert report["pages_expected"] == report["pages_fetched"] == 2
    assert report["unique_rows"] == 3
    assert len(report["page_payloads"][0]["sha256"]) == 64
    assert (tmp_path / "official-bse-pages/page-0000.json").is_file()
    assert report["historical_identity_complete"] is False
    assert report["historical_delisted_bse_coverage"] is False
    assert report["listing_date_field_mapping"]["xxgprq"] == "挂牌日期"
    with (tmp_path / "bse_securities.csv").open(encoding="utf-8-sig") as handle:
        import csv
        records = list(csv.DictReader(handle))
    assert records[0]["list_date"] == "2020-01-01"
    assert records[0]["list_date_source_field"] == "xxgprq"

def test_official_bse_duplicate_across_pages_fails_closed(tmp_path):
    pages = {
        0: (response(2, [row("920001")]), {}),
        1: (response(2, [row("920001")]), {}),
    }
    try:
        probe.collect(tmp_path, page_fetcher=lambda page: pages[page])
    except RuntimeError as exc:
        assert "duplicate" in str(exc)
    else:
        raise AssertionError("duplicate code must fail closed")

def test_official_bse_total_pages_change_fails_closed(tmp_path):
    pages = {
        0: (response(2, [row("920001")]), {}),
        1: (response(3, [row("920002")]), {}),
    }
    try:
        probe.collect(tmp_path, page_fetcher=lambda page: pages[page])
    except RuntimeError as exc:
        assert "totalPages changed" in str(exc)
    else:
        raise AssertionError("pagination drift must fail closed")
