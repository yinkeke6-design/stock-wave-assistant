import json
from scripts import probe_bse_official_delisting_disclosures as probe

def payload(total, rows, pages=None):
 pages = pages if pages is not None else max(1, (total + 19) // 20)
 return ("callback("+json.dumps([{"data":{"totalElements":total,"totalPages":pages,"content":[{"disclosures":rows}] if rows else []}}])+")").encode()

def row(code,title,pub,path):
 return {"companyCd":code,"companyName":"测试公司","announcementTitle":title,"publishDate":pub,"destFilePath":path}

def empty_queries():
 return {(keyword,0):payload(0,[],1) for keyword in probe.KEYWORDS}

def test_official_bse_delisting_disclosures_searches_broader_terms_and_hashes(tmp_path):
 pages=empty_queries()
 pages[("终止上市",0)]=payload(2,[row("920305","终止上市暨摘牌公告","2026-07-28","/files/a.pdf")],2)
 pages[("终止上市",1)]=payload(2,[row("920680","终止上市并摘牌公告","2025-12-30","/files/b.pdf")],2)
 pages[("退市",0)]=payload(1,[row("920305","关于公司股票退市的公告","2026-07-29","/files/c.pdf")],1)
 report=probe.collect(tmp_path,page_fetcher=lambda kw,p:pages[(kw,p)])
 assert report["pagination_complete"] is True
 assert report["candidate_rows"]==3
 assert report["candidate_unique_codes"]==2
 rows=[json.loads(x) for x in (tmp_path/"bse_official_delisting_disclosures.jsonl").read_text().splitlines()]
 assert {x["code"] for x in rows}=={"920305","920680"}
 assert all(x["source_public_at_verified"] is False and x["publication_date_observed"] for x in rows)
 assert all(x["ipoDate"] is None and x["outDate"] is None for x in rows)
 assert len(report["candidate_jsonl"]["sha256"])==64
 assert set(probe.KEYWORDS)=={"终止上市","摘牌","退市","终止挂牌","退市整理"}

def test_official_bse_disclosure_total_drift_fails_closed(tmp_path):
 pages=empty_queries()
 pages[("终止上市",0)]=payload(2,[row("920305","终止上市公告","2026-07-28","/files/a.pdf")],2)
 pages[("终止上市",1)]=payload(3,[row("920680","摘牌公告","2025-12-30","/files/b.pdf")],3)
 try:probe.collect(tmp_path,page_fetcher=lambda kw,p:pages[(kw,p)])
 except RuntimeError as exc:assert "pagination changed" in str(exc)
 else:raise AssertionError("total drift must fail closed")


def test_official_bse_disclosure_pages_resume_from_verified_cache(tmp_path):
    pages=empty_queries()
    pages[("终止上市",0)]=payload(41,[row("920305","终止上市公告","2026-07-28","/files/a.pdf")],3)
    pages[("终止上市",1)]=payload(41,[row("920680","摘牌公告","2025-12-30","/files/b.pdf")],3)
    calls=[]
    def interrupted(keyword,page):
        calls.append((keyword,page))
        if keyword=="终止上市" and page==2:
            raise TimeoutError("simulated Actions timeout")
        return pages[(keyword,page)]
    try:
        probe.collect(tmp_path,page_fetcher=interrupted)
    except TimeoutError:
        pass
    else:
        raise AssertionError("first attempt must stop at simulated timeout")
    assert (tmp_path/"bse-disclosure-pages/q1-page-0001.json").is_file()
    calls.clear()
    def resumed(keyword,page):
        calls.append((keyword,page))
        if keyword=="终止上市" and page==1:
            raise AssertionError("verified cached page must not be fetched again")
        if keyword=="终止上市" and page==2:
            return payload(41,[row("920999","退市公告","2024-01-01","/files/c.pdf")],3)
        return pages[(keyword,page)]
    report=probe.collect(tmp_path,page_fetcher=resumed)
    assert report["pagination_complete"] is True
    assert ("终止上市",1) not in calls
    assert ("终止上市",2) in calls
