#!/usr/bin/env python3
"""Shard-based A-share financial statement acquisition via AkShare/Sina.

Raw provider fields are preserved. This adapter does NOT claim point-in-time
completeness: Sina's returned report dates are not guaranteed first-publication
timestamps, and historical restatement versions may be absent.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, random, time
from datetime import datetime, timezone
from pathlib import Path

REPORTS = ("资产负债表", "利润表", "现金流量表")

def clean(v):
    if v is None: return None
    try:
        if v != v: return None
    except Exception: pass
    if hasattr(v, "isoformat"):
        try: return v.isoformat()
        except Exception: pass
    return v if isinstance(v,(str,int,float,bool,list,dict)) else str(v)

def stable_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":")).encode()).hexdigest()

def provider_symbol(code):
    code=str(code).zfill(6)
    if code.startswith(("4","8","92")):
        return "bj"+code
    if code.startswith(("5","6","9")):
        return "sh"+code
    return "sz"+code

def fetch_sina_statement(ak, stock, report):
    """Fetch one Sina statement using AkShare >=1.20.88 parameter names."""
    return ak.stock_financial_report_sina(symbol=stock, indicator=report)

def clear_code_failure(state, code):
    state.setdefault("failed",{}).pop(code,None)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--shard-index",type=int,default=0)
    p.add_argument("--shard-count",type=int,default=8)
    p.add_argument("--out",default="artifacts/financials")
    p.add_argument("--sleep",type=float,default=0.25)
    p.add_argument("--resume",action="store_true")
    p.add_argument("--upload-hf",action="store_true")
    a=p.parse_args()
    if a.shard_count<1 or not 0<=a.shard_index<a.shard_count: raise SystemExit("invalid shard")
    try:
        import akshare as ak
    except Exception as e: raise SystemExit("AkShare import failed: "+repr(e))
    out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
    shard=out/f"shard-{a.shard_index}"; shard.mkdir(exist_ok=True)
    checkpoint=shard/"checkpoint.json"
    state=json.loads(checkpoint.read_text("utf-8")) if a.resume and checkpoint.exists() else {"completed":[],"failed":{}}
    # Do not let one Sina endpoint failure kill all eight shards. Build the
    # active universe from several exchange endpoints, with bounded retries.
    def fetch_frame(fn, label, attempts=4):
        last=None
        for attempt in range(attempts):
            try:
                frame=fn()
                if frame is not None and len(frame)>0:
                    print(json.dumps({"universe_source":label,"status":"success","attempt":attempt+1,"rows":len(frame)},ensure_ascii=False),flush=True)
                    return frame
                last=RuntimeError("empty response")
            except Exception as exc:
                last=exc
            if attempt+1<attempts:
                time.sleep(min(2**attempt,12)+random.random())
        print(json.dumps({"universe_source":label,"status":"failed","error":repr(last)},ensure_ascii=False),flush=True)
        return None

    frames=[]
    sources=[
      ("sse_main",lambda:ak.stock_info_sh_name_code(symbol="主板A股")),
      ("sse_star",lambda:ak.stock_info_sh_name_code(symbol="科创板")),
      ("szse_a",lambda:ak.stock_info_sz_name_code(symbol="A股列表")),
      ("bse_active",lambda:ak.stock_info_bj_name_code()),
      # Include exchange delisting registries so historical issuers are not silently excluded.
      ("sse_delisted",lambda:ak.stock_info_sh_delist(symbol="全部")),
      ("szse_delisted",lambda:ak.stock_info_sz_delist(symbol="终止上市公司")),
      ("sina_fallback",lambda:ak.stock_info_a_code_name())
    ]
    for label,fn in sources:
        frame=fetch_frame(fn,label)
        if frame is not None: frames.append((label,frame))
    if not frames:
        raise SystemExit("all exchange and fallback universe sources failed; no financial collection attempted")
    codes_set=set()
    for label,frame in frames:
        code_col=next((x for x in ("code","证券代码","A股代码","代码") if x in frame.columns),None)
        if not code_col:
            print(json.dumps({"universe_source":label,"status":"invalid_schema","columns":[str(x) for x in frame.columns]},ensure_ascii=False),flush=True)
            continue
        for value in frame[code_col].dropna().tolist():
            code=str(value).strip()
            if code.endswith(".0"): code=code[:-2]
            if code.isdigit() and len(code)<=6: codes_set.add(code.zfill(6))
    codes=sorted(codes_set)
    if not codes: raise SystemExit("universe sources returned no recognizable security codes")
    assigned=[c for i,c in enumerate(codes) if i%a.shard_count==a.shard_index]
    captured=datetime.now(timezone.utc).isoformat()
    rows=[]; stats=[]; completed=set(state.get("completed",[]))
    for n,code in enumerate(assigned,1):
        if code in completed:
            f=shard/f"{code}.jsonl.gz"
            if f.exists():
                with gzip.open(f,"rt",encoding="utf-8") as h:
                    rows.extend(json.loads(line) for line in h if line.strip())
                stats.append({"code":code,"status":"restored","rows":sum(r["security_code"]==code for r in rows)})
                continue
        stock=provider_symbol(code)
        stock_rows=[]; errors=[]
        for report in REPORTS:
            ok=False; last_error=None
            for attempt in range(4):
                try:
                    frame=fetch_sina_statement(ak,stock,report)
                    data=[] if frame is None else frame.to_dict(orient="records")
                    for item in data:
                        raw={str(k):clean(v) for k,v in item.items()}
                        stock_rows.append({
                          "dataset":"financial_statement_observation","security_code":code,
                          "provider_symbol":stock,"statement_type":report,
                          "report_period":next((str(raw[k]) for k in ("报告日","报告日期","日期","截止日期") if raw.get(k) not in (None,"")),None),
                          "first_public_at":None,"known_at":None,"captured_at":captured,
                          "source_id":"akshare.stock_financial_report_sina","source_record_id":stable_hash([stock,report,raw]),
                          "raw_payload":raw,"raw_payload_hash":stable_hash(raw),
                          "quality_status":"historical_statement_no_verified_first_public_time"
                        })
                    ok=True; break
                except Exception as e:
                    last_error=repr(e)
                    if attempt<3: time.sleep(min(2**attempt,12)+random.random())
            if not ok: errors.append({"statement_type":report,"error":last_error})
        target=shard/f"{code}.jsonl.gz"
        tmp=target.with_suffix(".tmp")
        with gzip.open(tmp,"wt",encoding="utf-8") as h:
            for row in stock_rows: h.write(json.dumps(row,ensure_ascii=False)+"\n")
        tmp.replace(target)
        rows.extend(stock_rows)
        if errors:
            state.setdefault("failed",{})[code]=errors
        else:
            clear_code_failure(state,code)
            completed.add(code); state["completed"]=sorted(completed)
        state["last_code"]=code
        checkpoint.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
        stats.append({"code":code,"status":"partial" if errors else "success","rows":len(stock_rows),"errors":errors})
        if n%25==0: print(json.dumps({"shard":a.shard_index,"processed":n,"assigned":len(assigned),"success":len(completed),"failed":len(state.get("failed",{}))}),flush=True)
        time.sleep(max(0,a.sleep))
    merged=shard/"financial-statements.jsonl.gz"
    with gzip.open(merged,"wt",encoding="utf-8") as h:
        for row in rows: h.write(json.dumps(row,ensure_ascii=False)+"\n")
    manifest={
      "dataset":"a_share_financial_statement_history","shard_index":a.shard_index,"shard_count":a.shard_count,
      "universe_codes_including_available_delist_registries":len(codes),"assigned_codes":len(assigned),"completed_codes":len(completed),
      "failed_codes":len(state.get("failed",{})),"rows":len(rows),"captured_at":captured,
      "provider":"AkShare stock_financial_report_sina (Sina)","statements":list(REPORTS),
      "file_sha256":hashlib.sha256(merged.read_bytes()).hexdigest(),
      "coverage_warning":"Universe combines current exchange snapshots, available SSE/SZSE delisting registries, and Sina fallback. Delisted coverage is only as complete as those registries and provider responses; historical financial statements for delisted issuers are not verified. Report dates are not first-publication times. Restatement/version history and strict PIT are not established.",
      "strict_pit_ready":False
    }
    (shard/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False),flush=True)
    if a.upload_hf:
        token=os.getenv("HF_TOKEN")
        if not token: raise SystemExit("HF_TOKEN missing")
        from huggingface_hub import HfApi
        api=HfApi(token=token); repo=os.getenv("HF_DATASET_REPO","yinkaka2024/longxing-stock-data")
        api.create_repo(repo_id=repo,repo_type="dataset",exist_ok=True)
        result=api.upload_folder(repo_id=repo,repo_type="dataset",folder_path=str(shard),
          path_in_repo=f"financial-statements/runs/{os.getenv('GITHUB_RUN_ID','local')}/shard-{a.shard_index}")
        print(json.dumps({"hf_upload":"success","commit_url":getattr(result,"commit_url",None)},ensure_ascii=False))
    if state.get("failed"): raise SystemExit("partial financial collection; failed symbols retained in checkpoint")
if __name__=="__main__": main()
