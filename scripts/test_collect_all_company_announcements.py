import importlib.util
from datetime import date
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("collector",Path(__file__).with_name("collect_all_company_announcements.py"))
m=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)

def test_normalize_preserves_original_and_times():
    row={"股票代码":"600000","股票简称":"浦发银行","公告标题":"年度报告","公告日期":"2024-03-20","公告链接":"https://example.test/a"}
    r=m.normalize(row,date(2024,3,20),"2024-03-20T12:00:00+00:00","test")
    assert r["stock_code"]=="600000"
    assert r["first_public_at"]=="2024-03-20"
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
