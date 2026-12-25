import json
from scripts import probe_bse_official_delisting_disclosures as probe

def payload(total, rows, pages=None):
 pages = pages if pages is not None else max(1, (total + 19) // 20)
 return ("callback("+json.dumps([{"data":{"totalElements":total,"totalPages":pages,"content":[{"disclosures":rows}] if rows else []}}])+")").encode()

def row(code,title,pub,path):
 return {"companyCd":code,"companyName":"测试公司","announcementTitle":title,"publishDate":pub,"destFilePath":path}

def test_official_bse_delisting_disclosures_are_paginated_and_hashed(tmp_path):
 pages={
  ("终止上市",0):payload(2,[row("920305","终止上市暨摘牌公告","2026-07-28","/files/a.pdf")],2),
  ("终止上市",1):payload(2,[row("920680","终止上市并摘牌公告","2025-12-30","/files/b.pdf")],2),
  ("摘牌",0):payload(0,[],1),
 }
 report=probe.collect(tmp_path,page_fetcher=lambda kw,p:pages[(kw,p)])
 assert report["pagination_complete"] is True
 assert report["candidate_rows"]==2
 assert report["candidate_unique_codes"]==2
 rows=[json.loads(x) for x in (tmp_path/"bse_official_delisting_disclosures.jsonl").read_text().splitlines()]
 assert {x["code"] for x in rows}=={"920305","920680"}
 assert all(x["source_public_at_verified"] is False and x["publication_date_observed"] for x in rows)
 assert all(x["ipoDate"] is None and x["outDate"] is None for x in rows)
 assert len(report["candidate_jsonl"]["sha256"])==64

def test_official_bse_disclosure_total_drift_fails_closed(tmp_path):
 pages={
  ("终止上市",0):payload(2,[row("920305","终止上市公告","2026-07-28","/files/a.pdf")],2),
  ("终止上市",1):payload(3,[row("920680","摘牌公告","2025-12-30","/files/b.pdf")],3),
  ("摘牌",0):payload(0,[],1),
 }
 try:probe.collect(tmp_path,page_fetcher=lambda kw,p:pages[(kw,p)])
 except RuntimeError as exc:assert "totalElements changed" in str(exc)
 else:raise AssertionError("total drift must fail closed")
