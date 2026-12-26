#!/usr/bin/env python3
"""Find official CNINFO IPO listing-announcement anchors for known delisted BSE codes."""
from __future__ import annotations
import argparse, hashlib, json, time
from datetime import datetime, timezone
from pathlib import Path
import requests

TOP_SEARCH="https://www.cninfo.com.cn/new/information/topSearch/query"
ANNOUNCEMENT="https://www.cninfo.com.cn/new/hisAnnouncement/query"
PAGE_SIZE=30
MAX_PAGES=1000
RETRYABLE_STATUS={429,500,502,503,504}

def post_with_retry(session:requests.Session,url:str,**kwargs):
    last=None
    for attempt in range(8):
        try:
            response=session.post(url,**kwargs)
            if response.status_code in RETRYABLE_STATUS and attempt<7:
                time.sleep(min(8.0, 0.75*(2**attempt)))
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last=exc
            status=getattr(getattr(exc,"response",None),"status_code",None)
            if attempt>=7 or (status is not None and status not in RETRYABLE_STATUS):
                raise
            time.sleep(0.5*(2**attempt))
    raise last or RuntimeError("CNINFO request retries exhausted")

def sha256(raw: bytes)->str:
    return hashlib.sha256(raw).hexdigest()

def publication_time(row:dict)->str|None:
    try:
        stamp=int(row.get("announcementTime"))
        if stamp<=0:return None
        return datetime.fromtimestamp(stamp/1000,tz=timezone.utc).isoformat()
    except (TypeError,ValueError,OSError):return None

def resolve_org_id(session:requests.Session,code:str)->str:
    response=post_with_retry(session,TOP_SEARCH,data={"keyWord":code},timeout=25)
    payload=response.json()
    if not isinstance(payload,list):raise ValueError("CNINFO topSearch response is not a list")
    match=next((x for x in payload if isinstance(x,dict) and str(x.get("code"))==code),None)
    if not match or not match.get("orgId"):raise ValueError(f"CNINFO topSearch has no orgId for {code}")
    return str(match["orgId"])

def fetch_page(session:requests.Session,code:str,org_id:str,page:int,searchkey:str="")->dict:
    data={
        "stock":f"{code},{org_id}","searchkey":str(searchkey or ""),"plate":"",
        "category":"","trade":"","column":"szse","pageNum":str(page),
        "pageSize":str(PAGE_SIZE),"tabName":"fulltext","sortName":"",
        "sortType":"","limit":"","showTitle":"",
        "seDate":"2000-01-01~2026-12-25","isHLtitle":"true",
    }
    response=post_with_retry(session,ANNOUNCEMENT,data=data,timeout=25)
    payload=response.json()
    if not isinstance(payload,dict):
        raise ValueError(f"CNINFO IPO response is not an object for {code}: {str(payload)[:400]}")
    rows=payload.get("announcements")
    if rows is None:rows=[]
    if not isinstance(rows,list):
        raise ValueError(f"CNINFO IPO response announcements is not a list for {code}: {str(payload)[:500]}")
    payload["announcements"]=rows
    if payload.get("totalRecord") is None and payload.get("totalRecordNum") is not None:
        payload["totalRecord"]=payload.get("totalRecordNum")
    if payload.get("totalPages") is None and payload.get("totalpages") is not None:
        payload["totalPages"]=payload.get("totalpages")
    return payload

def final_delisting_codes(candidate_file:Path)->list[str]:
    codes=[]
    for line in candidate_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():continue
        row=json.loads(line)
        title=str(row.get("announcement_title") or "")
        risk=any(term in title for term in ("风险提示","可能被","可能因","风险警示","风险公告"))
        final=any(term in title for term in ("终止上市","终止挂牌","摘牌","退市公告","退市决定"))
        code=str(row.get("code") or "")
        if final and not risk and len(code)==6 and code.isdigit():
            codes.append(code)
    return list(dict.fromkeys(codes))


def collect(output:Path,candidate_codes:list[str],org_resolver=resolve_org_id,page_fetcher=fetch_page)->dict:
    output.mkdir(parents=True,exist_ok=True)
    raw_dir=output/"raw-pages";raw_dir.mkdir(parents=True,exist_ok=True)
    session=requests.Session()
    session.headers.update({"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/new/disclosure/stock","X-Requested-With":"XMLHttpRequest","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"})
    codes=list(dict.fromkeys(c for c in candidate_codes if len(c)==6 and c.isdigit()))
    results=[];anchors={};errors=[];page_hashes=[]
    for code in codes:
        try:
            org_id=org_resolver(session,code)
            fetched=0;expected_total=None;short_page=False
            for page in range(1,MAX_PAGES+1):
                payload=page_fetcher(session,code,org_id,page)
                rows=payload.get("announcements") or []
                total=payload.get("totalRecord")
                try:total=int(total) if total is not None else None
                except (TypeError,ValueError):total=None
                if expected_total is None:expected_total=total
                elif total is not None and expected_total is not None and total!=expected_total:
                    raise RuntimeError(f"{code} totalRecord changed {expected_total}->{total}")
                raw=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
                (raw_dir/f"{code}-page-{page:04d}.json").write_bytes(raw)
                page_hashes.append({"code":code,"page":page,"rows":len(rows),"sha256":sha256(raw),"reported_total":total})
                fetched+=len(rows)
                for row in rows:
                    title=str(row.get("announcementTitle") or "")
                    if not any(term in title for term in ("上市公告书","上市公告","挂牌公告","首次公开发行","公开发行股票并在北京证券交易所上市","保荐工作总结报告书","上市保荐书","上市申请文件")):continue
                    if any(term in title for term in ("向特定对象","定向发行","增发","新增股份","再融资")):continue
                    aid=str(row.get("announcementId") or "")
                    if not aid:continue
                    anchors[(code,aid)]={
                        "code":code,"name":str(row.get("secName") or ""),
                        "announcement_id":aid,"announcement_title":title,
                        "source_public_at":publication_time(row),"source_public_at_raw":row.get("announcementTime"),
                        "source_public_at_verified":bool(publication_time(row)),
                        "document_url":"https://static.cninfo.com.cn/"+str(row.get("adjunctUrl") or "").lstrip("/"),
                        "source_payload_sha256":sha256(raw),"source_url":ANNOUNCEMENT,
                    }
                if not rows or len(rows)<PAGE_SIZE:
                    short_page=expected_total is None or fetched>=expected_total
                    break
                time.sleep(0.2)
            complete=short_page or (expected_total is not None and fetched==expected_total)
            results.append({"code":code,"org_id":org_id,"reported_total":expected_total,"rows_fetched":fetched,"pages_fetched":len([x for x in page_hashes if x["code"]==code]),"pagination_complete":complete,"anchor_rows":sum(a["code"]==code for a in anchors.values())})
        except Exception as exc:
            errors.append({"code":code,"error":f"{type(exc).__name__}: {exc}"})
            results.append({"code":code,"pagination_complete":False,"error":str(exc)})
    rows=sorted(anchors.values(),key=lambda x:(x["code"],x.get("source_public_at") or "",x["announcement_id"]))
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in rows).encode()
    (output/"bse_ipo_anchors.jsonl").write_bytes(jsonl)
    manifest={
        "schema":"longxing.cninfo-bse-ipo-anchors.v1","source":"CNINFO official issuer disclosure search",
        "source_url":ANNOUNCEMENT,"candidate_codes":codes,"candidate_results":results,
        "anchor_rows":len(rows),"codes_with_ipo_anchor":sorted({r["code"] for r in rows}),
        "codes_without_ipo_anchor":sorted(set(codes)-{r["code"] for r in rows}),
        "pagination_complete":bool(results) and all(r.get("pagination_complete") for r in results) and not errors,
        "ipo_dates_verified":False,"errors":errors,"page_payloads":page_hashes,
        "output_jsonl":{"path":"bse_ipo_anchors.jsonl","rows":len(rows),"sha256":sha256(jsonl)},
        "limitation":"CNINFO listing-announcement anchors only; announcement publication date is not the effective first trading/listing date. IPO date remains UNKNOWN until explicitly extracted from the official PDF.",
    }
    (output/"bse_ipo_anchors_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--candidate-file",required=True)
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    codes=final_delisting_codes(Path(args.candidate_file))
    report=collect(Path(args.output),codes)
    return 0 if report["pagination_complete"] else 1

if __name__=="__main__":
    raise SystemExit(main())
