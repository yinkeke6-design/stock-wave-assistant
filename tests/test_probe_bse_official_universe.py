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


def row_with_snapshot(code, snapshot):
    return {"xxzqdm": code, "xxzqjc": "测试证券" + code,
            "xxgprq": "2020-01-01", "xxjsrq": snapshot}


def test_official_bse_roster_resumes_hash_verified_pages(tmp_path):
    pages = {
        0: (response(2, [row_with_snapshot("920001", "2026-12-25")]), {"ETag": "page0"}),
        1: (response(2, [row_with_snapshot("920002", "2026-12-25")]), {"ETag": "page1"}),
    }
    calls=[]
    def fetch(page):
        calls.append(page)
        return pages[page]
    first=probe.collect(tmp_path,page_fetcher=fetch)
    assert first["current_universe_complete"] is True
    assert calls==[0,1]

    calls.clear()
    resumed=probe.collect(tmp_path,page_fetcher=fetch)
    assert resumed["current_universe_complete"] is True
    assert calls==[0]
    assert resumed["checkpoint"]["completed_pages"]==2


def test_official_bse_roster_refetches_tampered_cached_page(tmp_path):
    pages = {
        0: (response(2, [row_with_snapshot("920001", "2026-12-25")]), {}),
        1: (response(2, [row_with_snapshot("920002", "2026-12-25")]), {}),
    }
    probe.collect(tmp_path,page_fetcher=lambda page:pages[page])
    (tmp_path/"official-bse-pages/page-0001.json").write_bytes(b"tampered")
    calls=[]
    def fetch(page):
        calls.append(page)
        return pages[page]
    report=probe.collect(tmp_path,page_fetcher=fetch)
    assert report["current_universe_complete"] is True
    assert calls==[0,1]


def test_official_bse_roster_invalidates_checkpoint_when_snapshot_changes(tmp_path):
    first_pages = {
        0: (response(2, [row_with_snapshot("920001", "2026-12-24")]), {}),
        1: (response(2, [row_with_snapshot("920002", "2026-12-24")]), {}),
    }
    probe.collect(tmp_path,page_fetcher=lambda page:first_pages[page])
    next_pages = {
        0: (response(2, [row_with_snapshot("920001", "2026-12-25")]), {}),
        1: (response(2, [row_with_snapshot("920003", "2026-12-25")]), {}),
    }
    calls=[]
    def fetch(page):
        calls.append(page)
        return next_pages[page]
    report=probe.collect(tmp_path,page_fetcher=fetch)
    assert report["current_universe_complete"] is True
    assert calls==[0,1]
    assert report["unique_rows"]==2


def test_official_bse_roster_keeps_checkpoint_after_page_failure(tmp_path):
    pages = {
        0: (response(2, [row_with_snapshot("920001", "2026-12-25")]), {}),
        1: (response(2, [row_with_snapshot("920002", "2026-12-25")]), {}),
    }
    def fail_page_one(page):
        if page==1:
            raise RuntimeError("temporary 502")
        return pages[page]
    try:
        probe.collect(tmp_path,page_fetcher=fail_page_one)
    except RuntimeError as exc:
        assert "temporary 502" in str(exc)
    else:
        raise AssertionError("page failure must stop the incomplete roster")
    checkpoint=json.loads((tmp_path/"checkpoint.json").read_text())
    assert checkpoint["completed_pages"]==[0]

    calls=[]
    def resume(page):
        calls.append(page)
        return pages[page]
    report=probe.collect(tmp_path,page_fetcher=resume)
    assert report["current_universe_complete"] is True
    assert calls==[0,1]
