import csv
import json
from pathlib import Path

from scripts.probe_bse_current_ipo_dates import collect


def test_collect_verifies_current_issuer_ipo_dates_and_preserves_source_evidence(tmp_path):
    current=tmp_path/"current.csv"
    with current.open("w",newline="",encoding="utf-8") as stream:
        writer=csv.DictWriter(stream,fieldnames=["code","name","list_date"])
        writer.writeheader()
        writer.writerow({"code":"920001","name":"测试股份","list_date":"2021-11-15"})

    def resolve(_session,code):
        assert code=="920001"
        return "ORG001"

    def fetch(_session,code,org,page,searchkey):
        assert (code,org,page,searchkey)==("920001","ORG001",1,"")
        return {"totalRecord":1,"announcements":[{
            "announcementId":"ANN001","announcementTitle":"北京证券交易所上市公告书",
            "announcementTime":1760000000000,"adjunctUrl":"2026/10/01/ANN001.pdf"
        }]}

    def download(url):
        assert url.endswith("ANN001.pdf")
        return b"%PDF-test-payload"

    def read_pdf(_raw):
        return "本公司股票将于2021年11月15日在北京证券交易所上市",1

    def extract(_text):
        return {"ipoDate":"2021-11-15","ipoDate_verified":True,
                "ipoDate_evidence":[{"date":"2021-11-15","evidence":"official PDF text"}]}

    report=collect(current,tmp_path/"out",org_resolver=resolve,page_fetcher=fetch,
                   downloader=download,extractor=extract,pdf_reader=read_pdf)
    rows=[json.loads(x) for x in (tmp_path/"out"/"bse_current_ipo_dates.jsonl").read_text().splitlines()]
    assert report["coverage_complete"] is True
    assert report["rows_with_verified_ipoDate_and_publication"]==1
    assert rows[0]["ipoDate"]=="2021-11-15"
    assert rows[0]["source_public_at_verified"] is True
    assert rows[0]["source_publication_evidence"]["document_id"]=="ANN001"
    assert len(rows[0]["source_pdf_sha256"])==64
    assert (tmp_path/"out"/rows[0]["source_pdf_path"]).read_bytes()==b"%PDF-test-payload"


def test_missing_ipo_anchor_fails_closed(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920002,缺失股份,2021-11-15\n",encoding="utf-8")
    report=collect(current,tmp_path/"out",org_resolver=lambda *_:"ORG",
                   page_fetcher=lambda *_:{"totalRecord":0,"announcements":[]})
    assert report["coverage_complete"] is False
    assert report["rows_missing_verified_ipoDate"]==1


def test_completed_issuer_checkpoint_is_resumed_without_refetch(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920003,续跑股份,2021-11-15\n",encoding="utf-8")
    out=tmp_path/"out"
    calls={"resolve":0}
    def resolve(*_):
        calls["resolve"]+=1
        return "ORG"
    def fetch(*_):
        return {"totalRecord":0,"announcements":[]}
    first=collect(current,out,org_resolver=resolve,page_fetcher=fetch)
    assert first["completed_codes"]==1
    assert calls["resolve"]==1
    second=collect(current,out,org_resolver=lambda *_: (_ for _ in ()).throw(AssertionError("must resume")),
                   page_fetcher=lambda *_: (_ for _ in ()).throw(AssertionError("must resume")))
    assert second["completed_codes"]==1
    assert second["results"]==1


def test_cninfo_total_pages_underreport_does_not_skip_final_ipo_page(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920004,末页股份,2021-11-15\n",encoding="utf-8")
    seen=[]
    def fetch(_session,code,org,page,searchkey):
        seen.append(page)
        rows=[{"announcementId":f"NO-{i}","announcementTitle":"普通公告"} for i in range(30)]
        if page==2:
            rows=[{"announcementId":"IPO-LAST","announcementTitle":"北京证券交易所上市公告书",
                   "announcementTime":1760000000000,"adjunctUrl":"2026/10/01/IPO-LAST.pdf"}]
        return {"totalRecord":31,"totalPages":1,"announcements":rows}
    report=collect(current,tmp_path/"out",org_resolver=lambda *_:"ORG",
                   page_fetcher=fetch,downloader=lambda _:b"%PDF-last-page",
                   pdf_reader=lambda _:("股票于2021年11月15日在北京证券交易所上市",1),
                   extractor=lambda _text:{"ipoDate":"2021-11-15","ipoDate_verified":True,
                                            "ipoDate_evidence":[{"date":"2021-11-15","evidence":"PDF"}]})
    rows=[json.loads(x) for x in (tmp_path/"out"/"bse_current_ipo_dates.jsonl").read_text().splitlines()]
    assert seen==[1,2]
    assert rows[0]["ipoDate_verified"] is True
    assert rows[0]["reported_total_records"]==31
    assert report["coverage_complete"] is True


def test_cninfo_underreported_total_record_does_not_skip_a_full_page_successor(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920004,末页股份,2021-11-15\n",encoding="utf-8")
    seen=[]
    def fetch(_session,code,org,page,searchkey):
        seen.append(page)
        if page==1:
            rows=[{"announcementId":f"NO-{i}","announcementTitle":"普通公告"} for i in range(30)]
        else:
            rows=[{"announcementId":"IPO-LAST","announcementTitle":"北京证券交易所上市公告书",
                   "announcementTime":1760000000000,"adjunctUrl":"2026/10/01/IPO-LAST.pdf"}]
        return {"totalRecord":30,"totalPages":1,"announcements":rows}
    report=collect(current,tmp_path/"out",org_resolver=lambda *_:"ORG",
                   page_fetcher=fetch,downloader=lambda _:b"%PDF-last-page",
                   pdf_reader=lambda _:("股票于2021年11月15日在北京证券交易所上市",1),
                   extractor=lambda _text:{"ipoDate":"2021-11-15","ipoDate_verified":True,
                                            "ipoDate_evidence":[{"date":"2021-11-15","evidence":"PDF"}]})
    rows=[json.loads(x) for x in (tmp_path/"out"/"bse_current_ipo_dates.jsonl").read_text().splitlines()]
    assert seen==[1,2]
    assert rows[0]["ipoDate_verified"] is True
    assert report["coverage_complete"] is True


def test_refinancing_listing_documents_are_not_accepted_as_initial_ipo_anchors(tmp_path):
    from scripts.probe_bse_current_ipo_dates import is_initial_bse_listing_title
    assert is_initial_bse_listing_title("首次公开发行股票并在北京证券交易所上市公告书")
    assert not is_initial_bse_listing_title("向特定对象发行股票上市公告书")
    assert not is_initial_bse_listing_title("上市保荐书")
    assert not is_initial_bse_listing_title("关于公司2026年度向特定对象发行股票的上市公告书")
