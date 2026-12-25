#!/usr/bin/env python3
"""Probe BSE official per-issuer full daily K-line endpoint."""
from __future__ import annotations
import argparse,hashlib,json,re,time
from datetime import datetime,timezone
from pathlib import Path
import requests

BASE="https://www.bse.cn"
DETAIL=BASE+"/products/neeq_listed_companies/company_time_sharing.html?companyCode={code}"
KLINE=BASE+"/companyEchartsController/getKLine/list/{code}.do"
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Accept":"*/*","X-Requested-With":"XMLHttpRequest"}

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def parse_jsonp(raw:bytes)->dict:
    text=raw.decode("utf-8","replace").strip()
    match=re.fullmatch(r"[\w$.]+\((.*)\);?\s*",text,re.S)
    payload=json.loads(match.group(1) if match else text)
    if not isinstance(payload,dict) or "data" not in payload:raise ValueError("BSE K-line payload lacks data")
    if str(payload.get("status")) not in ("0","None"):raise ValueError(f"BSE K-line status={payload.get('status')!r}")
    rows=payload.get("data") or []
    if not isinstance(rows,list):raise ValueError("BSE K-line data is not a list")
    return {"payload":payload,"rows":[x for x in rows if isinstance(x,dict)]}

def normalize_bars(code:str,rows:list[dict])->list[dict]:
    out=[];seen=set()
    for row in rows:
        raw_date=str(row.get("jsrq") or row.get("hqjsrq") or "").strip()
        if len(raw_date)!=8 or not raw_date.isdigit():raise ValueError(f"{code} invalid BSE bar date {raw_date!r}")
        day=f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
        if day in seen:raise ValueError(f"{code} duplicate BSE K-line date {day}")
        seen.add(day)
        def num(*keys):
            for key in keys:
                value=row.get(key)
                if value is not None and value!="":
                    try:return float(value)
                    except (TypeError,ValueError):raise ValueError(f"{code} invalid numeric field {key}={value!r}")
            return None
        out.append({
            "code":code,"trade_date":day,
            "open":num("jrkp"),"high":num("drzd"),"low":num("drzx"),"close":num("jrsp"),
            "previous_close":num("zrsp"),"volume_shares":num("cjl"),"turnover_cny":num("cjje"),
            "source_url":KLINE.format(code=code),"source_public_at":None,
            "source_public_at_verified":False,"source_row":row,
        })
    return sorted(out,key=lambda x:x["trade_date"])

def fetch_code(session:requests.Session,code:str,fetcher=None)->bytes:
    detail=DETAIL.format(code=code)
    session.get(detail,headers={**HEADERS,"Referer":BASE+"/nq/quotation.html"},timeout=25,allow_redirects=True).raise_for_status()
    url=KLINE.format(code=code)
    if fetcher:return fetcher(code,url)
    response=session.get(url,params={"begin":"0","end":"-1","type":"dayKline","xxfcbj":"2"},
                         headers={**HEADERS,"Referer":detail},timeout=40,allow_redirects=True)
    response.raise_for_status()
    return response.content

def collect(codes:list[str],output:Path,fetcher=None)->dict:
    output.mkdir(parents=True,exist_ok=True);raw_dir=output/"raw";raw_dir.mkdir(parents=True,exist_ok=True)
    session=requests.Session();session.headers.update(HEADERS)
    success=[];empty=[];failed=[];all_bars=[];hashes=[]
    for index,code in enumerate(dict.fromkeys(str(c).zfill(6) for c in codes)):
        if len(code)!=6 or not code.isdigit():failed.append({"code":code,"error":"invalid_code"});continue
        try:
            raw=fetch_code(session,code,fetcher)
            raw_path=raw_dir/f"{code}.json";raw_path.write_bytes(raw)
            digest=sha256(raw);hashes.append({"code":code,"sha256":digest,"bytes":len(raw),"path":str(raw_path.relative_to(output))})
            parsed=parse_jsonp(raw);bars=normalize_bars(code,parsed["rows"])
            if not bars:
                empty.append({"code":code,"status":"empty_official_history","sha256":digest})
            else:
                all_bars.extend(bars)
                success.append({"code":code,"rows":len(bars),"first_bar_date":bars[0]["trade_date"],"last_bar_date":bars[-1]["trade_date"],"sha256":digest})
        except Exception as exc:
            failed.append({"code":code,"error":f"{type(exc).__name__}: {exc}"})
        if index+1<len(codes):time.sleep(0.2)
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(all_bars,key=lambda x:(x["code"],x["trade_date"]))).encode()
    (output/"bse_official_daily_bars.jsonl").write_bytes(jsonl)
    manifest={
        "schema":"longxing.bse-official-kline-probe.v1","source":"BSE official companyEchartsController/getKLine",
        "source_url":KLINE,"expected_codes":len(list(dict.fromkeys(str(c).zfill(6) for c in codes))),
        "success_codes":len(success),"empty_codes":len(empty),"failed_codes":len(failed),
        "bar_rows":len(all_bars),"success":success,"empty":empty,"failed":failed,"raw_hashes":hashes,
        "source_public_at_verified_rows":0,"coverage_complete":not failed and len(success)+len(empty)==len(list(dict.fromkeys(str(c).zfill(6) for c in codes))),
        "limitation":"BSE official K-line provides daily bars but no verified official publication timestamp; trade_date is not source_public_at.",
        "output_jsonl":{"path":"bse_official_daily_bars.jsonl","rows":len(all_bars),"sha256":sha256(jsonl)},
    }
    (output/"bse_official_kline_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--code",action="append",default=[]);p.add_argument("--candidate-file");p.add_argument("--current-csv");p.add_argument("--output",required=True);a=p.parse_args()
    codes=list(a.code)
    if a.candidate_file:
        codes.extend(str(json.loads(line).get("code") or "") for line in Path(a.candidate_file).read_text(encoding="utf-8").splitlines() if line.strip())
    if a.current_csv:
        import csv
        with Path(a.current_csv).open(encoding="utf-8-sig",newline="") as f:codes.extend(str(r.get("code") or "") for r in csv.DictReader(f))
    report=collect(codes,Path(a.output))
    return 0 if report["coverage_complete"] else 1

if __name__=="__main__":raise SystemExit(main())
