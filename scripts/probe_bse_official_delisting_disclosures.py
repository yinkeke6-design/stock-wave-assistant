#!/usr/bin/env python3
"""Acquire BSE official market-disclosure search results for delisting evidence.

The result is a disclosure evidence set, not automatically a complete issuer
master. IPO/out dates remain UNKNOWN unless the official row supplies them.
"""
from __future__ import annotations
import argparse, hashlib, json, math, re, time
from pathlib import Path
from datetime import datetime
from urllib.parse import urlencode
import requests

BASE="https://www.bse.cn"
LANDING=BASE+"/disclosure/announcement.html"
ENDPOINT=BASE+"/disclosureInfoController/initDisclosureList.do"
KEYWORDS=("终止上市","摘牌","退市","终止挂牌","退市整理")
PAGE_SIZE=20
MAX_PAGES=1000
HEADERS={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
 "Referer":LANDING,"Origin":BASE,
 "Accept":"application/json, text/javascript, */*; q=0.01",
 "X-Requested-With":"XMLHttpRequest",
}

def sha256(data:bytes)->str:return hashlib.sha256(data).hexdigest()

def parse_jsonp(raw:str):
 text=raw.strip().removesuffix(";")
 if "(" in text and text.endswith(")"):
  text=text[text.find("(")+1:-1]
 try: payload=json.loads(text)
 except json.JSONDecodeError as exc:raise ValueError(f"invalid BSE disclosure JSONP: {raw[:160]!r}") from exc
 if isinstance(payload,list) and payload and isinstance(payload[0],dict):
  payload=payload[0]
 if not isinstance(payload,dict):
  raise ValueError(f"BSE disclosure response has no result object: {raw[:500]!r}")
 data=payload.get("data")
 if not isinstance(data,dict) or not isinstance(data.get("content"),list) or "totalElements" not in data:
  raise ValueError("BSE disclosure response lacks data/content/totalElements")
 total=int(data["totalElements"])
 pages=int(data.get("totalPages") or max(1,math.ceil(total/PAGE_SIZE)))
 if total<0 or pages<0:raise ValueError("negative BSE disclosure pagination metadata")
 rows=[]
 for block in data["content"]:
  if not isinstance(block,dict):raise ValueError("invalid disclosure block")
  disclosures=block.get("disclosures") or []
  if not isinstance(disclosures,list) or not all(isinstance(x,dict) for x in disclosures):
   raise ValueError("invalid disclosure rows")
  rows.extend(disclosures)
 return total,rows,pages

def _new_session():
 s=requests.Session();s.headers.update(HEADERS)
 landing=s.get(LANDING,timeout=20)
 landing.raise_for_status()
 return s

def fetch_page(session,keyword,page):
 form=[
  ("siteId","6"),("flag","0"),("page",str(page)),("companyCd",""),
  ("isNewThree","1"),("keyword",keyword),
  ("date","2000-01-01 ~ "+datetime.now().date().isoformat()),
  ("startTime","2000-01-01"),("endTime",datetime.now().date().isoformat()),
  ("xxfcbj[]","2"),("sortfield","xxssdq"),("sorttype","asc"),
 ]
 for field in ("companyCd","companyName","disclosureTitle","disclosurePostTitle","destFilePath","publishDate","xxfcbj","fileExt","xxzrlx"):
  form.append(("needFields[]",field))
 callback=f"jQueryLongxing{int(time.time()*1000)}{page}"
 r=session.post(ENDPOINT,params={"callback":callback},data=form,timeout=25,allow_redirects=False)
 if r.status_code in (301,302,307,308):
  raise RuntimeError(f"BSE disclosure endpoint redirect HTTP {r.status_code}; refusing arbitrary redirect")
 r.raise_for_status()
 return r.content

def collect(output:Path,page_fetcher=None):
 output.mkdir(parents=True,exist_ok=True)
 rawdir=output/"bse-disclosure-pages";rawdir.mkdir(parents=True,exist_ok=True)
 session=None
 if page_fetcher is None:session=_new_session()
 fetch=page_fetcher or (lambda kw,p:fetch_page(session,kw,p))
 all_docs={};reports=[];errors=[]
 try:
  for keyword in KEYWORDS:
   first=fetch(keyword,0)
   (output/("first-response-"+str(KEYWORDS.index(keyword))+".txt")).write_text(first.decode("utf-8","replace"),encoding="utf-8")
   total,rows,pages=parse_jsonp(first.decode("utf-8","replace"))
   if pages>MAX_PAGES:raise RuntimeError(f"unsafe BSE disclosure pages={pages}")
   page_hashes=[]
   for page in range(pages):
    raw_path=rawdir/f"q{KEYWORDS.index(keyword)+1}-page-{page:04d}.json"
    # Durable page cache: a workflow timeout must not discard already fetched
    # official pages. Reuse only bytes whose payload still matches current
    # pagination metadata; otherwise fetch and atomically replace the page.
    if page==0:
     raw=first
    elif raw_path.is_file():
     cached=raw_path.read_bytes()
     try:
      cached_total,cached_rows,cached_pages=parse_jsonp(cached.decode("utf-8","replace"))
      if cached_total==total and cached_pages==pages:
       raw=cached
      else:
       raw=fetch(keyword,page)
     except Exception:
      raw=fetch(keyword,page)
    else:
     raw=fetch(keyword,page)
    got_total,content,got_pages=parse_jsonp(raw.decode("utf-8","replace"))
    if got_total!=total or got_pages!=pages:raise RuntimeError(f"BSE disclosure pagination changed for {keyword!r}: total/pages {(total,pages)}->{(got_total,got_pages)}")
    if page>0 and not content:raise RuntimeError(f"empty BSE disclosure page before advertised total: {keyword} page={page}")
    tmp=raw_path.with_suffix(".json.tmp");tmp.write_bytes(raw);tmp.replace(raw_path)
    page_hashes.append({"page":page,"rows":len(content),"sha256":sha256(raw),"path":str(raw_path.relative_to(output))})
    for row in content:
     title=str(row.get("disclosureTitle") or row.get("announcementTitle") or "").strip()
     path=str(row.get("destFilePath") or "").strip()
     published=str(row.get("publishDate") or "").strip()
     code=str(row.get("companyCd") or "").strip()
     if not any(term in title for term in ("终止上市","摘牌","退市","终止挂牌")):continue
     key=path or hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
     all_docs[key]={
      "code":code if code.isdigit() and len(code)==6 else None,
      "company_name":str(row.get("companyName") or "").strip(),
      "title":title,"publish_date":published,
      "source_url":BASE+"/"+path.lstrip("/") if path else LANDING,
      "source_field":"publishDate","source_payload_sha256":sha256(raw),
      "publication_date_observed":bool(published),"source_public_at_verified":False,
      "ipoDate":None,"outDate":None,
     }
    if page+1<pages:time.sleep(0.15)
   reports.append({"keyword":keyword,"reported_total":total,"pages_expected":pages,"pages_fetched":len(page_hashes),"rows_fetched":sum(x["rows"] for x in page_hashes),"pagination_complete":len(page_hashes)==pages,"page_payloads":page_hashes})
 finally:
  if session is not None:session.close()
 rows=sorted(all_docs.values(),key=lambda x:(x["code"] or "",x["publish_date"],x["title"]))
 body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in rows).encode()
 (output/"bse_official_delisting_disclosures.jsonl").write_bytes(body)
 manifest={
  "schema":"longxing.bse-official-delisting-disclosures.v1",
  "source":"Beijing Stock Exchange official initDisclosureList endpoint",
  "source_url":ENDPOINT,"source_authenticity_verified":True,"page_size":PAGE_SIZE,"date_filter_status":"best_effort_unverified",
  "query_reports":reports,"candidate_rows":len(rows),
  "candidate_unique_codes":len({x["code"] for x in rows if x["code"]}),
  "candidate_rows_with_publication_date":sum(bool(x["publish_date"]) for x in rows),
  "pagination_complete":bool(reports) and all(x["pagination_complete"] for x in reports),
  "historical_identity_complete":False,"coverage_complete":False,
  "candidate_jsonl":{"path":"bse_official_delisting_disclosures.jsonl","rows":len(rows),"sha256":sha256(body)},
  "limitation":"Official delisting-related disclosure candidates only. Publication date is not the effective delisting date; IPO/out dates and completeness of all historical issuers are not asserted."
 }
 (output/"bse_official_delisting_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 return manifest

def main():
 p=argparse.ArgumentParser();p.add_argument("--output",default="artifacts/market-breadth/bse-current");a=p.parse_args()
 try:r=collect(Path(a.output))
 except Exception as e:print(f"BSE official disclosure probe failed: {type(e).__name__}: {e}");return 1
 print(json.dumps(r,ensure_ascii=False,indent=2));return 0 if r["pagination_complete"] else 1
if __name__=="__main__":raise SystemExit(main())
