#!/usr/bin/env python3
"""Search CNINFO's official BSE announcement index for original IPO listing anchors."""
from __future__ import annotations
import argparse, hashlib, json, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENDPOINT="https://www.cninfo.com.cn/new/hisAnnouncement/query"
REFERER="https://www.cninfo.com.cn/new/commonUrl?url=disclosure/list/notice"
KEYWORD="上市公告书"
PAGE_SIZE=30
MAX_PAGES=1000
HEADERS={
    "User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer":REFERER,
    "Accept":"application/json, text/plain, */*",
}

def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def publication_time(row: dict) -> str | None:
    try:
        stamp=int(row.get("announcementTime"))
        if stamp<=0:return None
        return datetime.fromtimestamp(stamp/1000,tz=timezone.utc).isoformat()
    except (TypeError,ValueError,OSError):
        return None

def request_page(page: int) -> dict:
    params={
        "pageNum":str(page),"pageSize":str(PAGE_SIZE),"column":"bj",
        "tabName":"fulltext","stock":"","searchkey":KEYWORD,"seDate":"",
        "category":"","isHLtitle":"true",
    }
    body=urlencode(params).encode("utf-8")
    req=Request(ENDPOINT,data=body,headers={**HEADERS,"Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"},method="POST")
    with urlopen(req,timeout=25) as response:
        payload=json.loads(response.read().decode("utf-8"))
    if not isinstance(payload,dict) or not isinstance(payload.get("announcements"),list):
        raise ValueError(f"CNINFO IPO search response lacks announcements on page {page}: {str(payload)[:500]}")
    return payload

def collect(output: Path,candidate_codes: list[str],page_fetcher=request_page) -> dict:
    output.mkdir(parents=True,exist_ok=True)
    raw_dir=output/"raw-pages";raw_dir.mkdir(parents=True,exist_ok=True)
    codes=set(c for c in candidate_codes if len(c)==6 and c.isdigit())
    anchors={};errors=[];page_hashes=[];fetched=0;expected_total=None;short_page=False
    for page in range(1,MAX_PAGES+1):
        try:payload=page_fetcher(page)
        except Exception as exc:
            errors.append({"page":page,"error":f"{type(exc).__name__}: {exc}"})
            break
        rows=payload.get("announcements") or []
        total=payload.get("totalRecord")
        try:total=int(total) if total is not None else None
        except (TypeError,ValueError):total=None
        if expected_total is None:expected_total=total
        elif total is not None and expected_total is not None and total!=expected_total:
            errors.append({"page":page,"error":f"totalRecord changed {expected_total}->{total}"});break
        raw=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
        (raw_dir/f"page-{page:04d}.json").write_bytes(raw)
        page_hashes.append({"page":page,"rows":len(rows),"sha256":sha256(raw),"reported_total":total})
        fetched+=len(rows)
        for row in rows:
            code=str(row.get("secCode") or "").strip()
            title=str(row.get("announcementTitle") or "")
            if code not in codes or "上市公告书" not in title:
                continue
            if any(term in title for term in ("向特定对象","定向发行","增发","新增股份","再融资")):
                continue
            aid=str(row.get("announcementId") or "")
            if not aid:continue
            anchors[(code,aid)]={
                "code":code,"name":str(row.get("secName") or ""),
                "announcement_id":aid,"announcement_title":title,
                "source_public_at":publication_time(row),"source_public_at_raw":row.get("announcementTime"),
                "source_public_at_verified":bool(publication_time(row)),
                "document_url":"https://static.cninfo.com.cn/"+str(row.get("adjunctUrl") or "").lstrip("/"),
                "source_payload_sha256":sha256(raw),"source_url":ENDPOINT,
            }
        if expected_total is not None and fetched>=expected_total:
            short_page=True;break
        if not rows or len(rows)<PAGE_SIZE:
            short_page=True;break
        time.sleep(0.2)
    rows=sorted(anchors.values(),key=lambda x:(x["code"],x.get("source_public_at") or "",x["announcement_id"]))
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in rows).encode()
    (output/"bse_ipo_anchors.jsonl").write_bytes(jsonl)
    complete=(short_page or (expected_total is not None and fetched==expected_total)) and not errors
    manifest={
        "schema":"longxing.cninfo-bse-ipo-anchors.v1","source":"CNINFO official BSE announcement search",
        "source_url":ENDPOINT,"search_keyword":KEYWORD,"candidate_codes":sorted(codes),
        "reported_total":expected_total,"rows_fetched":fetched,"pages_fetched":len(page_hashes),
        "terminated_by_short_page":short_page,"pagination_complete":complete,
        "anchor_rows":len(rows),"codes_with_ipo_anchor":sorted({r["code"] for r in rows}),
        "codes_without_ipo_anchor":sorted(codes-{r["code"] for r in rows}),
        "ipo_dates_verified":False,"errors":errors,"page_payloads":page_hashes,
        "output_jsonl":{"path":"bse_ipo_anchors.jsonl","rows":len(rows),"sha256":sha256(jsonl)},
        "limitation":"CNINFO listing-announcement anchors only; publication time is not the effective first trading/listing date. IPO date remains UNKNOWN until explicitly extracted from the official PDF.",
    }
    (output/"bse_ipo_anchors_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--candidate-file",required=True)
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    codes=[str(json.loads(line).get("code") or "") for line in Path(args.candidate_file).read_text(encoding="utf-8").splitlines() if line.strip()]
    report=collect(Path(args.output),codes)
    return 0 if report["pagination_complete"] else 1

if __name__=="__main__":
    raise SystemExit(main())
