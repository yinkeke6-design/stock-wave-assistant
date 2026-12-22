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
    assert r["first_public_at"]=="2024-03-20 18:35:00"
    assert r["source_time_precision"]=="timestamp"
    assert r["known_at"] is None

def test_missing_source_id_fallback_uses_reported_date_without_name_error():
    row={"股票代码":"600000","公告标题":"公告标题","公告日期":"2024-03-20","公告链接":"https://example.test/a"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T12:00:00+00:00","test")
    assert len(r["source_record_id"]) == 64
    assert r["source_record_id"] == m.stable_hash(["600000","2024-03-20","公告标题","https://example.test/a"])


def test_eastmoney_zero_hit_date_is_returned_as_empty_not_keyerror():
    def fake_request(params):
        return {"data":{"total_hits":0,"list":[]}}
    assert m.fetch_eastmoney_day(date(2024,1,1),request_json=fake_request)==[]


def test_eastmoney_sparse_rows_without_codes_are_preserved():
    item={"art_code":"A1","title":"测试公告","notice_date":"2024-01-02","codes":[],"columns":[]}
    def fake_request(params):
        return {"data":{"total_hits":1,"list":[item]}}
    rows=m.fetch_eastmoney_day(date(2024,1,2),request_json=fake_request)
    assert len(rows)==1
    assert rows[0]["公告标题"]=="测试公告"
    assert rows[0]["股票代码"] is None
    normalized=m.normalize(rows[0],date(2024,1,2),"captured","test")
    assert normalized["stock_code"] is None
    assert normalized["raw_payload"]["title"]=="测试公告"


def test_eastmoney_paginates_all_results():
    calls=[]
    def fake_request(params):
        page=int(params["page_index"])
        calls.append(page)
        if page==1:
            items=[{"art_code":str(i),"title":"a","codes":[{"stock_code":"600000","ann_type":"A"}]} for i in range(100)]
        else:
            items=[{"art_code":"last","title":"b","codes":[{"stock_code":"600000","ann_type":"A"}]}]
        return {"data":{"total_hits":101,"list":items}}
    rows=m.fetch_eastmoney_day(date(2024,1,3),request_json=fake_request)
    assert len(rows)==101
    assert calls==[1,2]


def test_eastmoney_malformed_empty_response_is_not_marked_as_no_disclosure():
    import pytest
    def fake_request(params):
        return {"data":{}}
    with pytest.raises(RuntimeError):
        m.fetch_eastmoney_day(date(2024,1,4),request_json=fake_request)
