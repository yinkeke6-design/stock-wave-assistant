#!/usr/bin/env python3
"""Probe BSE official per-issuer full daily K-line endpoint with durable resume."""
from __future__ import annotations
import argparse,csv,hashlib,json,re,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from datetime import datetime,timezone
import requests

BASE="https://www.bse.cn"
DETAIL=BASE+"/products/neeq_listed_companies/company_time_sharing.html?companyCode={code}"
KLINE=BASE+"/companyEchartsController/getKLine/list/{code}.do"
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Accept":"*/*","X-Requested-With":"XMLHttpRequest"}

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def atomic_write(path:Path,raw:bytes)->None:
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp");tmp.write_bytes(raw)
    with tmp.open("rb") as f:
        import os
        os.fsync(f.fileno())
    tmp.replace(path)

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
        out.append({"code":code,"trade_date":day,"open":num("jrkp"),"high":num("drzd"),"low":num("drzx"),
                    "close":num("jrsp"),"previous_close":num("zrsp"),"volume_shares":num("cjl"),
                    "turnover_cny":num("cjje"),"source_url":KLINE.format(code=code),
                    "source_public_at":None,"source_public_at_verified":False,"source_row":row})
    return sorted(out,key=lambda x:x["trade_date"])

def fetch_code(session:requests.Session,code:str,fetcher=None,attempts:int=4)->bytes:
    detail=DETAIL.format(code=code)
    url=KLINE.format(code=code)
    if fetcher:return fetcher(code,url)
    if attempts<1:raise ValueError("attempts must be positive")
    last=None
    headers={**HEADERS,"Accept-Language":"zh-CN,zh;q=0.9,en;q=0.8"}
    for attempt in range(1,attempts+1):
        try:
            params={"begin":"0","end":"-1","type":"dayKline","xxfcbj":"2"}
            response=session.get(url,params=params,headers={**headers,"Referer":BASE+"/nq/quotation.html"},
                                 timeout=40,allow_redirects=True)
            if response.status_code==403:
                landing=session.get(detail,headers={**headers,"Referer":BASE+"/nq/quotation.html"},
                                    timeout=25,allow_redirects=True)
                landing.raise_for_status()
                response=session.get(url,params=params,headers={**headers,"Referer":detail},
                                     timeout=40,allow_redirects=True)
            response.raise_for_status()
            return response.content
        except requests.RequestException as exc:
            last=exc
            status=getattr(getattr(exc,"response",None),"status_code",None)
            if status not in (403,408,425,429,500,502,503,504) or attempt==attempts:
                raise
            time.sleep(min(8.0,0.75*(2**(attempt-1))))
    raise RuntimeError(f"BSE K-line fetch exhausted retries: {last}")

def collect(codes:list[str],output:Path,fetcher=None,workers:int=6)->dict:
    if workers<1 or workers>12:raise ValueError("workers must be between 1 and 12")
    unique=list(dict.fromkeys(str(c).zfill(6) for c in codes))
    output.mkdir(parents=True,exist_ok=True);raw_dir=output/"raw";raw_dir.mkdir(parents=True,exist_ok=True)
    code_hash=hashlib.sha256("\n".join(unique).encode()).hexdigest()
    checkpoint_path=output/"checkpoint.json"
    checkpoint=json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    previous_codes=set(str(x) for x in checkpoint.get("codes",[]))
    current_codes=set(unique)
    if checkpoint.get("codes_sha256") and checkpoint["codes_sha256"]!=code_hash:
        if not previous_codes or not previous_codes.issubset(current_codes):
            raise ValueError("code universe removed or legacy checkpoint lacks code list; refusing stale BSE K-line checkpoint")
    completed=set(checkpoint.get("completed_codes",[])) & current_codes
    completed_hashes=checkpoint.get("completed_payload_sha256",{})
    results={}
    for code in unique:
        raw_path=raw_dir/f"{code}.json"
        if code in completed and raw_path.is_file():
            try:
                raw=raw_path.read_bytes();digest=sha256(raw)
                if completed_hashes.get(code)!=digest: raise ValueError("checkpoint raw payload hash mismatch")
                bars=normalize_bars(code,parse_jsonp(raw)["rows"])
                results[code]={"status":"success" if bars else "empty","bars":bars,
                               "sha256":digest,"bytes":len(raw)}
            except Exception:
                completed.discard(code)
    errors={x["code"]:x for x in checkpoint.get("errors",[]) if x.get("code") in current_codes}
    def persist():
        all_bars=[bar for code in unique for bar in results.get(code,{}).get("bars",[])]
        jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(all_bars,key=lambda x:(x["code"],x["trade_date"]))).encode()
        atomic_write(output/"bse_official_daily_bars.jsonl",jsonl)
        state={"schema":"longxing.bse-official-kline-checkpoint.v2","codes_sha256":code_hash,"codes":unique,
               "completed_codes":sorted(completed),"completed_payload_sha256":{k:results[k]["sha256"] for k in sorted(completed) if k in results},
               "errors":list(errors.values()),"completed_count":len(completed),"expected_count":len(unique)}
        atomic_write(checkpoint_path,(json.dumps(state,ensure_ascii=False,indent=2)+"\n").encode())
    def probe(code):
        session=requests.Session();session.headers.update(HEADERS)
        try:
            raw=fetch_code(session,code,fetcher)
            parsed=parse_jsonp(raw);bars=normalize_bars(code,parsed["rows"])
            atomic_write(raw_dir/f"{code}.json",raw)
            return code,{"status":"success" if bars else "empty","bars":bars,"sha256":sha256(raw),"bytes":len(raw)},None
        except Exception as exc:
            return code,None,{"code":code,"error":f"{type(exc).__name__}: {exc}"}
        finally:session.close()
    pending=[c for c in unique if c not in completed]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(probe,c):c for c in pending}
        for future in as_completed(futures):
            code,result,error=future.result()
            if error:
                errors[code]=error
            else:
                results[code]=result;completed.add(code);errors.pop(code,None)
            persist()
    success=[];empty=[];failed=[]
    for code in unique:
        if code in errors:failed.append(errors[code]);continue
        item=results.get(code)
        if not item:
            failed.append({"code":code,"error":"not_completed"});continue
        if item["bars"]:
            bars=item["bars"];success.append({"code":code,"rows":len(bars),"first_bar_date":bars[0]["trade_date"],
                "last_bar_date":bars[-1]["trade_date"],"sha256":item["sha256"]})
        else:empty.append({"code":code,"status":"empty_official_history","sha256":item["sha256"]})
    all_bars=[bar for code in unique for bar in results.get(code,{}).get("bars",[])]
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(all_bars,key=lambda x:(x["code"],x["trade_date"]))).encode()
    atomic_write(output/"bse_official_daily_bars.jsonl",jsonl)
    hashes=[{"code":c,"sha256":results[c]["sha256"],"bytes":results[c]["bytes"],"path":f"raw/{c}.json"} for c in unique if c in results]
    manifest={"schema":"longxing.bse-official-kline-probe.v2","source":"BSE official companyEchartsController/getKLine",
        "source_url":KLINE,"expected_codes":len(unique),"success_codes":len(success),"empty_codes":len(empty),
        "failed_codes":len(failed),"bar_rows":len(all_bars),"success":success,"empty":empty,"failed":failed,
        "raw_hashes":hashes,"source_public_at_verified_rows":0,
        "coverage_complete":not failed and len(success)+len(empty)==len(unique),
        "checkpoint":{"path":"checkpoint.json","sha256":sha256(checkpoint_path.read_bytes()),"completed_codes":len(completed)},
        "output_jsonl":{"path":"bse_official_daily_bars.jsonl","rows":len(all_bars),"sha256":sha256(jsonl)},
        "limitation":"BSE official K-line provides daily bars but no verified official publication timestamp; trade_date is not source_public_at."}
    atomic_write(output/"bse_official_kline_manifest.json",(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode())
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--code",action="append",default=[]);p.add_argument("--candidate-file",action="append",default=[]);p.add_argument("--current-csv");p.add_argument("--output",required=True);p.add_argument("--workers",type=int,default=6);a=p.parse_args()
    codes=list(a.code)
    for candidate_file in a.candidate_file:
        candidate_path=Path(candidate_file)
        if candidate_path.is_file():
            codes.extend(str(json.loads(line).get("code") or "") for line in candidate_path.read_text(encoding="utf-8").splitlines() if line.strip())
    if a.current_csv:
        with Path(a.current_csv).open(encoding="utf-8-sig",newline="") as f:codes.extend(str(r.get("code") or "") for r in csv.DictReader(f))
    report=collect(codes,Path(a.output),workers=a.workers)
    return 0 if report["coverage_complete"] else 1

if __name__=="__main__":raise SystemExit(main())
