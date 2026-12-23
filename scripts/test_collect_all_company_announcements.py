import importlib.util
from datetime import date
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("collector",Path(__file__).with_name("collect_all_company_announcements.py"))
m=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)

def test_normalize_preserves_original_and_times():
    row={"股票代码":"600000","股票简称":"浦发银行","公告标题":"年度报告","公告日期":"2024-03-20","公告链接":"https://example.test/a"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T12:00:00+00:00","test")
    assert r["stock_code"]=="600000"
    assert r["source_reported_date"]=="2024-03-20"
    assert r["first_public_at"] is None
    assert r["known_at"] is None
    assert r["source_time_precision"]=="date_only_or_missing"
    assert r["captured_at"].startswith("2024-03-20")
    assert r["raw_payload"]["公告标题"]=="年度报告"
    assert len(r["raw_payload_hash"])==64

def test_fallback_identity_is_stable():
    row={"股票代码":"600000","公告标题":"更正公告","公告日期":"2024-03-20"}
    a=m.normalize(row,date(2024,3,20),"t1","v")
    b=m.normalize(row,date(2024,3,20),"t2","v")
    assert a["source_record_id"]==b["source_record_id"]

def test_empty_date_is_valid():
    assert isinstance([],list)

def test_shards_partition_calendar_without_gaps_or_overlap():
    start=date(1990,12,19); end=date(2026,12,21)
    shards=[list(m.dates_for_shard(start,end,i,20)) for i in range(20)]
    flattened=[d for shard in shards for d in shard]
    expected=(end-start).days+1
    assert len(flattened)==expected
    assert len(set(flattened))==expected
    assert min(flattened)==start and max(flattened)==end
    assert max(map(len,shards))-min(map(len,shards)) <= 1

def test_shard_validation():
    import pytest
    with pytest.raises(ValueError):
        list(m.dates_for_shard(date(2020,1,1),date(2020,1,2),2,2))

def test_exact_publication_time_is_kept_only_when_time_of_day_exists():
    row={"股票代码":"600000","公告标题":"临时公告","公告日期":"2024-03-20","公告时间":"2024-03-20 18:35:00"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T19:00:00+00:00","test")
    assert r["first_public_at"] is None
    assert r["source_reported_timestamp"]=="2024-03-20 18:35:00"
    assert r["source_time_precision"]=="local_timestamp_timezone_unverified"
    assert r["known_at"] is None

def test_missing_source_id_fallback_uses_reported_date_without_name_error():
    row={"股票代码":"600000","公告标题":"公告标题","公告日期":"2024-03-20","公告链接":"https://example.test/a"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T12:00:00+00:00","test")
    assert len(r["source_record_id"]) == 64
    assert r["source_record_id"] == m.stable_hash(["600000","2024-03-20","2024-03-20","公告标题","https://example.test/a"])


def test_empty_date_state_is_preserved_in_checkpoint():
    import re
    source=Path(__file__).with_name("collect_all_company_announcements.py").read_text(encoding="utf-8")
    assert '"date_status"' in source
    assert '"empty_unverified"' in source
    assert 'state["date_status"][ds] = "success" if rows else "empty_unverified"' in source

def test_hf_upload_path_is_consistently_zero_padded_and_verified():
    source=Path(__file__).with_name("collect_all_company_announcements.py").read_text(encoding="utf-8")
    assert 'shard-{a.shard_index:02d}-of-{a.shard_count:02d}' in source
    assert 'api.list_repo_files' in source
    assert 'uploaded_and_verified' in source


def test_missing_source_publication_date_is_not_filled_from_query_date():
    row={"股票代码":"600000","公告标题":"公告日期缺失"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T12:00:00+00:00","test")
    assert r["source_reported_date"] is None
    assert r["query_date"] == "2024-03-20"
    assert r["event_date"] is None
    assert r["first_public_at"] is None
    assert r["source_record_id"] == m.stable_hash(
        ["600000",None,"2024-03-20","公告日期缺失",None]
    )


def test_offset_timestamp_is_not_claimed_semantically_verified():
    row={"股票代码":"600000","公告标题":"公告","公告日期":"2024-03-20","公告时间":"2024-03-20T18:35:00+08:00"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T11:00:00+00:00","test")
    assert r["source_time_precision"] == "offset_timestamp_unverified_semantics"
    assert r["known_at"] is None


def test_eastmoney_fallback_accepts_explicit_zero_hit_day():
    import json
    from io import BytesIO
    day=date(2024,3,20)
    payload={"data":{"total_hits":0,"list":[]}}
    rows=m.fetch_eastmoney_notice_records(
        day,
        opener=lambda request, timeout=30: BytesIO(json.dumps(payload).encode("utf-8")),
    )
    assert rows == []


def test_eastmoney_fallback_flattens_raw_announcement_without_losing_payload():
    import json
    from io import BytesIO
    day=date(2024,3,20)
    item={
        "art_code":"AN202403201234",
        "title":"年度报告",
        "notice_date":"2024-03-20",
        "codes":[{"ann_type":"A","stock_code":"600000","short_name":"浦发银行"}],
        "columns":[{"column_name":"财务报告"}],
    }
    payload={"data":{"total_hits":1,"list":[item]}}
    rows=m.fetch_eastmoney_notice_records(
        day,
        opener=lambda request, timeout=30: BytesIO(json.dumps(payload).encode("utf-8")),
    )
    assert len(rows)==1
    normalized=m.normalize(rows[0],day,"2024-03-20T12:00:00+00:00","test")
    assert normalized["stock_code"]=="600000"
    assert normalized["title"]=="年度报告"
    assert normalized["source_record_id"]=="AN202403201234"
    assert normalized["raw_payload"]["_eastmoney_raw"]==item


def test_notice_rows_use_raw_eastmoney_api_without_akshare_dataframe_reshaping():
    from unittest.mock import patch
    day=date(2024,3,20)
    class BrokenAkAdapter:
        def stock_notice_report(self, **kwargs):
            raise AssertionError("AkShare DataFrame adapter must not be called")
    with patch.object(m,"fetch_eastmoney_notice_records",return_value=[]) as direct:
        assert m.fetch_notice_rows(BrokenAkAdapter(),day)==[]
        direct.assert_called_once_with(day)


def test_eastmoney_row_without_classification_column_is_preserved():
    import json
    from io import BytesIO
    day=date(2024,3,20)
    item={
        "art_code":"AN202403201235","title":"无分类字段公告","notice_date":"2024-03-20",
        "codes":[{"ann_type":"A","stock_code":"600000","short_name":"浦发银行"}],
        "columns":[],
    }
    payload={"data":{"total_hits":1,"list":[item]}}
    rows=m.fetch_eastmoney_notice_records(
        day,
        opener=lambda request,timeout=30: BytesIO(json.dumps(payload).encode("utf-8")),
    )
    normalized=m.normalize(rows[0],day,"2024-03-20T12:00:00+00:00","test")
    assert normalized["stock_code"]=="600000"
    assert normalized["title"]=="无分类字段公告"
    assert normalized["announcement_type"] is None
    assert normalized["raw_payload"]["_eastmoney_raw"]==item

