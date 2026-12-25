#!/usr/bin/env python3
"""Resolve official CNINFO IPO-date evidence for every current BSE issuer."""
from __future__ import annotations
import argparse, csv, hashlib, json, os, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import requests

try:
    from .probe_cninfo_bse_ipo_anchors import resolve_org_id, fetch_page, publication_time
    from .enrich_bse_delisted_candidate_dates import download_pdf, _read_pdf, extract_ipo_date
except ImportError:
    from probe_cninfo_bse_ipo_anchors import resolve_org_id, fetch_page, publication_time
    from enrich_bse_delisted_candidate_dates import download_pdf, _read_pdf, extract_ipo_date

SEARCH_KEY = "上市公告书"
ANCHOR_TERMS = ("上市公告书", "上市公告", "首次公开发行", "公开发行股票并在北京证券交易所上市")
MAX_PAGES_PER_ISSUER = 3
DEFAULT_WORKERS = 4

def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def atomic_write(path: Path, raw: bytes) -> None:
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_bytes(raw)
    with tmp.open("rb") as stream: os.fsync(stream.fileno())
    tmp.replace(path)

def collect(current_csv: Path, output: Path, org_resolver=resolve_org_id,
            page_fetcher=fetch_page, downloader=download_pdf, extractor=extract_ipo_date,
            pdf_reader=_read_pdf, max_workers: int=DEFAULT_WORKERS) -> dict:
    if max_workers<1 or max_workers>8: raise ValueError("max_workers must be between 1 and 8")
    output.mkdir(parents=True, exist_ok=True)
    raw_dir=output/"raw-pages"; raw_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir=output/"raw-pdfs"; pdf_dir.mkdir(parents=True, exist_ok=True)
    with current_csv.open(encoding="utf-8-sig", newline="") as stream:
        current=list(csv.DictReader(stream))
    issuers={}
    for row in current:
        code=str(row.get("code") or "").strip().zfill(6)
        if len(code)==6 and code.isdigit():
            if code in issuers: raise ValueError(f"duplicate current BSE code: {code}")
            issuers[code]=str(row.get("name") or "")
    if not issuers: raise ValueError("current BSE roster is empty")

    checkpoint_path=output/"checkpoint.json"
    results_path=output/"bse_current_ipo_dates.jsonl"
    checkpoint=json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    current_roster_hash=sha256(current_csv.read_bytes())
    prior_roster_hash=checkpoint.get("current_roster_input_sha256")
    if prior_roster_hash and prior_roster_hash!=current_roster_hash:
        raise ValueError("current BSE roster input changed; refusing to reuse stale IPO checkpoint")
    completed=set(checkpoint.get("completed_codes",[]))
    page_hashes=list(checkpoint.get("page_payloads",[]))
    results={}
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item=json.loads(line);results[str(item["code"])]=item
    errors={str(x.get("code")):x for x in checkpoint.get("errors",[]) if x.get("code")}

    def persist():
        body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(results.values(),key=lambda x:x["code"])).encode()
        atomic_write(results_path,body)
        state={"schema":"longxing.bse-current-ipo-checkpoint.v1","completed_codes":sorted(completed),
               "page_payloads":sorted(page_hashes,key=lambda x:(x["code"],x["page"])),"errors":list(errors.values()),
               "current_roster_input_sha256":current_roster_hash}
        atomic_write(checkpoint_path,(json.dumps(state,ensure_ascii=False,indent=2)+"\n").encode())

    def process_one(code: str, name: str):
        local_hashes=[]
        session=requests.Session()
        session.headers.update({"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/new/disclosure/stock","X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"})
        try:
            org_id=org_resolver(session,code)
            selected=None
            pages_seen=0
            for page in range(1,MAX_PAGES_PER_ISSUER+1):
                payload=page_fetcher(session,code,org_id,page,SEARCH_KEY)
                rows=payload.get("announcements") or []
                raw=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
                raw_path=raw_dir/f"{code}-page-{page:03d}.json"
                atomic_write(raw_path,raw)
                local_hashes.append({"code":code,"page":page,"rows":len(rows),"sha256":sha256(raw),"path":str(raw_path.relative_to(output))})
                pages_seen=page
                for item in rows:
                    title=str(item.get("announcementTitle") or "")
                    if any(term in title for term in ANCHOR_TERMS) and not any(term in title for term in ("定向发行","增发","再融资","新增股份")) and item.get("adjunctUrl") and item.get("announcementId"):
                        selected=item
                        break
                if selected: break
                total=payload.get("totalRecord")
                if total is not None:
                    try:
                        if page*30>=int(total): break
                    except (TypeError,ValueError): pass
                if not rows or len(rows)<30: break
                time.sleep(0.12)
            if not selected:
                row={"code":code,"name":name,"status":"ipo_anchor_not_found_within_search_cap","pages_fetched":pages_seen,
                     "ipoDate":None,"ipoDate_verified":False,"source_public_at":None,"source_public_at_verified":False}
                return code,row,local_hashes,None,True
            aid=str(selected["announcementId"])
            url="https://static.cninfo.com.cn/"+str(selected["adjunctUrl"]).lstrip("/")
            pdf=downloader(url)
            pdf_text,pdf_pages=pdf_reader(pdf)
            parsed=extractor(pdf_text)
            pub=publication_time(selected)
            row={
                "code":code,"name":name,"status":"anchor_found","announcement_id":aid,
                "announcement_title":str(selected.get("announcementTitle") or ""),
                "ipoDate":parsed.get("ipoDate"),"ipoDate_verified":parsed.get("ipoDate_verified") is True,
                "ipoDate_evidence":parsed.get("ipoDate_evidence") or [],
                "source_public_at":pub,"source_public_at_verified":bool(pub),
                "source_field":"announcementTime","source_publication_evidence":{
                    "published_at":pub,"document_id":aid,"source_field":"announcementTime",
                    "publisher":"cninfo","url":url,"source_payload_path":str(raw_path.relative_to(output)),
                    "source_payload_sha256":local_hashes[-1]["sha256"]
                },
                "source_url":url,"source_pdf_sha256":sha256(pdf),"source_pdf_bytes":len(pdf),
                "source_pdf_pages":pdf_pages,"source_pdf_path":f"raw-pdfs/{code}-{aid}.pdf",
                "search_key":SEARCH_KEY,"search_pages_fetched":pages_seen
            }
            atomic_write(output/row["source_pdf_path"],pdf)
            return code,row,local_hashes,None,True
        except Exception as exc:
            error={"code":code,"error":f"{type(exc).__name__}: {exc}"}
            row={"code":code,"name":name,"status":"error","error":str(exc),"ipoDate":None,
                 "ipoDate_verified":False,"source_public_at":None,"source_public_at_verified":False}
            return code,row,local_hashes,error,False
        finally:
            session.close()

    pending=[(code,name) for code,name in sorted(issuers.items()) if code not in completed]
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures={pool.submit(process_one,code,name):(code,name) for code,name in pending}
        for future in as_completed(futures):
            code,row,local_hashes,error,is_complete=future.result()
            page_hashes=[x for x in page_hashes if x.get("code")!=code]
            page_hashes.extend(local_hashes)
            results[code]=row
            if is_complete:
                completed.add(code);errors.pop(code,None)
            else:
                errors[code]=error
            persist()

    for code,name in issuers.items():
        results.setdefault(code,{"code":code,"name":name,"status":"not_attempted","ipoDate":None,"ipoDate_verified":False,
                                 "source_public_at":None,"source_public_at_verified":False})
    body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(results.values(),key=lambda x:x["code"])).encode()
    atomic_write(results_path,body)
    verified=sum(bool(x.get("ipoDate_verified") is True and x.get("source_public_at_verified") is True and x.get("source_pdf_sha256")) for x in results.values())
    manifest={
        "schema":"longxing.bse-current-ipo-dates.v1","source":"CNINFO official issuer announcement search and official PDF",
        "current_roster_input_sha256":current_roster_hash,"current_roster_rows":len(issuers),
        "results":len(results),"completed_codes":len(completed),"rows_with_verified_ipoDate_and_publication":verified,
        "rows_missing_verified_ipoDate":len(issuers)-sum(x.get("ipoDate_verified") is True for x in results.values()),
        "rows_missing_publication_timestamp":len(issuers)-sum(x.get("source_public_at_verified") is True for x in results.values()),
        "search_key":SEARCH_KEY,"max_pages_per_issuer":MAX_PAGES_PER_ISSUER,"workers":max_workers,
        "errors":list(errors.values()),"page_payloads":sorted(page_hashes,key=lambda x:(x["code"],x["page"])),
        "checkpoint":{"path":"checkpoint.json","completed_codes":len(completed),"sha256":sha256(checkpoint_path.read_bytes()) if checkpoint_path.exists() else None},
        "coverage_complete":len(results)==len(issuers) and len(completed)==len(issuers) and verified==len(issuers) and not errors,
        "output_jsonl":{"path":"bse_current_ipo_dates.jsonl","rows":len(results),"sha256":sha256(body)},
        "limitation":"Targeted search is bounded to three pages per issuer. Issuers without an explicit official IPO date remain UNKNOWN; a complete current roster does not establish completeness of all historical/delisted issuers."
    }
    atomic_write(output/"bse_current_ipo_dates_manifest.json",(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode())
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--current-csv",required=True)
    parser.add_argument("--output",required=True)
    parser.add_argument("--workers",type=int,default=DEFAULT_WORKERS)
    args=parser.parse_args()
    report=collect(Path(args.current_csv),Path(args.output),max_workers=args.workers)
    return 0 if report["coverage_complete"] else 1

if __name__=="__main__":
    raise SystemExit(main())
