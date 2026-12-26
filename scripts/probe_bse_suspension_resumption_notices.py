#!/usr/bin/env python3
"""Extract PIT-stamped suspension/resumption events from archived CNINFO issuer pages."""
from __future__ import annotations
import argparse,hashlib,json,re,time,html
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from io import BytesIO
from pathlib import Path
import requests
from pypdf import PdfReader
try:
    from .probe_cninfo_bse_ipo_anchors import resolve_org_id,fetch_page
except ImportError:
    from probe_cninfo_bse_ipo_anchors import resolve_org_id,fetch_page

DATE=r"(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?"
# Only accept an effective date directly tied to the event verb. In particular,
# "预计将于 YYYY年MM月DD日前复牌" is an estimate, not an effective date.
EFFECTIVE_EVENT_PATTERNS={
    # A date is an effective date only when the notice explicitly says 起/开市起/开始.
    # Do not accept retrospective wording such as "公司于 YYYY年MM月DD日停牌".
    "suspension": re.compile(DATE+r"(?:日)?(?:\s*[（(][^）)]{0,24}[）)])?\s*(?:开市\s*起|起|开始)\s*(?:停牌|暂停交易)"),
    "resumption": re.compile(DATE+r"(?:日)?(?:\s*[（(][^）)]{0,24}[）)])?\s*(?:开市\s*起|起|开始)\s*(?:复牌|恢复交易)"),
}

SUSPENSION_TERMS=("停牌","暂停交易")
RESUMPTION_TERMS=("复牌","恢复交易")
EXCLUDE_TITLE_TERMS=("停牌前一个交易日","停牌前十大股东","停牌前十名股东")

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def clean_title(value)->str:
    """CNINFO highlights search terms with inline HTML tags; normalize before matching."""
    return html.unescape(re.sub(r"<[^>]*>","",str(value or "")))

def publication_time(value)->str|None:
    try:
        stamp=int(value)
        if stamp<=0:return None
        return datetime.fromtimestamp(stamp/1000,tz=timezone.utc).isoformat()
    except (TypeError,ValueError,OSError):return None

def date_value(match)->str:
    y,m,d=map(int,match.groups())
    from datetime import date
    return date(y,m,d).isoformat()

def extract_event_dates(text:str,event_type:str)->dict:
    normalized=re.sub(r"\s+"," ",text or "")
    pattern=EFFECTIVE_EVENT_PATTERNS.get(event_type)
    if pattern is None:raise ValueError(f"unsupported event type: {event_type}")
    matches=[]
    for match in pattern.finditer(normalized):
        try:day=date_value(match)
        except ValueError:continue
        context=normalized[max(0,match.start()-36):min(len(normalized),match.end()+36)]
        matches.append({"date":day,"evidence":context})
    unique=sorted({x["date"] for x in matches})
    if len(unique)==1:
        day=unique[0]
        return {"event_date":day,"event_date_verified":True,
                "event_date_evidence":[x for x in matches if x["date"]==day]}
    return {"event_date":None,"event_date_verified":False,"event_date_evidence":matches,
            "event_date_status":"conflicting_dates" if len(unique)>1 else "no_explicit_effective_date"}

def read_pdf(raw:bytes)->tuple[str,int]:
    reader=PdfReader(BytesIO(raw))
    return "\n".join(page.extract_text() or "" for page in reader.pages),len(reader.pages)

def collect(raw_pages_dirs:list[Path],artifact_root:Path,bars_jsonl:Path,output:Path,workers:int=4,downloader=None,pdf_reader=read_pdf,live_search:bool=False)->dict:
    if workers<1 or workers>8:raise ValueError("workers must be between 1 and 8")
    output.mkdir(parents=True,exist_ok=True);pdf_dir=output/"raw-pdfs";pdf_dir.mkdir(parents=True,exist_ok=True)
    bars=[json.loads(x) for x in bars_jsonl.read_text(encoding="utf-8").splitlines() if x.strip()]
    zero_rows=[x for x in bars if float(x.get("turnover_cny") or 0)==0 and float(x.get("volume_shares") or 0)==0]
    bar_codes={str(x.get("code") or "") for x in bars}
    zero_codes={str(x.get("code") or "") for x in zero_rows}
    candidates={}
    for directory in raw_pages_dirs:
        if not directory.exists():continue
        for path in sorted(directory.glob("*-page-*.json")):
            raw=path.read_bytes()
            try:payload=json.loads(raw)
            except Exception:continue
            for item in payload.get("announcements") or []:
                if not isinstance(item,dict):continue
                title=clean_title(item.get("announcementTitle"))
                has_susp=any(x in title for x in SUSPENSION_TERMS)
                has_resume=any(x in title for x in RESUMPTION_TERMS)
                if (not has_susp and not has_resume) or any(term in title for term in EXCLUDE_TITLE_TERMS):continue
                page_code=path.name.split("-page-")[0].zfill(6)
                reported_code=str(item.get("secCode") or "").zfill(6)
                code=page_code if page_code in bar_codes else reported_code
                aid=str(item.get("announcementId") or "")
                adjunct=str(item.get("adjunctUrl") or "")
                if not (len(code)==6 and code.isdigit() and code in bar_codes and aid and adjunct):continue
                key=(code,aid)
                candidates[key]={"code":code,"name":str(item.get("secName") or ""),
                    "announcement_id":aid,"announcement_title":title,"announcement_time_raw":item.get("announcementTime"),
                    "source_public_at":publication_time(item.get("announcementTime")),
                    "publication_time_status":"VERIFIED" if publication_time(item.get("announcementTime")) else "UNKNOWN",
                    "document_url":"https://static.cninfo.com.cn/"+adjunct.lstrip("/"),
                    "source_payload_path":str(path.relative_to(artifact_root)),
                    "source_payload_sha256":sha256(raw),"event_types":
                        (["suspension"] if has_susp else [])+(["resumption"] if has_resume else [])}
    live_search_errors=[];live_page_hashes=[];live_query_results=[]
    if live_search:
        live_dir=output/"raw-cninfo-pages";live_dir.mkdir(parents=True,exist_ok=True)

        def search_code(code):
            # Each worker owns its HTTP session. Serially searching every zero-volume
            # code made the live notice probe exceed its Actions time budget.
            found={};code_errors=[];page_hashes=[];query_results=[]
            session=requests.Session()
            session.headers.update({"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/new/disclosure/stock",
                                    "X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"})
            try:
                org_id=resolve_org_id(session,code)
                for keyword in ("停牌","复牌"):
                    fetched=0;expected=None;pages_fetched=0;query_complete=False
                    for page in range(1,41):
                        payload=fetch_page(session,code,org_id,page,keyword)
                        rows=payload.get("announcements") or []
                        if expected is None:
                            try:expected=int(payload.get("totalRecord")) if payload.get("totalRecord") is not None else None
                            except (TypeError,ValueError):expected=None
                        raw=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
                        raw_path=live_dir/f"{code}-{keyword}-{page:03d}.json"
                        raw_path.parent.mkdir(parents=True,exist_ok=True);raw_path.write_bytes(raw)
                        relative=str(raw_path.relative_to(artifact_root))
                        page_hashes.append({"code":code,"searchkey":keyword,"page":page,"rows":len(rows),
                                            "sha256":sha256(raw),"path":relative})
                        pages_fetched+=1;fetched+=len(rows)
                        for item in rows:
                            if not isinstance(item,dict):continue
                            title=clean_title(item.get("announcementTitle"))
                            has_susp=any(x in title for x in SUSPENSION_TERMS)
                            has_resume=any(x in title for x in RESUMPTION_TERMS)
                            if (not has_susp and not has_resume) or any(term in title for term in EXCLUDE_TITLE_TERMS):continue
                            aid=str(item.get("announcementId") or "");adjunct=str(item.get("adjunctUrl") or "")
                            if not aid or not adjunct:continue
                            found.setdefault((code,aid),{"code":code,"name":str(item.get("secName") or ""),
                                "announcement_id":aid,"announcement_title":title,"announcement_time_raw":item.get("announcementTime"),
                                "source_public_at":publication_time(item.get("announcementTime")),
                                "publication_time_status":"VERIFIED" if publication_time(item.get("announcementTime")) else "UNKNOWN",
                                "document_url":"https://static.cninfo.com.cn/"+adjunct.lstrip("/"),
                                "source_payload_path":relative,"source_payload_sha256":sha256(raw),
                                "event_types":(["suspension"] if has_susp else [])+(["resumption"] if has_resume else [])})
                        if expected is not None and fetched>=expected:
                            query_complete=True;break
                        if not rows or len(rows)<30:
                            query_complete=expected is None or fetched>=expected
                            break
                        time.sleep(0.12)
                    query_result={"code":code,"searchkey":keyword,"pages_fetched":pages_fetched,
                                  "rows_fetched":fetched,"reported_total":expected,
                                  "pagination_complete":query_complete}
                    query_results.append(query_result)
                    if not query_complete:
                        code_errors.append({"code":code,"searchkey":keyword,
                            "error":f"pagination incomplete: fetched {fetched}, reported total {expected}, pages {pages_fetched}"})
            except Exception as exc:
                code_errors.append({"code":code,"error":f"{type(exc).__name__}: {exc}"})
            finally:
                session.close()
            return found,code_errors,page_hashes,query_results

        # Bound concurrency to avoid hammering CNINFO while cutting serial wall time.
        with ThreadPoolExecutor(max_workers=min(workers,4)) as search_pool:
            futures={search_pool.submit(search_code,code):code for code in sorted(zero_codes)}
            for future in as_completed(futures):
                found,code_errors,page_hashes,query_results=future.result()
                candidates.update(found)
                live_search_errors.extend(code_errors)
                live_page_hashes.extend(page_hashes)
                live_query_results.extend(query_results)
        live_page_hashes.sort(key=lambda x:(x["code"],x["searchkey"],x["page"]))
        live_query_results.sort(key=lambda x:(x["code"],x["searchkey"]))
    def fetch_one(item):
        if downloader:
            raw=downloader(item["document_url"])
        else:
            response=requests.get(item["document_url"],headers={"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/"},
                                  timeout=30)
            response.raise_for_status();raw=response.content
        if not raw.startswith(b"%PDF"):raise ValueError("CNINFO document is not a PDF")
        parsed_pdf=pdf_reader(raw)
        if isinstance(parsed_pdf,tuple):text,pages=parsed_pdf
        else:text,pages=parsed_pdf,None
        digest=sha256(raw)
        # Event type is anchored to the CNINFO notice title. Full PDF text often
        # mentions the opposite event as history or an estimated future deadline;
        # inferring event types from any keyword in the body creates false events.
        event_types=set(item["event_types"])
        events=[]
        for event_type in sorted(event_types):
            parsed=extract_event_dates(text,event_type)
            events.append({**item,**parsed,"event_type":event_type,
                "source_pdf_sha256":digest,"source_pdf_bytes":len(raw),
                "source_pdf_pages":pages})
        return item,raw,digest,events,None
    events=[];hashes=[];errors=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(fetch_one,item):key for key,item in candidates.items()}
        for future in as_completed(futures):
            key=futures[future]
            try:
                item,raw,digest,found,error=future.result()
                pdf_path=pdf_dir/f"{item['code']}-{item['announcement_id']}.pdf"
                pdf_path.write_bytes(raw)
                for event in found:
                    event["source_pdf_path"]=str(pdf_path.relative_to(output))
                    event["source_event_evidence"]={
                        "document_id":event["announcement_id"],"document_title":event["announcement_title"],
                        "publisher":"cninfo","url":event["document_url"],
                        "source_payload_path":event["source_payload_path"],
                        "source_payload_sha256":event["source_payload_sha256"],
                        "source_pdf_path":event["source_pdf_path"],
                        "source_pdf_sha256":event["source_pdf_sha256"],
                        "effective_date":event["event_date"],"event_type":event["event_type"]}
                    if event.get("source_public_at"):
                        event["source_publication_evidence"]={
                            "published_at":event["source_public_at"],"document_id":event["announcement_id"],
                            "document_title":event["announcement_title"],"source_field":"announcementTime",
                            "publisher":"cninfo","url":event["document_url"],
                            "source_payload_path":event["source_payload_path"],
                            "source_payload_sha256":event["source_payload_sha256"]}
                    event["publication_time_status"]="VERIFIED" if event.get("source_public_at") else "UNKNOWN"
                    event["source_event_evidence_verified"]=bool(
                        event.get("event_date_verified") is True
                        and event.get("document_url","").startswith("https://static.cninfo.com.cn/")
                        and len(event.get("source_payload_sha256",""))==64
                        and len(digest)==64
                        and event.get("source_pdf_path")
                    )
                    events.append(event)
                hashes.append({"code":item["code"],"announcement_id":item["announcement_id"],"sha256":digest,
                               "path":str(pdf_path.relative_to(output))})
            except Exception as exc:
                errors.append({"code":key[0],"announcement_id":key[1],"error":f"{type(exc).__name__}: {exc}"})
    events.sort(key=lambda x:(x["code"],x.get("event_date") or "9999-99-99",x["event_type"],x["announcement_id"]))
    body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in events).encode()
    (output/"bse_suspension_resumption_events.jsonl").write_bytes(body)
    verified=[x for x in events if x.get("source_event_evidence_verified") is True]
    # A verified official delisting effective date is a terminal lifecycle boundary.
    # It closes an already-open suspension interval, but is never mislabeled as a resumption.
    delisting_dates={}
    identity_path=artifact_root/"bse-current"/"bse_historical_identity.jsonl"
    if identity_path.is_file():
        for line in identity_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():continue
            try:row=json.loads(line)
            except ValueError:continue
            hashes=row.get("source_ipo_pdf_hashes") or []
            if (row.get("row_status") in ("delisted_candidate","delisted")
                and row.get("outDate_verified") is True and row.get("outDate")
                and str(row.get("source_url") or "").startswith("https://static.cninfo.com.cn/")
                and row.get("source_pdf_pages",0)>0
                and row.get("source_payload_sha256") and len(row["source_payload_sha256"])==64
                and any(isinstance(h,str) and len(h)==64 for h in hashes)):
                delisting_dates[str(row.get("code") or "")]=str(row["outDate"])
    intervals={}
    by_code={}
    for event in verified:by_code.setdefault(event["code"],[]).append(event)
    for code,items in by_code.items():
        active_start=None
        for event in sorted(items,key=lambda x:(x["event_date"],0 if x["event_type"]=="suspension" else 1)):
            if event["event_type"]=="suspension":
                if active_start is None:active_start=event["event_date"]
            elif active_start is not None:
                intervals.setdefault(code,[]).append([active_start,event["event_date"]]);active_start=None
        if active_start is not None and delisting_dates.get(code, "")>active_start:
            intervals.setdefault(code,[]).append([active_start,delisting_dates[code]])
    covered=[]
    for row in zero_rows:
        code=str(row.get("code") or "");day=str(row.get("trade_date") or "")
        if any(start<=day and (end is None or day<end) for start,end in intervals.get(code,[])):
            covered.append({"code":code,"trade_date":day})
    manifest={"schema":"longxing.bse-suspension-resumption-events.v1",
        "source":"CNINFO official issuer announcement pages and official PDFs",
        "raw_page_directories":[str(x) for x in raw_pages_dirs],
        "candidate_notice_documents":len(candidates),"live_search_enabled":live_search,
        "live_search_page_count":len(live_page_hashes),"live_search_page_hashes":live_page_hashes,
        "live_search_errors":live_search_errors,"live_query_results":live_query_results,
        "live_pagination_complete":bool(live_query_results) and all(x["pagination_complete"] for x in live_query_results),"event_rows":len(events),
        "verified_event_rows":len(verified),"verified_suspension_events":sum(x["event_type"]=="suspension" for x in verified),
        "verified_resumption_events":sum(x["event_type"]=="resumption" for x in verified),
        "unverified_event_rows":len(events)-len(verified),"pdf_errors":errors,
        "zero_volume_kline_rows":len(zero_rows),"zero_volume_rows_covered_by_verified_suspension":len(covered),
        "zero_volume_rows_unclassified":len(zero_rows)-len(covered),
        "suspension_intervals_by_code":{k:v for k,v in sorted(intervals.items())},
        "verified_delisting_terminal_dates":delisting_dates,
        "delisting_terminal_interval_codes":sorted(code for code,rows in intervals.items()
            if code in delisting_dates and any(end==delisting_dates[code] for _,end in rows)),
        "source_payload_integrity":all(len(x["source_payload_sha256"])==64 for x in events),
        "output_jsonl":{"path":"bse_suspension_resumption_events.jsonl","rows":len(events),"sha256":sha256(body)},
        "pdf_hashes":hashes,
        "coverage_complete":bool(zero_rows) and len(covered)==len(zero_rows) and not errors and all(x.get("source_event_evidence_verified") for x in events) and (not live_search or (bool(live_query_results) and all(x["pagination_complete"] for x in live_query_results))),
        "publication_time_policy":"CNINFO announcementTime is optional metadata. Missing official publication time is recorded as UNKNOWN and does not invalidate an otherwise source- and PDF-verified effective-date event; this event evidence does not by itself establish historical PIT availability under C6.",
        "limitation":"Only notices present in the supplied CNINFO raw-page archives are examined. A zero-volume K-line row is classified as suspension only when an explicit, PDF-verified suspension/resumption interval covers that code/date; no-trade is never inferred as suspension."}
    (output/"bse_suspension_resumption_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2));return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--raw-pages-dir",action="append",default=[]);p.add_argument("--artifact-root",required=True)
    p.add_argument("--bars-jsonl",required=True);p.add_argument("--output",required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--live-search",action="store_true");a=p.parse_args()
    report=collect([Path(x) for x in a.raw_pages_dir],Path(a.artifact_root),Path(a.bars_jsonl),Path(a.output),a.workers,live_search=a.live_search)
    return 0 if report["coverage_complete"] else 1
if __name__=="__main__":raise SystemExit(main())
