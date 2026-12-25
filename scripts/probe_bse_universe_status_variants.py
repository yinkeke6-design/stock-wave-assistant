#!/usr/bin/env python3
"""Enumerate BSE official issuer universe status filters without a code restriction."""
from __future__ import annotations
import argparse,hashlib,json,time
from pathlib import Path
import requests

BASE="https://www.bse.cn"
LANDING=BASE+"/nq/listedcompany.html"
ENDPOINT=BASE+"/nqxxController/nqxxCnzq.do"
VARIANTS=("0","1")
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Referer":LANDING,"Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"}

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def parse_page(raw:bytes)->tuple[dict,list[dict]]:
    text=raw.decode("utf-8","replace");start=text.find("[");end=text.rfind("]")
    if start<0 or end<start:raise ValueError(f"BSE roster response lacks JSON array: {text[:300]!r}")
    payload=json.loads(text[start:end+1])
    if not isinstance(payload,list) or not payload or not isinstance(payload[0],dict):raise ValueError("BSE roster response lacks page object")
    page=payload[0];rows=page.get("content") or []
    if not isinstance(rows,list):raise ValueError("BSE roster content is not a list")
    return page,[x for x in rows if isinstance(x,dict)]

def fetch(session:requests.Session,variant:str,page:int)->bytes:
    data=[("page",str(page)),("typejb","T"),("xxfcbj[]",variant),("xxzqdm",""),("sortfield","xxzqdm"),("sorttype","asc")]
    response=session.post(ENDPOINT,data=data,headers=HEADERS,timeout=25,allow_redirects=False)
    if response.status_code in (301,302,307,308):
        session.get(LANDING,headers=HEADERS,timeout=20).raise_for_status()
        response=session.post(ENDPOINT,data=data,headers=HEADERS,timeout=25,allow_redirects=False)
    response.raise_for_status()
    return response.content

def collect(output:Path,page_fetcher=None)->dict:
    output.mkdir(parents=True,exist_ok=True);raw_dir=output/"raw-pages";raw_dir.mkdir(parents=True,exist_ok=True)
    session=requests.Session();session.headers.update(HEADERS)
    reports=[];all_rows=[];errors=[]
    for variant in VARIANTS:
        try:
            first=page_fetcher(variant,0) if page_fetcher else fetch(session,variant,0)
            page_obj,rows=parse_page(first)
            raw_total_pages=page_obj.get("totalPages")
            if raw_total_pages is None:
                raise ValueError(f"missing totalPages for xxfcbj={variant}")
            total_pages=int(raw_total_pages)
            total_records=page_obj.get("totalRecords") or page_obj.get("total") or None
            hashes=[];variant_rows=[];expected_pages=total_pages
            if total_pages == 0:
                raw_path=raw_dir/f"xxfcbj-{variant}-empty-probe.json"
                raw_path.write_bytes(first)
                hashes.append({"page":0,"rows":len(rows),"sha256":sha256(first),"path":str(raw_path.relative_to(output)),"empty_probe":True})
            for page in range(min(total_pages, 5)):
                raw=first if page==0 else (page_fetcher(variant,page) if page_fetcher else fetch(session,variant,page))
                page_obj,rows=parse_page(raw)
                raw_path=raw_dir/f"xxfcbj-{variant}-page-{page:04d}.json";raw_path.write_bytes(raw)
                hashes.append({"page":page,"rows":len(rows),"sha256":sha256(raw),"path":str(raw_path.relative_to(output))})
                for row in rows:
                    item={
                        "code":str(row.get("xxzqdm") or "").zfill(6),
                        "name":str(row.get("xxzqjc") or ""),
                        "list_date":str(row.get("fxssrq") or ""),
                        "xxgprq":str(row.get("xxgprq") or ""),
                        "xxjsrq":str(row.get("xxjsrq") or ""),
                        "xxfcbj":variant,
                        "raw_page_sha256":sha256(raw),
                    }
                    variant_rows.append(item);all_rows.append(item)
                if page+1<total_pages:time.sleep(0.15)
            codes=[x["code"] for x in variant_rows]
            reports.append({
                "xxfcbj":variant,"reported_total_pages":total_pages,"pages_fetched":len(hashes),
                "rows":len(variant_rows),"unique_codes":len(set(codes)),
                "pagination_complete":(total_pages==0 and len(rows)==0) or len(hashes)==expected_pages, "probe_bounded":total_pages>5, "current_roster_variant_2_reused_from_official_bse_probe": True,
                "page_hashes":hashes,"sample_codes":codes[:20],
            })
            (output/f"bse-status-{variant}.jsonl").write_text("".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in variant_rows),encoding="utf-8")
        except Exception as exc:
            errors.append({"xxfcbj":variant,"error":f"{type(exc).__name__}: {exc}"})
    unique={(r["code"],r["xxfcbj"]):r for r in all_rows}
    jsonl="".join(json.dumps(r,ensure_ascii=False,sort_keys=True)+"\n" for r in unique.values()).encode()
    (output/"bse_status_variant_universe.jsonl").write_bytes(jsonl)
    report={
        "schema":"longxing.bse-universe-status-variants.v1","source":"BSE official nqxxCnzq endpoint",
        "source_url":ENDPOINT,"variants":reports,"errors":errors,
        "rows_total":len(unique),"unique_security_codes":len({r["code"] for r in unique.values()}),
        "pagination_complete":bool(reports) and all(x["pagination_complete"] for x in reports) and not errors,
        "historical_delisted_coverage_verified":False,
        "observed_code_prefixes":sorted({str(r.get("code") or "")[:2] for r in unique.values()}),
        "eligible_as_bse_historical_roster":False,
        "limitation":"Bounded first-five-page samples for status variants 0 and 1 returned legacy 43xxxx NEEQ-style codes, not the 92xxxx BSE issuer universe. These status variants are not eligible as a BSE historical roster and are not exhaustively paginated; do not expand them as BSE history without official field semantics and an explicit BSE-code match. Variant 2 is covered by the separate official 18-page current BSE roster probe.",
        "output_jsonl":{"path":"bse_status_variant_universe.jsonl","rows":len(unique),"sha256":sha256(jsonl)},
    }
    (output/"bse_universe_status_variants_manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report

def main():
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);a=p.parse_args()
    r=collect(Path(a.output));return 0 if not r["errors"] else 1

if __name__=="__main__":raise SystemExit(main())
