import gzip, importlib.util, json
from datetime import date
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("event_candidates",Path(__file__).with_name("collect_domain_event_candidates.py"))
m=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)

def test_calendar_shards_are_disjoint_and_complete():
    start=date(1990,12,19); end=date(2026,12,21)
    shards=[list(m.shard_dates(start,end,i,8)) for i in range(8)]
    flat=[d for part in shards for d in part]
    assert len(flat)==(end-start).days+1
    assert len(set(flat))==len(flat)

def test_recovered_date_removed_from_failure_list():
    state={"failed_dates":[{"date":"2024-01-01","error":"timeout"},{"date":"2024-01-02","error":"timeout"}]}
    m.clear_date_failure(state,"2024-01-01")
    assert state["failed_dates"]==[{"date":"2024-01-02","error":"timeout"}]

def test_manifest_counts_include_restored_date_files(tmp_path):
    payload={"domain":"D4_business_technology"}
    with gzip.open(tmp_path/"2024-01-01.jsonl.gz","wt",encoding="utf-8") as f:
        f.write(json.dumps(payload)+"\n")
    total,counts=m.summarize_candidate_files(tmp_path)
    assert total==1
    assert counts["D4_business_technology"]==1


def test_eastmoney_zero_hit_response_is_an_empty_date():
    from io import BytesIO
    payload={"data":{"total_hits":0,"list":[]}}
    rows=m.fetch_eastmoney_notice_records(
        date(2024,3,20),
        opener=lambda request,timeout=30: BytesIO(json.dumps(payload).encode("utf-8")),
    )
    assert rows==[]


def test_eastmoney_record_keeps_code_title_and_raw_payload():
    from io import BytesIO
    item={
        "art_code":"AN202403201234","title":"新产品公告","notice_date":"2024-03-20",
        "codes":[{"ann_type":"A","stock_code":"600000","short_name":"浦发银行"}],
        "columns":[{"column_name":"重大事项"}],
    }
    payload={"data":{"total_hits":1,"list":[item]}}
    rows=m.fetch_eastmoney_notice_records(
        date(2024,3,20),
        opener=lambda request,timeout=30: BytesIO(json.dumps(payload).encode("utf-8")),
    )
    assert len(rows)==1
    assert rows[0]["代码"]=="600000"
    assert rows[0]["公告标题"]=="新产品公告"
    assert rows[0]["公告ID"]=="AN202403201234"
    assert rows[0]["_eastmoney_raw"]==item


def test_only_akshare_missing_code_keyerror_uses_fallback():
    from unittest.mock import patch
    class EmptyAk:
        def stock_notice_report(self,**kwargs): raise KeyError("代码")
    with patch.object(m,"fetch_eastmoney_notice_records",return_value=[]) as fallback:
        assert m.fetch_notice_rows(EmptyAk(),date(2024,3,20))==[]
        fallback.assert_called_once()
    class BrokenAk:
        def stock_notice_report(self,**kwargs): raise KeyError("公告标题")
    try:
        m.fetch_notice_rows(BrokenAk(),date(2024,3,20))
        assert False
    except KeyError as exc:
        assert exc.args==("公告标题",)

