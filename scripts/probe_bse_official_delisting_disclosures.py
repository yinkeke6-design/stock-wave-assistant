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
ENDPOINT=BASE+"/disclosureInfoController/companyAnnouncement.do"
KEYWORDS=("终止上市","摘牌")
PAGE_SIZE=50
MAX_PAGES=200
HEADERS={
 "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
 "Referer":LANDING,"Origin":BASE,
 "Accept":"application/json, text/javascript, */*; q=0.01",
 "X-Requested-With":"XMLHttpRequest",
}

def sha256(data:bytes)->str:return hashlib.sha256(data).hexdigest()

def parse_jsonp(raw:str):
 text=raw.strip().removesuffix(";")
 m=re.fullmatch(r"[A-Za-z_$][\w$]*\((.*)\)",text,re.S)
 if m:text=m.group(1)
 try: payload=json.loads(text)
 except json.JSONDecodeError as exc:raise ValueError(f"invalid BSE disclosure JSONP: {raw[:160]!r}") from exc
 if not isinstance(payload,list) or not payload or not isinstance(payload[0],dict):
  raise ValueError("BSE disclosure response has no result object")
 info=payload[0].get("pageList") or payload[0].get("listInfo")
 if not isinstance(info,dict) or not isinstance(info.get("content"),list) or "totalElements" not in info:
  raise ValueError("BSE disclosure response lacks pageList/content/totalElements")
 total=int(info["totalElements"])
 if total<0:raise ValueError("negative BSE disclosure totalElements")
 if not all(isinstance(x,dict) for x in info["content"]):raise ValueError("invalid disclosure row")
 return total,info["content"]

def _new_session():
 s=requests.Session();s.headers.update(HEADERS)
 landing=s.get(LANDING,timeout=20)
 landing.raise_for_status()
 return s

def fetch_page(session,keyword,page):
 form=[
  ("startTime","2000-01-01"),("endTime",datetime.now().date().isoformat()),("isNewThree","1"),("siteId","1"),("page",str(page)),
  ("companyCd",""),("keyword",keyword),("sortfield","xxssdq"),("sorttype","asc"),
  ("xxfcbj[]","2"),
 ]
 for field in ("companyCd","companyName","disclosureTitle","announcementTitle","disclosurePostTitle","destFilePath","publishDate","disclosureCode","xxfcbj","fileExt","xxzrlx"):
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
   first=fetch(keyword,0);total,rows=parse_jsonp(first.decode("utf-8","replace"))
   pages=max(1,math.ceil(total/PAGE_SIZE))
   if pages>MAX_PAGES:raise RuntimeError(f"unsafe BSE disclosure pages={pages}")
   page_hashes=[]
   for page in range(pages):
    raw=first if page==0 else fetch(keyword,page)
    got_total,content=parse_jsonp(raw.decode("utf-8","replace"))
    if got_total!=total:raise RuntimeError(f"BSE disclosure totalElements changed for {keyword!r}: {total}->{got_total}")
    if page>0 and not content:raise RuntimeError(f"empty BSE disclosure page before advertised total: {keyword} page={page}")
    rawpath=rawdir/f"q{KEYWORDS.index(keyword)+1}-page-{page:04d}.json"
    tmp=rawpath.with_suffix(".json.tmp");tmp.write_bytes(raw);tmp.replace(rawpath)
    page_hashes.append({"page":page,"rows":len(content),"sha256":sha256(raw),"path":str(rawpath.relative_to(output))})
    for row in content:
     title=str(row.get("disclosureTitle") or row.get("announcementTitle") or "").strip()
     path=str(row.get("destFilePath") or "").strip()
     published=str(row.get("publishDate") or "").strip()
     code=str(row.get("companyCd") or "").strip()
     if not any(term in title for term in ("终止上市","摘牌")):continue
     key=path or hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
     all_docs[key]={
      "code":code if code.isdigit() and len(code)==6 else None,
      "company_name":str(row.get("companyName") or "").strip(),
      "title":title,"publish_date":published,
      "source_url":BASE+"/"+path.lstrip("/") if path else LANDING,
      "source_field":"publishDate","source_payload_sha256":sha256(raw),
      "source_public_at_verified":bool(published and path),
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
  "source":"Beijing Stock Exchange official market-disclosure endpoint",
  "source_url":ENDPOINT,"source_authenticity_verified":True,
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
