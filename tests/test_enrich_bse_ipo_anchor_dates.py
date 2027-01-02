import json
from scripts.enrich_bse_ipo_anchor_dates import enrich

def test_ipo_anchor_pdf_keeps_publication_time_separate_from_ipo_date(tmp_path):
    anchors=tmp_path/"anchors.jsonl"
    anchors.write_text(json.dumps({
        "code":"920305","announcement_id":"IPO-305","announcement_title":"上市公告书",
        "source_public_at":"2021-08-20T02:00:00+00:00","source_public_at_verified":True,
        "document_url":"https://static.cninfo.com.cn/2021/IPO-305.pdf",
        "source_payload_sha256":"a"*64
    },ensure_ascii=False)+"\n",encoding="utf-8")
    report=enrich(anchors,tmp_path/"out",downloader=lambda _:b"%PDF-test",
        pdf_reader=lambda _:( "本公司股票将于2021年8月26日在北京证券交易所上市交易",1),
        extractor=lambda text:{"ipoDate":"2021-08-26","ipoDate_verified":True,
            "ipoDate_evidence":[{"date":"2021-08-26","evidence":text}]})
    row=json.loads((tmp_path/"out/bse_ipo_anchor_dates.jsonl").read_text().splitlines()[0])
    assert report["rows_with_verified_ipoDate"]==1
    assert row["ipoDate"]=="2021-08-26"
    assert row["source_public_at"]=="2021-08-20T02:00:00+00:00"
    assert row["source_public_at_verified"] is True
    assert row["source_pdf_sha256"] and len(row["source_pdf_sha256"])==64

def test_ipo_anchor_non_cninfo_url_fails_closed(tmp_path):
    anchors=tmp_path/"anchors.jsonl"
    anchors.write_text(json.dumps({"code":"920305","document_url":"https://evil.invalid/x.pdf"})+"\n")
    report=enrich(anchors,tmp_path/"out",downloader=lambda _:b"%PDF-test")
    assert report["rows_with_verified_ipoDate"]==0
    assert len(report["errors"])==1
