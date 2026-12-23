#!/usr/bin/env python3
"""Resumable CNINFO per-security announcement collector.

Uses topSearch to resolve orgId, then queries CODE,orgId. Pagination ends on
an empty page (totalpages is diagnostic only). Raw rows and source timestamps
are preserved. CNINFO epoch timestamps are candidates, not strict PIT proof.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, random, re, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
SEARCH_URL = "https://www.cninfo.com.cn/new/information/topSearch/query"
PDF_PREFIX = "https://static.cninfo.com.cn/"
MAX_PAGES = 10000


def stable_hash(obj: Any) -> str:
    raw=json.dumps(obj,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def make_session() -> requests.Session:
    s=requests.Session()
    s.headers.update({"User-Agent":"Mozilla/5.0 (compatible; LongXingCNINFOCollector/1.0)",
      "Accept":"application/json, text/plain, */*","Origin":"https://www.cninfo.com.cn",
      "Referer":"https://www.cninfo.com.cn/new/disclosure"})
    return s


def request_json(s: requests.Session, url: str, *, data: dict, timeout: int, attempts: int=5) -> dict:
    last=None
    for n in range(attempts):
        try:
            r=s.post(url,data=data,timeout=timeout)
            r.raise_for_status()
            body=r.json()
            if not isinstance(body,(dict,list)): raise ValueError("JSON response is not an object or list")
            return body
        except Exception as exc:
            last=exc
            if n+1<attempts: time.sleep(min(2**n,16)+random.random())
    raise RuntimeError(f"request failed after {attempts} attempts: {last!r}")


def resolve_org(s: requests.Session, code: str) -> dict:
    code=str(code).zfill(6)
    body=request_json(s,SEARCH_URL,data={"keyWord":code,"maxNum":20},timeout=30)
    # topSearch normally returns a list; tolerate a wrapped response.
    items=body if isinstance(body,list) else body.get("data",[])
    exact=[x for x in items if str(x.get("code","")).zfill(6)==code and x.get("orgId")]
    if not exact: raise RuntimeError(f"orgId not found for {code}")
    # Prefer explicitly A-share records. If multiple exact candidates remain,
    # do not silently bind the security to an arbitrary issuer.
    preferred=[x for x in exact if str(x.get("category","")).strip().lower()=="a股"]
    candidates=preferred or exact
    org_ids={x.get("orgId") for x in candidates}
    if len(org_ids)!=1: raise RuntimeError(f"ambiguous orgId for {code}: {sorted(map(str,org_ids))}")
    return candidates[0]


def fetch_page(s: requests.Session, *, stock_param: str, se_date: str,
               page: int, page_size: int, column: str) -> dict:
    body=request_json(s,QUERY_URL,timeout=40,data={
      "pageNum":page,"pageSize":page_size,"column":column,"tabName":"fulltext",
      "plate":"","stock":stock_param,"searchkey":"","secid":"","category":"",
      "trade":"","seDate":se_date,"sortName":"","sortType":"","isHLtitle":"true"})
    return body


def announcement_version_key(announcement_id: Any, payload_hash: str) -> str:
    identity = str(announcement_id) if announcement_id not in (None, "") else payload_hash
    return f"{identity}:{payload_hash}"


def stored_version_key(record: dict) -> str:
    raw = record.get("raw_payload") or {}
    payload_hash = record.get("raw_payload_hash") or stable_hash(raw)
    return announcement_version_key(record.get("announcement_id") or stable_hash(raw), payload_hash)


def normalize(row: dict, *, code: str, org: dict, captured: str) -> dict:
    ts=row.get("announcementTime")
    iso=None
    if isinstance(ts,(int,float)):
        iso=datetime.fromtimestamp(ts/1000,tz=timezone.utc).isoformat()
    adjunct=row.get("adjunctUrl")
    return {"source_id":"cninfo.hisAnnouncement.query","source_provider":"CNINFO",
      "security_code":row.get("secCode") or code,"security_name":row.get("secName"),
      "org_id":org.get("orgId"),"announcement_id":row.get("announcementId"),
      "title":row.get("announcementTitle"),
      "announcement_type":row.get("announcementTypeName") or row.get("announcementType"),
      "announcement_time_epoch_ms":ts,"source_announcement_time_utc":iso,
      "first_public_at":None,"known_at":None,"adjunct_url":adjunct,
      "pdf_url":PDF_PREFIX+adjunct if adjunct else None,
      "associate_announcement":row.get("associateAnnouncement"),
      "captured_at":captured,"raw_payload_hash":stable_hash(row),"raw_payload":row,
      "quality_status":"cninfo_index_timestamp_unverified","strict_pit_ready":False}


def download_pdf(s: requests.Session, url: str, target: Path) -> dict:
    tmp=target.with_suffix(target.suffix+".part")
    try:
        with s.get(url,stream=True,timeout=60) as r:
            r.raise_for_status()
            ctype=r.headers.get("content-type","").lower()
            first=b""
            digest=hashlib.sha256(); size=0
            with tmp.open("wb") as f:
                for chunk in r.iter_content(1024*128):
                    if not chunk: continue
                    if len(first)<8: first+=chunk[:8-len(first)]
                    f.write(chunk); digest.update(chunk); size+=len(chunk)
        if not first.startswith(b"%PDF-") or size==0:
            tmp.unlink(missing_ok=True)
            return {"status":"invalid_pdf","content_type":ctype,"size":size}
        tmp.replace(target)
        return {"status":"downloaded","content_type":ctype,"size":size,"sha256":digest.hexdigest(),"path":str(target)}
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        return {"status":"failed","error":repr(exc)}


def atomic_json(path: Path, value: dict) -> None:
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)


def collect(code: str, start: str, end: str, out_root: Path, column: str,
            page_size: int, delay: float, pdf_sample: bool, max_pages: int=MAX_PAGES) -> dict:
    if not re.fullmatch(r"\d{6}",code): raise ValueError("code must be six digits")
    for d in (start,end):
        datetime.strptime(d,"%Y-%m-%d")
    if start>end: raise ValueError("start must be <= end")
    out=out_root/code; out.mkdir(parents=True,exist_ok=True)
    data_path=out/f"announcements_{code}_{start}_{end}.jsonl.gz"
    checkpoint=out/"checkpoint.json"; manifest_path=out/"manifest.json"
    empty_state={"completed_pages":[],"seen_ids":[],"seen_version_keys":[],"page_counts":{},"page_fingerprints":{}}
    try:
        state=json.loads(checkpoint.read_text("utf-8")) if checkpoint.exists() else dict(empty_state)
        if not isinstance(state,dict): raise ValueError("checkpoint root must be an object")
    except Exception:
        state=dict(empty_state)
    state.setdefault("page_fingerprints",{})
    # The gzip data file is the source of truth. Never trust a checkpoint that
    # claims pages/IDs were written when the corresponding data file is missing
    # or unreadable; rebuild the archive from source pages instead.
    seen=set(); seen_ids=set()
    if data_path.exists():
        try:
            with gzip.open(data_path,"rt",encoding="utf-8") as saved:
                for line in saved:
                    if not line.strip(): continue
                    record=json.loads(line)
                    raw=record.get("raw_payload") or {}
                    identity=str(record.get("announcement_id") or stable_hash(raw))
                    seen_ids.add(identity)
                    seen.add(stored_version_key(record))
        except Exception:
            data_path.unlink(missing_ok=True)
            state=dict(empty_state)
            seen=set(); seen_ids=set()
    else:
        state=dict(empty_state)
    saved_versions=set(state.get("seen_version_keys",[]))
    saved_ids=set(state.get("seen_ids",[]))
    if (saved_versions and saved_versions != seen) or (not saved_versions and saved_ids and saved_ids != seen_ids):
        state["completed_pages"]=[]
        state["page_fingerprints"]={}
    state["seen_ids"]=sorted(seen_ids)
    state["seen_version_keys"]=sorted(seen)
    completed=set(state.get("completed_pages",[]))
    s=make_session(); captured=datetime.now(timezone.utc).isoformat()
    org=resolve_org(s,code); stock_param=f"{code},{org['orgId']}"
    # CNINFO BJSE column has intermittent HTTP 500s. Empirical fallback for
    # BSE/delisted 8/9/4-prefix securities is SSE; SZSE codes use SZSE.
    if column == "auto":
        actual_column = "szse" if code.startswith(("0", "3")) else "sse"
    else:
        actual_column = column
    try:
        first=fetch_page(s,stock_param=stock_param,se_date=f"{start}~{end}",page=1,page_size=page_size,column=actual_column)
    except Exception:
        if actual_column != "bjse":
            raise
        actual_column = "sse"
        first=fetch_page(s,stock_param=stock_param,se_date=f"{start}~{end}",page=1,page_size=page_size,column=actual_column)
    total=int(first.get("totalAnnouncement") or first.get("totalRecordNum") or first.get("totalRecord") or 0)
    reported_pages=first.get("totalpages")
    rows_written=0; duplicate_count=0; empty_page=None; failed_pages=[]
    pdf_status=[]
    # Append-only gzip stream with page checkpoint. On resume, page 1 may be
    # re-read; stable announcement IDs make that safe.
    mode="at" if data_path.exists() else "wt"
    with gzip.open(data_path,mode,encoding="utf-8") as gz:
        page=1
        while page<=max_pages:
            try:
                body=first if page==1 else fetch_page(s,stock_param=stock_param,
                  se_date=f"{start}~{end}",page=page,page_size=page_size,column=actual_column)
                page_rows=body.get("announcements") or []
                if not isinstance(page_rows,list): raise ValueError("announcements is not a list")
                if not page_rows:
                    empty_page=page
                    break
                page_fingerprint=stable_hash([
                    announcement_version_key(r.get("announcementId"),stable_hash(r))
                    for r in page_rows
                ])
                if state.get("page_fingerprints",{}).get(str(page))==page_fingerprint:
                    # Page was durably written before a crash; don't append twice.
                    page+=1; continue
                for raw in page_rows:
                    payload_hash=stable_hash(raw)
                    identity=str(raw.get("announcementId") or payload_hash)
                    key=announcement_version_key(identity,payload_hash)
                    if key in seen:
                        duplicate_count+=1; continue
                    seen.add(key)
                    seen_ids.add(identity)
                    item=normalize(raw,code=code,org=org,captured=captured)
                    gz.write(json.dumps(item,ensure_ascii=False)+"\n"); rows_written+=1
                    if pdf_sample and not pdf_status and item.get("pdf_url"):
                        name=re.sub(r"[^A-Za-z0-9._-]","_",str(item.get("announcement_id") or key))
                        pdf_status.append(download_pdf(s,item["pdf_url"],out/f"sample_{name}.pdf"))
                gz.flush()
                state.setdefault("page_fingerprints",{})[str(page)]=page_fingerprint
                state["completed_pages"]=sorted(set(state.get("completed_pages",[]))|{page})
                state["seen_ids"]=sorted(seen_ids)
                state["seen_version_keys"]=sorted(seen)
                state["last_page"]=page
                state["updated_at"]=datetime.now(timezone.utc).isoformat()
                atomic_json(checkpoint,state)
                if page==1: total=int(body.get("totalAnnouncement") or body.get("totalRecordNum") or body.get("totalRecord") or total)
                page+=1; time.sleep(max(0,delay))
            except Exception as exc:
                failed_pages.append({"page":page,"error":repr(exc)})
                break
    manifest={"dataset":"cninfo_announcement_history","source":"CNINFO",
      "security_code":code,"org_id":org.get("orgId"),"stock_param":stock_param,
      "column":actual_column,"requested_column":column,"start":start,"end":end,"page_size":page_size,
      "reported_total":total,"reported_totalpages":reported_pages,
      "pages_completed":len(state.get("completed_pages",[])),"last_page":state.get("last_page"),
      "empty_terminating_page":empty_page,"unique_ids_seen":len(seen_ids),
      "unique_source_versions_seen":len(seen),
      "new_rows_this_run":rows_written,"duplicates_this_run":duplicate_count,
      "duplicate_conflict_count":len(seen)-len(seen_ids),
      "failed_pages":failed_pages,"pdf_sample":pdf_status,"captured_at":captured,
      "data_file":str(data_path),"data_file_sha256":hashlib.sha256(data_path.read_bytes()).hexdigest() if data_path.exists() else None,
      "reconciliation":{"unique_vs_reported_total":len(seen)-total,"complete_by_empty_page":empty_page is not None and not failed_pages},
      "strict_pit_ready":False,
      "warning":"announcementTime is retained as a source timestamp candidate; timezone/first-publication semantics are not independently verified."}
    atomic_json(manifest_path,manifest)
    return manifest


def main() -> int:
    p=argparse.ArgumentParser()
    p.add_argument("--code",required=True); p.add_argument("--start",required=True); p.add_argument("--end",required=True)
    p.add_argument("--out",default="artifacts/cninfo-announcements")
    p.add_argument("--column",default="auto",choices=("auto","sse","szse","bjse"))
    p.add_argument("--page-size",type=int,default=30); p.add_argument("--sleep",type=float,default=0.8)
    p.add_argument("--download-pdf-sample",action="store_true"); p.add_argument("--max-pages",type=int,default=MAX_PAGES)
    a=p.parse_args()
    result=collect(a.code,a.start,a.end,Path(a.out),a.column,a.page_size,a.sleep,a.download_pdf_sample,a.max_pages)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["reconciliation"]["complete_by_empty_page"] and not result["failed_pages"] else 2

if __name__=="__main__": raise SystemExit(main())
