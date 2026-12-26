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

SEARCH_KEY = ""
ANCHOR_TERMS = ("首次公开发行", "公开发行股票并在北京证券交易所上市", "北京证券交易所上市公告书", "北交所上市公告书")
EXCLUDE_TERMS = ("向特定对象发行", "向不特定对象发行", "向特定投资者发行", "上市保荐书",
                 "再融资", "定向发行", "配股", "可转换公司债券", "发行股份购买资产",
                 "超额配售", "实施情况", "提示性公告", "发行结果公告", "法律意见", "核查意见")

def is_initial_bse_listing_title(title: str) -> bool:
    """Reject financing/listing-admission documents that are not the issuer's initial BSE listing."""
    normalized = str(title or "").replace("<em>", "").replace("</em>", "").strip()
    return (any(term in normalized for term in ANCHOR_TERMS)
            and not any(term in normalized for term in EXCLUDE_TERMS))
MAX_PAGES_PER_ISSUER = 40
DEFAULT_WORKERS = 6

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
    if max_workers<1 or max_workers>10: raise ValueError("max_workers must be between 1 and 10")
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
    page_hashes_by_code={}
    for item in page_hashes:page_hashes_by_code.setdefault(str(item.get("code")),[]).append(item)
    for code in list(completed):
        row=results.get(code);page_items=page_hashes_by_code.get(code,[])
        expected_pages=(row or {}).get("search_pages_fetched",(row or {}).get("pages_fetched",0))
        integrity_ok=bool(row) and expected_pages>0 and len(page_items)==expected_pages
        if integrity_ok:
            for page_item in page_items:
                raw_path=output/str(page_item.get("path") or "__missing__")
                try:
                    if not raw_path.is_file() or sha256(raw_path.read_bytes())!=page_item.get("sha256"):
                        integrity_ok=False;break
                except OSError:
                    integrity_ok=False;break
        if integrity_ok and row.get("status")=="anchor_found":
            pdf_path=output/str(row.get("source_pdf_path") or "__missing__")
            try:
                integrity_ok=pdf_path.is_file() and sha256(pdf_path.read_bytes())==row.get("source_pdf_sha256")
            except OSError:
                integrity_ok=False
        if not integrity_ok:
            completed.discard(code);results.pop(code,None)
            page_hashes=[x for x in page_hashes if str(x.get("code"))!=code]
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
        attempts=[]
        session=requests.Session()
        session.headers.update({"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/new/disclosure/stock","X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"})
        try:
            org_id=org_resolver(session,code)
            selected=None
            selected_parsed=None
            selected_pdf=None
            selected_pdf_pages=None
            selected_page_path=None
            pages_seen=0
            fetched=0
            total_pages=None
            expected_records=None
            search_complete=False
            for page in range(1,MAX_PAGES_PER_ISSUER+1):
                payload=page_fetcher(session,code,org_id,page,SEARCH_KEY)
                rows=payload.get("announcements") or []
                fetched+=len(rows)
                raw=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
                raw_path=raw_dir/f"{code}-page-{page:03d}.json"
                atomic_write(raw_path,raw)
                local_hashes.append({"code":code,"page":page,"rows":len(rows),"sha256":sha256(raw),"path":str(raw_path.relative_to(output))})
                pages_seen=page
                try:
                    value=payload.get("totalPages")
                    if value is not None: total_pages=int(value)
                except (TypeError,ValueError): total_pages=None
                try:
                    value=payload.get("totalRecord")
                    if value is not None: expected_records=int(value)
                except (TypeError,ValueError): expected_records=None
                for item in rows:
                    title=str(item.get("announcementTitle") or "").strip()
                    if not is_initial_bse_listing_title(title):
                        continue
                    if not item.get("adjunctUrl") or not item.get("announcementId"):
                        continue
                    aid=str(item["announcementId"])
                    url="https://static.cninfo.com.cn/"+str(item["adjunctUrl"]).lstrip("/")
                    try:
                        pdf=downloader(url)
                        pdf_text,pdf_pages=pdf_reader(pdf)
                        parsed=extractor(pdf_text)
                        attempts.append({"announcement_id":aid,"title":title,"ipoDate":parsed.get("ipoDate"),
                                         "ipoDate_verified":parsed.get("ipoDate_verified") is True,
                                         "pdf_sha256":sha256(pdf),"pages":pdf_pages})
                        if parsed.get("ipoDate_verified") is True and parsed.get("ipoDate"):
                            selected=item;selected_parsed=parsed;selected_pdf=pdf;selected_pdf_pages=pdf_pages
                            selected_page_path=str(raw_path.relative_to(output))
                            break
                    except Exception as exc:
                        attempts.append({"announcement_id":aid,"title":title,"error":f"{type(exc).__name__}: {exc}"})
                if selected: break
                # CNINFO totalPages can under-report: e.g. totalRecord=537 but totalPages=17
                # while 18 pages of 30 are required. Trust the record count when available.
                if expected_records is not None:
                    if not rows or len(rows)<30:
                        search_complete=fetched>=expected_records
                        break
                else:
                    if total_pages is not None and page>=total_pages and (not rows or len(rows)<30):
                        search_complete=True;break
                    if not rows or len(rows)<30:
                        search_complete=True;break
                time.sleep(0.08)
            if not selected:
                status="ipo_anchor_not_found" if search_complete else "search_cap_reached"
                row={"code":code,"name":name,"status":status,"pages_fetched":pages_seen,
                     "reported_total_pages":total_pages,"reported_total_records":expected_records,
                     "pagination_complete":search_complete,"rows_fetched":fetched,"candidate_attempts":attempts,
                     "ipoDate":None,"ipoDate_verified":False,"source_public_at":None,"source_public_at_verified":False}
                return code,row,local_hashes,None,search_complete
            aid=str(selected["announcementId"])
            url="https://static.cninfo.com.cn/"+str(selected["adjunctUrl"]).lstrip("/")
            pub=publication_time(selected)
            row={
                "code":code,"name":name,"status":"anchor_found","announcement_id":aid,
                "announcement_title":str(selected.get("announcementTitle") or ""),
                "ipoDate":selected_parsed.get("ipoDate"),"ipoDate_verified":True,
                "ipoDate_evidence":selected_parsed.get("ipoDate_evidence") or [],
                "candidate_attempts":attempts,
                "source_public_at":pub,"source_public_at_verified":bool(pub),
                "source_field":"announcementTime","source_publication_evidence":{
                    "published_at":pub,"document_id":aid,"source_field":"announcementTime",
                    "publisher":"cninfo","url":url,"source_payload_path":selected_page_path,
                    "source_payload_sha256":next(x["sha256"] for x in local_hashes if x["path"]==selected_page_path)
                },
                "source_url":url,"source_pdf_sha256":sha256(selected_pdf),"source_pdf_bytes":len(selected_pdf),
                "source_pdf_pages":selected_pdf_pages,
                "source_pdf_path":f"raw-pdfs/{code}-{aid}.pdf",
                "search_pages_fetched":pages_seen,"reported_total_pages":total_pages,"reported_total_records":expected_records,
                "pagination_complete":False,"search_complete_for_ipo_anchor":True
            }
            atomic_write(output/row["source_pdf_path"],selected_pdf)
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
                errors[code]=error or {"code":code,"error":"search_cap_reached"}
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
        "rows_with_complete_pagination":sum(x.get("pagination_complete") is True for x in results.values()),
        "rows_missing_publication_timestamp":len(issuers)-sum(x.get("source_public_at_verified") is True for x in results.values()),
        "search_key":SEARCH_KEY,"max_pages_per_issuer":MAX_PAGES_PER_ISSUER,"workers":max_workers,
        "errors":list(errors.values()),"page_payloads":sorted(page_hashes,key=lambda x:(x["code"],x["page"])),
        "checkpoint":{"path":"checkpoint.json","completed_codes":len(completed),"sha256":sha256(checkpoint_path.read_bytes()) if checkpoint_path.exists() else None},
        "coverage_complete":len(results)==len(issuers) and len(completed)==len(issuers) and verified==len(issuers) and not errors,
        "output_jsonl":{"path":"bse_current_ipo_dates.jsonl","rows":len(results),"sha256":sha256(body)},
        "limitation":"Full issuer-history pagination is used because CNINFO searchkey does not narrow the issuer's announcement pages. Search is capped at 40 pages per issuer; issuers without an explicit official PDF IPO date remain UNKNOWN."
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
