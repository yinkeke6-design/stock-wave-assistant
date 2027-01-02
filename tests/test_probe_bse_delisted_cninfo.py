import json
from datetime import datetime, timezone
from scripts import probe_bse_delisted_cninfo as probe

def test_cninfo_delisted_candidate_retains_official_timestamp_and_payload_hash(tmp_path, monkeypatch):
    stamp=int(datetime(2026,12,1,8,30,tzinfo=timezone.utc).timestamp()*1000)
    payload={"totalRecord":1,"announcements":[{
        "secCode":"920680","secName":"广道退","announcementId":"doc-1",
        "announcementTime":stamp,"announcementTitle":"股票终止上市暨摘牌公告",
        "adjunctUrl":"2026/12/01/abc.pdf"
    }]}
    titles={
        "终止上市暨摘牌":"股票<em>终止上市暨摘牌</em>公告",
        "终止上市并摘牌":"股票<em>终止上市并摘牌</em>公告",
        "终止上市":"股票<em>终止上市</em>公告",
        "终止挂牌":"股票<em>终止挂牌</em>公告",
        "退市公告":"股票<em>退市</em>公告",
        "摘牌公告":"股票<em>摘牌</em>公告",
    }
    monkeypatch.setattr(probe,"DATE_WINDOWS",(("2026-01-01","2026-12-31"),))
    monkeypatch.setattr(probe,"request_page",lambda keyword,page,start_date,end_date:{
        "totalRecord":1,"announcements":[{**payload["announcements"][0],"announcementTitle":titles[keyword]}]
    } if page==1 else {"totalRecord":1,"announcements":[]})
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    report=probe.collect(tmp_path)
    rows=[json.loads(line) for line in (tmp_path/"bse_delisted_candidates.jsonl").read_text().splitlines()]
    assert report["candidate_rows"] == 1
    assert rows[0]["code"] == "920680"
    assert rows[0]["source_public_at"] == "2026-12-01T08:30:00+00:00"
    assert rows[0]["source_public_at_verified"] is True
    assert len(rows[0]["source_payload_sha256"]) == 64
    assert rows[0]["ipoDate"] is None and rows[0]["outDate"] is None
    assert report["coverage_complete"] is False
    assert report["search_scope_verified"] is True
    assert all(x["keyword_scope_verified"] for x in report["query_reports"])
    assert set(x["search_keyword"] for x in report["query_reports"]) == set(probe.KEYWORDS)
    assert len(report["query_reports"]) == 6

def test_cninfo_delisted_probe_proves_short_page_termination_without_claiming_total(tmp_path, monkeypatch):
    payload={"announcements":[{"secCode":"830001","announcementId":"x","announcementTime":1}]}
    monkeypatch.setattr(probe,"DATE_WINDOWS",(("2026-01-01","2026-12-31"),))
    monkeypatch.setattr(probe,"request_page",lambda keyword,page,start_date,end_date:payload if page==1 else {"announcements":[]})
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    report=probe.collect(tmp_path)
    assert report["pagination_complete"] is True
    assert report["query_reports"][0]["reported_total_match"] is False
    assert report["query_reports"][0]["terminated_by_short_page"] is True
    assert report["search_scope_verified"] is False
    assert report["coverage_complete"] is False


def test_cninfo_repeated_nonempty_page_fails_closed_and_checkpoints_stall(tmp_path, monkeypatch):
    payload={"totalRecord":None,"announcements":[{
        "secCode":"920680","announcementId":f"same-row-{i}","announcementTime":1,
        "announcementTitle":"终止上市暨摘牌公告","adjunctUrl":f"2026/12/a-{i}.pdf"
    } for i in range(30)]}
    calls=[]
    monkeypatch.setattr(probe,"KEYWORDS",(probe.KEYWORDS[0],))
    monkeypatch.setattr(probe,"DATE_WINDOWS",(("2026-01-01","2026-12-31"),))
    monkeypatch.setattr(probe,"request_page",lambda keyword,page,start_date,end_date:(calls.append((keyword,page)) or payload))
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    report=probe.collect(tmp_path,max_pages_per_keyword=10)
    assert calls == [(probe.KEYWORDS[0],1),(probe.KEYWORDS[0],2)]
    assert report["pagination_complete"] is False
    assert report["pagination_blocked"] is True
    checkpoint=json.loads((tmp_path/"checkpoint.json").read_text())
    query_id=f"{probe.KEYWORDS[0]}|2026-01-01~2026-12-31"
    assert checkpoint["keywords"][query_id]["stalled"] is True
    calls.clear()
    second=probe.collect(tmp_path,max_pages_per_keyword=10)
    assert second["pagination_complete"] is False
    assert calls == []

def test_cninfo_ignored_date_filter_is_detected_across_year_windows(tmp_path, monkeypatch):
    payload={"totalRecord":None,"announcements":[{
        "secCode":"920680","announcementId":f"same-page-{i}","announcementTime":1,
        "announcementTitle":"关于终止上市的公告","adjunctUrl":f"2026/12/page-{i}.pdf"
    } for i in range(30)]}
    calls=[]
    monkeypatch.setattr(probe,"KEYWORDS",(probe.KEYWORDS[0],))
    monkeypatch.setattr(probe,"DATE_WINDOWS",(
        ("2025-01-01","2025-12-31"),
        ("2026-01-01","2026-12-26"),
    ))
    monkeypatch.setattr(probe,"request_page",lambda keyword,page,start_date,end_date:(calls.append((start_date,page)) or payload))
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    report=probe.collect(tmp_path,max_pages_per_keyword=1)
    assert calls == [("2025-01-01",1),("2026-01-01",1)]
    assert report["pagination_complete"] is False
    assert report["pagination_blocked"] is True
    assert any("date filter not applied" in x["error"] for x in report["errors"])

def test_cninfo_transient_query_error_is_cleared_after_successful_resume(tmp_path, monkeypatch):
    calls=[]
    monkeypatch.setattr(probe,"KEYWORDS",(probe.KEYWORDS[0],))
    monkeypatch.setattr(probe,"DATE_WINDOWS",(("2026-01-01","2026-12-26"),))
    def fetch(keyword,page,start_date,end_date):
        calls.append(page)
        if len(calls)==1:
            raise RuntimeError("temporary CNINFO gateway timeout")
        return {"totalRecord":0,"announcements":[]}
    monkeypatch.setattr(probe,"request_page",fetch)
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    first=probe.collect(tmp_path,max_pages_per_keyword=2)
    assert first["pagination_complete"] is False
    assert first["errors"]
    assert first["retryable_failure"] is True
    checkpoint=json.loads((tmp_path/"checkpoint.json").read_text())
    query_id=f"{probe.KEYWORDS[0]}|2026-01-01~2026-12-26"
    assert checkpoint["keywords"][query_id]["retryable_failure"] is True
    # A new workflow invocation resumes the exact failed page; it does not
    # repeatedly hammer the unavailable endpoint within the original run.
    second=probe.collect(tmp_path,max_pages_per_keyword=2)
    assert second["pagination_complete"] is True
    assert second["retryable_failure"] is False
    assert second["errors"] == []
    assert calls == [1,1]

def test_cninfo_bse_candidates_exclude_neeq_only_and_tender_offer_titles(tmp_path, monkeypatch):
    rows=[
        {"secCode":"833575","announcementId":"neeq-1","announcementTime":1,
         "announcementTitle":"关于公司股票在全国中小企业股份转让系统终止挂牌的提示性公告"},
        {"secCode":"920981","announcementId":"mna-1","announcementTime":1,
         "announcementTitle":"关于通过公开摘牌方式收购铜陵市峰华电子有限公司100%股权的进展公告"},
        {"secCode":"920680","announcementId":"bse-1","announcementTime":1,
         "announcementTitle":"关于收到股票终止上市暨摘牌决定的公告"},
    ]
    monkeypatch.setattr(probe,"KEYWORDS",(probe.KEYWORDS[0],))
    monkeypatch.setattr(probe,"DATE_WINDOWS",(("2026-01-01","2026-12-26"),))
    monkeypatch.setattr(probe,"request_page",lambda keyword,page,start_date,end_date:{"totalRecord":3,"announcements":rows})
    report=probe.collect(tmp_path,max_pages_per_keyword=2)
    candidates=[json.loads(line) for line in (tmp_path/"bse_delisted_candidates.jsonl").read_text().splitlines()]
    assert report["candidate_unique_codes"] == 1
    assert [row["code"] for row in candidates] == ["920680"]


def test_cninfo_null_announcements_is_normalized_as_a_valid_empty_page():
    payload = probe.normalize_response_payload({"totalRecord": 0, "announcements": None})
    assert payload["announcements"] == []
    assert payload["totalRecord"] == 0

def test_cninfo_null_announcements_with_legacy_total_field_is_normalized():
    payload = probe.normalize_response_payload({"totalRecordNum": 0, "announcements": None})
    assert payload["announcements"] == []
    assert payload["totalRecord"] == 0

def test_cninfo_missing_or_malformed_announcements_field_remains_a_source_error():
    import pytest
    with pytest.raises(ValueError, match="lacks announcements field"):
        probe.normalize_response_payload({"totalRecord": 0})
    with pytest.raises(ValueError, match="is not a list"):
        probe.normalize_response_payload({"announcements": {"unexpected": True}})


def test_cninfo_zero_total_on_empty_terminal_page_after_exact_count_is_normalized(tmp_path, monkeypatch):
    rows=[{
        "secCode":f"92{i:04d}","announcementId":f"doc-{i}","announcementTime":1,
        "announcementTitle":"关于股票终止上市的公告","adjunctUrl":f"2026/12/{i}.pdf"
    } for i in range(30)]
    calls=[]
    monkeypatch.setattr(probe,"KEYWORDS",(probe.KEYWORDS[2],))
    monkeypatch.setattr(probe,"DATE_WINDOWS",(("2026-01-01","2026-12-26"),))
    def fetch(keyword,page,start_date,end_date):
        calls.append(page)
        if page == 1:
            return {"totalRecord":30,"announcements":rows}
        return {"totalRecord":0,"announcements":[]}
    monkeypatch.setattr(probe,"request_page",fetch)
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    report=probe.collect(tmp_path,max_pages_per_keyword=2)
    query=report["query_reports"][0]
    assert calls == [1,2]
    assert query["pagination_complete"] is True
    assert query["reported_total"] == 30
    assert query["rows_fetched"] == 30
    assert query["reported_total_match"] is True
    assert report["errors"] == []
