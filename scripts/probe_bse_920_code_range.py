#!/usr/bin/env python3
"""Enumerate the BSE 920000-920999 code namespace through the official K-line API."""
from __future__ import annotations
import argparse,csv,hashlib,json,os,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import requests

try:
    from .probe_bse_official_kline import fetch_code,parse_jsonp,normalize_bars
except ImportError:
    from probe_bse_official_kline import fetch_code,parse_jsonp,normalize_bars

DEFAULT_START=920000
DEFAULT_END=920999
DEFAULT_WORKERS=2

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def atomic_write(path:Path,raw:bytes)->None:
    tmp=path.with_suffix(path.suffix+".tmp");tmp.write_bytes(raw)
    with tmp.open("rb") as f:os.fsync(f.fileno())
    tmp.replace(path)

def collect(current_csv:Path,output:Path,start:int=DEFAULT_START,end:int=DEFAULT_END,
            workers:int=DEFAULT_WORKERS,fetcher=None)->dict:
    if start>end or start<0 or end>999999:raise ValueError("invalid six-digit code range")
    if workers<1 or workers>10:raise ValueError("workers must be between 1 and 10")
    with current_csv.open(encoding="utf-8-sig",newline="") as f:
        current={str(r.get("code") or "").zfill(6) for r in csv.DictReader(f)}
    codes=[f"{n:06d}" for n in range(start,end+1)]
    outside=sorted(current-set(codes))
    if outside:raise ValueError(f"current BSE codes outside probed range: {outside[:10]}")
    output.mkdir(parents=True,exist_ok=True);raw_dir=output/"raw";raw_dir.mkdir(parents=True,exist_ok=True)
    results_path=output/"bse_920_code_range.jsonl";checkpoint_path=output/"checkpoint.json"
    current_hash=sha256(current_csv.read_bytes())
    checkpoint=json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    if checkpoint.get("current_roster_sha256") and checkpoint["current_roster_sha256"]!=current_hash:
        raise ValueError("current BSE roster changed; refusing stale code-range checkpoint")
    completed=set(checkpoint.get("completed_codes",[]));results={}
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row=json.loads(line);results[row["code"]]=row
    # Completed HTTP payloads are trusted only while their archived bytes still match.
    for code,row in list(results.items()):
        if row.get("status") in ("official_kline_found","official_kline_empty","official_endpoint_404"):
            raw_path=output/str(row.get("raw_path") or "")
            try:
                raw=raw_path.read_bytes()
                if not row.get("sha256") or sha256(raw)!=row["sha256"]:
                    raise ValueError("raw payload hash mismatch")
            except Exception:
                results.pop(code,None);completed.discard(code)
    for code in list(completed):
        if code not in results or results[code].get("status") not in (
            "current_roster_verified","official_kline_found","official_kline_empty","official_endpoint_404"
        ):
            completed.discard(code)
    errors={x["code"]:x for x in checkpoint.get("errors",[]) if x.get("code")}

    def persist():
        body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(results.values(),key=lambda x:x["code"])).encode()
        atomic_write(results_path,body)
        state={"schema":"longxing.bse-920-code-range-checkpoint.v1","current_roster_sha256":current_hash,
               "completed_codes":sorted(completed),"completed_payload_sha256":{k:results[k]["sha256"] for k in sorted(completed) if results.get(k,{}).get("sha256")},"errors":list(errors.values())}
        atomic_write(checkpoint_path,(json.dumps(state,ensure_ascii=False,indent=2)+"\n").encode())

    def probe(code:str):
        session=requests.Session()
        try:
            if fetcher:
                raw=fetcher(code)
            else:
                session.headers.update({"User-Agent":"Mozilla/5.0","Referer":"https://www.bse.cn/nq/quotation.html"})
                raw=fetch_code(session,code,attempts=3)
            raw_path=raw_dir/f"{code}.json";atomic_write(raw_path,raw);digest=sha256(raw)
            bars=normalize_bars(code,parse_jsonp(raw)["rows"])
            if not bars:
                row={"code":code,"status":"official_kline_empty","bar_rows":0,"sha256":digest,"raw_path":str(raw_path.relative_to(output))}
            else:
                row={"code":code,"status":"official_kline_found","bar_rows":len(bars),
                     "first_bar_date":bars[0]["trade_date"],"last_bar_date":bars[-1]["trade_date"],
                     "sha256":digest,"raw_path":str(raw_path.relative_to(output))}
            return code,row,None
        except requests.HTTPError as exc:
            status=getattr(getattr(exc,"response",None),"status_code",None)
            if status==404:
                raw=getattr(exc.response,"content",b"") or b""
                raw_path=raw_dir/f"{code}.http-404.bin";atomic_write(raw_path,raw)
                return code,{"code":code,"status":"official_endpoint_404","bar_rows":0,
                             "sha256":sha256(raw),"raw_path":str(raw_path.relative_to(output))},None
            return code,{"code":code,"status":"error","error":f"{type(exc).__name__}: {exc}"},{"code":code,"error":f"{type(exc).__name__}: {exc}"}
        except Exception as exc:
            return code,{"code":code,"status":"error","error":f"{type(exc).__name__}: {exc}"},{"code":code,"error":f"{type(exc).__name__}: {exc}"}
        finally:session.close()

    # The current roster is already verified by the official 18-page listing probe.
    for code in sorted(current):
        if code not in results:
            results[code]={"code":code,"status":"current_roster_verified","bar_rows":None}
            completed.add(code)
    pending=[c for c in codes if c not in completed]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(probe,c):c for c in pending}
        for future in as_completed(futures):
            code,row,error=future.result()
            results[code]=row
            if error:errors[code]=error
            else:completed.add(code);errors.pop(code,None)
            persist()
    for code in codes:
        results.setdefault(code,{"code":code,"status":"not_attempted","bar_rows":0})
    body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(results.values(),key=lambda x:x["code"])).encode()
    atomic_write(results_path,body)
    current_count=sum(results[c]["status"]=="current_roster_verified" for c in current)
    historical=[results[c] for c in codes if c not in current and results[c]["status"]=="official_kline_found"]
    candidate_rows=[{"code":x["code"],"source_public_at":None,"first_bar_date":x["first_bar_date"],
                     "last_bar_date":x["last_bar_date"],"bar_rows":x["bar_rows"],
                     "source_payload_sha256":x["sha256"]} for x in historical]
    candidate_body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in candidate_rows).encode()
    atomic_write(output/"historical_candidate_codes.jsonl",candidate_body)
    empty=sum(results[c]["status"]=="official_kline_empty" for c in codes if c not in current)
    not_found=sum(results[c]["status"]=="official_endpoint_404" for c in codes if c not in current)
    failed=sum(results[c]["status"]=="error" for c in codes)
    manifest={
        "schema":"longxing.bse-920-code-range-probe.v1","source":"BSE official companyEchartsController/getKLine",
        "source_url":"https://www.bse.cn/nq/quotation.html","range":{"start":start,"end":end,"codes":len(codes)},
        "current_roster_input_sha256":current_hash,"current_roster_codes":current_count,
        "noncurrent_codes_probed":len(codes)-len(current),"completed_codes":len(completed),
        "historical_codes_with_official_bars":len(historical),"historical_candidate_codes":[x["code"] for x in historical],
        "empty_codes":empty,"endpoint_404_codes":not_found,"failed_codes":failed,
        "range_scan_complete":len(completed)==len(codes) and len(results)==len(codes) and failed==0 and all(results[c].get("status") in ("current_roster_verified","official_kline_found","official_kline_empty","official_endpoint_404") for c in codes),
        "checkpoint":{"path":"checkpoint.json","sha256":sha256(checkpoint_path.read_bytes()) if checkpoint_path.exists() else None},
        "output_jsonl":{"path":"bse_920_code_range.jsonl","rows":len(results),"sha256":sha256(body)},
        "historical_candidate_codes_jsonl":{"path":"historical_candidate_codes.jsonl","rows":len(candidate_rows),"sha256":sha256(candidate_body)},
        "limitation":"This exhaustively probes only the 920000-920999 BSE code namespace. It does not prove there are no legacy pre-renumbering issuer codes outside this range, and official K-line has no source_public_at timestamp. Codes with bars outside the current roster are candidates, not automatically verified delistings."
    }
    atomic_write(output/"bse_920_code_range_manifest.json",(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode())
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--current-csv",required=True);p.add_argument("--output",required=True)
    p.add_argument("--start",type=int,default=DEFAULT_START);p.add_argument("--end",type=int,default=DEFAULT_END);p.add_argument("--workers",type=int,default=DEFAULT_WORKERS)
    a=p.parse_args();r=collect(Path(a.current_csv),Path(a.output),a.start,a.end,a.workers)
    return 0 if r["range_scan_complete"] else 1

if __name__=="__main__":raise SystemExit(main())
