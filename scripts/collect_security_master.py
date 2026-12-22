#!/usr/bin/env python3
"""Acquire exchange-listed A-share security snapshots and delisting registries.

This is a reference snapshot, not a complete historical security master. Raw
provider rows are retained; every record is source- and capture-time stamped.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, time
from datetime import datetime, timezone
from pathlib import Path

UTC=timezone.utc

def clean(v):
    if v is None: return None
    try:
        if v != v: return None
    except Exception: pass
    if hasattr(v,"isoformat"):
        try: return v.isoformat()
        except Exception: pass
    return str(v) if not isinstance(v,(str,int,float,bool,list,dict)) else v

def row_dict(row):
    return {str(k):clean(v) for k,v in row.items()}

def pick(row,*keys):
    for key in keys:
        value=row.get(key)
        if value not in (None,""): return value
    return None

def call_with_retries(fn, attempts=4, sleep=time.sleep):
    """Retry transient upstream disconnects with bounded exponential backoff."""
    last_error=None
    for attempt in range(1, attempts+1):
        try:
            return fn(), attempt
        except Exception as exc:
            last_error=exc
            if attempt >= attempts:
                raise
            sleep(min(2 ** (attempt-1), 8))
    raise last_error

def normalize(source, row, captured):
    r=row_dict(row)
    code=pick(r,"证券代码","A股代码","代码","公司代码","xxzqdm")
    name=pick(r,"证券简称","A股简称","公司简称","xxzqjc","公司名称")
    code=str(code).strip().zfill(6) if code is not None else None
    if code and code.endswith(".0"): code=code[:-2].zfill(6)
    exchange=("BSE" if source.startswith("bse") or (code and code.startswith(("4","8"))) else
              "SSE" if source.startswith("sse") or (code and code.startswith(("5","6","9"))) else
              "SZSE" if source.startswith("szse") or (code and code.startswith(("0","1","2","3"))) else None)
    status="delisted_registry" if "delist" in source else "listed_snapshot"
    # A ticker code is an observed exchange symbol, not a permanent issuer identity.
    # Never join company history on code alone: code reuse and name changes need lifecycle resolution.
    security_key=f"{exchange}:{code}" if exchange and code else None
    observation_id=hashlib.sha256(
      f"{source}|{code}|{captured}|{hashlib.sha256(json.dumps(r,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()}".encode()
    ).hexdigest()
    return {
      "security_observation_id":observation_id,
      "security_key":security_key,
      "security_id":None,
      "issuer_id":None,
      "identity_resolution_status":"unresolved_observation_only",
      "security_code":code,"security_name":str(name) if name is not None else None,
      "exchange":exchange,"status_scope":status,
      "listing_date":pick(r,"上市日期","A股上市日期","LIST_DATE","fxssrq"),
      "delisting_or_suspension_date":pick(r,"终止上市日期","暂停上市日期","DELIST_DATE"),
      "industry_snapshot":pick(r,"所属行业"),
      "source_id":source,"source_record":r,"captured_at":captured,
      "record_hash":hashlib.sha256(json.dumps(r,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest(),
      "quality_status":"snapshot_unverified_historical_coverage"
    }

def verify_remote_files(remote_files, required_files):
    """Fail closed unless every required warehouse object is visible remotely."""
    remote=set(remote_files)
    missing=sorted(set(required_files)-remote)
    if missing:
        raise RuntimeError("Hugging Face post-upload verification missing files: "+", ".join(missing))
    return sorted(set(required_files))


def write_jsonl_gz(path, rows):
    with gzip.open(path,"wt",encoding="utf-8") as f:
        for row in rows: f.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+"\n")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",default="artifacts/security-master")
    ap.add_argument("--hf-repo",default=os.getenv("HF_DATASET_REPO","yinkaka2024/longxing-stock-data"))
    ap.add_argument("--upload-hf",action="store_true")
    args=ap.parse_args()
    try:
        import akshare as ak
    except Exception as e: raise SystemExit("AkShare import failed: "+repr(e))
    out=Path(args.out); raw_dir=out/"raw"; raw_dir.mkdir(parents=True,exist_ok=True)
    captured=datetime.now(UTC).isoformat()
    calls={
      "sse_main":lambda:ak.stock_info_sh_name_code(symbol="主板A股"),
      "sse_star":lambda:ak.stock_info_sh_name_code(symbol="科创板"),
      "szse_a":lambda:ak.stock_info_sz_name_code(symbol="A股列表"),
      "bse_active":lambda:ak.stock_info_bj_name_code(),
      "sse_delist":lambda:ak.stock_info_sh_delist(symbol="全部"),
      "szse_delist":lambda:ak.stock_info_sz_delist(symbol="终止上市公司")
    }
    all_rows=[]; source_stats=[]; errors=[]
    for source,fn in calls.items():
        try:
            frame, attempts_used=call_with_retries(fn)
            rows=[] if frame is None else [row_dict(x) for x in frame.to_dict(orient="records")]
            if not rows: raise RuntimeError("source returned zero rows; not counted as success")
            raw_path=raw_dir/f"{source}.jsonl.gz"
            write_jsonl_gz(raw_path,rows)
            normalized=[normalize(source,x,captured) for x in rows]
            all_rows.extend(normalized)
            source_stats.append({"source_id":source,"status":"success","rows":len(rows),"attempts":attempts_used,"raw_file":raw_path.relative_to(out).as_posix()})
        except Exception as e:
            errors.append({"source_id":source,"error":repr(e)})
            source_stats.append({"source_id":source,"status":"failed","attempts":4,"error":repr(e)})
    # Keep duplicate code observations from different exchanges/sources for audit;
    # do not silently pick a winning source or erase lifecycle conflicts.
    securities_path=out/"security_observations.jsonl.gz"
    write_jsonl_gz(securities_path,all_rows)
    codes={r["security_code"] for r in all_rows if r["security_code"]}
    inventory=[]
    for file_path in sorted(p for p in out.rglob("*") if p.is_file() and p.name != "manifest.json"):
        inventory.append({
          "path":file_path.relative_to(out).as_posix(),
          "size_bytes":file_path.stat().st_size,
          "sha256":hashlib.sha256(file_path.read_bytes()).hexdigest()
        })
    manifest={
      "dataset":"a_share_security_master_snapshot","created_at":captured,
      "akshare_version":getattr(ak,"__version__","unknown"),
      "source_stats":source_stats,"failed_sources":errors,
      "observation_rows":len(all_rows),"distinct_codes":len(codes),
      "missing_code_rows":sum(not r["security_code"] for r in all_rows),
      "missing_name_rows":sum(not r["security_name"] for r in all_rows),
      "files":inventory,
      "coverage_warning":"Current exchange snapshots plus available delisting registries only. Does not prove complete historical security lifecycle, code/name change history, BSE delist coverage, or PIT validity.",
      "strict_pit_ready":False
    }
    (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False))
    if args.upload_hf:
        token=os.getenv("HF_TOKEN")
        if not token: raise SystemExit("HF_TOKEN missing")
        from huggingface_hub import HfApi
        api=HfApi(token=token)
        api.create_repo(repo_id=args.hf_repo,repo_type="dataset",exist_ok=True)
        path=f"reference/security-master/runs/{os.getenv('GITHUB_RUN_ID','local')}"
        result=api.upload_folder(repo_id=args.hf_repo,repo_type="dataset",folder_path=str(out),path_in_repo=path)
        remote_files=set(api.list_repo_files(repo_id=args.hf_repo,repo_type="dataset"))
        required=[f"{path}/manifest.json"]+[f"{path}/{item['path']}" for item in inventory]
        verified=verify_remote_files(remote_files,required)
        print(json.dumps({"hf_upload":"uploaded_and_verified","repo_id":args.hf_repo,"path":path,
          "verified_file_count":len(verified),"verified_files":verified,
          "commit_url":getattr(result,"commit_url",None)},ensure_ascii=False))
    if errors: raise SystemExit(f"{len(errors)} source(s) failed; partial snapshot only")

if __name__=="__main__": main()
