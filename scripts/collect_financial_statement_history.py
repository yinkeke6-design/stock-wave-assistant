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

def shard_for_security(code, shard_count):
    if not isinstance(shard_count, int) or shard_count < 1:
        raise ValueError("shard_count must be a positive integer")
    normalized = str(code).strip().zfill(6)
    digest = hashlib.sha256(normalized.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % shard_count

def require_complete_universe_sources(audit):
    if not audit.get("required_sources_complete", False):
        missing = audit.get("failed_or_missing_required_sources", [])
        raise SystemExit("required exchange universe sources incomplete: " + ",".join(missing))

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

def classify_statement_result(row_count=None, error=None, attempted=True):
    if not attempted: return "not_attempted"
    if error is not None: return "failed"
    if row_count == 0: return "empty"
    if isinstance(row_count, int) and row_count > 0: return "success"
    return "not_attempted"

def summarize_universe_sources(source_status):
    required = ("sse_main", "sse_star", "szse_a", "bse_active")
    missing = [name for name in required if source_status.get(name) != "success"]
    return {
        "required_sources": list(required),
        "failed_or_missing_required_sources": missing,
        "required_sources_complete": not missing,
        "optional_sources": ["sina_fallback"],
        "optional_sources_status": source_status.get("sina_fallback", "not_attempted")
    }

def summarize_pit_readiness(rows):
    """Conservative PIT gate: never infer publication/knowledge time from report period."""
    total = 0
    ready = 0
    reasons = {}
    for row in rows:
        total += 1
        missing = []
        parsed = {}
        for field in ("first_public_at", "known_at", "captured_at"):
            value = row.get(field)
            if not value:
                missing.append(field + ":missing")
                continue
            try:
                stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    missing.append(field + ":timezone_missing")
                else:
                    parsed[field] = stamp.astimezone(timezone.utc)
            except (TypeError, ValueError):
                missing.append(field + ":invalid")
        if all(key in parsed for key in ("first_public_at", "known_at", "captured_at")):
            if parsed["known_at"] < parsed["first_public_at"]:
                missing.append("known_before_first_publication")
            if parsed["known_at"] > parsed["captured_at"]:
                missing.append("known_after_capture")
            if parsed["first_public_at"] > parsed["captured_at"]:
                missing.append("publication_after_capture")
        if row.get("time_semantics_verified") is not True:
            missing.append("source_time_semantics_unverified")
        if row.get("source_time_precision") != "timestamp":
            missing.append("source_time_not_intraday_verified")
        if not missing:
            ready += 1
        else:
            for reason in missing:
                reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "observations": total,
        "pit_ready_observations": ready,
        "not_pit_ready_observations": total - ready,
        "pit_ready_ratio": ready / total if total else 0.0,
        "reason_counts": reasons,
        "strict_pit_ready": total > 0 and ready == total,
    }

def strict_pit_admission_ready(pit_readiness, universe_complete, coverage_rows, assigned_codes, observation_rows):
    """Overall PIT admission also requires a complete, non-empty collection universe."""
    return bool(
        pit_readiness.get("strict_pit_ready", False)
        and universe_complete is True
        and assigned_codes > 0
        and observation_rows > 0
        and coverage_rows
        and all(item.get("status") == "success" for item in coverage_rows)
    )

def build_statement_coverage(codes, coverage_state):
    result=[]
    for code in codes:
        per_code=coverage_state.get(code,{})
        for statement in REPORTS:
            detail=per_code.get(statement,{})
            result.append({"security_code":code,"statement_type":statement,
                "status":detail.get("status","not_attempted"),"rows":detail.get("rows",0),
                "attempts":detail.get("attempts"),"error":detail.get("error"),
                "updated_at":detail.get("updated_at")})
    return result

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
    state=json.loads(checkpoint.read_text("utf-8")) if a.resume and checkpoint.exists() else {"completed":[],"failed":{},"coverage":{}}
    state.setdefault("coverage", {})
    # Do not let one Sina endpoint failure kill all eight shards. Build the
    # active universe from several exchange endpoints, with bounded retries.
    universe_source_status={}
    def fetch_frame(fn, label, attempts=4):
        last=None
        for attempt in range(attempts):
            try:
                frame=fn()
                if frame is not None and len(frame)>0:
                    universe_source_status[label]="success"
                    print(json.dumps({"universe_source":label,"status":"success","attempt":attempt+1,"rows":len(frame)},ensure_ascii=False),flush=True)
                    return frame
                last=RuntimeError("empty response")
            except Exception as exc:
                last=exc
            if attempt+1<attempts:
                time.sleep(min(2**attempt,12)+random.random())
        universe_source_status[label]="failed"
        print(json.dumps({"universe_source":label,"status":"failed","error":repr(last)},ensure_ascii=False),flush=True)
        return None

    frames=[]
    sources=[
      ("sse_main",lambda:ak.stock_info_sh_name_code(symbol="主板A股")),
      ("sse_star",lambda:ak.stock_info_sh_name_code(symbol="科创板")),
      ("szse_a",lambda:ak.stock_info_sz_name_code(symbol="A股列表")),
      ("bse_active",lambda:ak.stock_info_bj_name_code()),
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
            universe_source_status[label]="invalid_schema"
            print(json.dumps({"universe_source":label,"status":"invalid_schema","columns":[str(x) for x in frame.columns]},ensure_ascii=False),flush=True)
            continue
        for value in frame[code_col].dropna().tolist():
            code=str(value).strip()
            if code.endswith(".0"): code=code[:-2]
            if code.isdigit() and len(code)<=6: codes_set.add(code.zfill(6))
    codes=sorted(codes_set)
    if not codes: raise SystemExit("universe sources returned no recognizable security codes")
    universe_source_audit=summarize_universe_sources(universe_source_status)
    assigned=[c for c in codes if shard_for_security(c,a.shard_count)==a.shard_index]
    captured=datetime.now(timezone.utc).isoformat()
    rows=[]; stats=[]; completed=set(state.get("completed",[]))
    for n,code in enumerate(assigned,1):
        prior=state["coverage"].get(code,{})
        all_statements_verified=all(prior.get(report,{}).get("status")=="success" for report in REPORTS)
        if code in completed and all_statements_verified:
            f=shard/f"{code}.jsonl.gz"
            if f.exists():
                with gzip.open(f,"rt",encoding="utf-8") as h:
                    restored=[json.loads(line) for line in h if line.strip()]
                rows.extend(restored)
                stats.append({"code":code,"status":"restored","rows":len(restored)})
                continue
        stock=provider_symbol(code)
        stock_rows=[]; errors=[]
        per_statement=state["coverage"].setdefault(code,{})
        for report in REPORTS:
            ok=False; last_error=None
            for attempt in range(4):
                try:
                    frame=fetch_sina_statement(ak,stock,report)
                    data=[] if frame is None else frame.to_dict(orient="records")
                    per_statement[report]={"status":classify_statement_result(row_count=len(data)),
                        "rows":len(data),"attempts":attempt+1,"updated_at":datetime.now(timezone.utc).isoformat()}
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
            if not ok:
                errors.append({"statement_type":report,"error":last_error})
                per_statement[report]={"status":"failed","rows":0,"attempts":4,"error":last_error,
                    "updated_at":datetime.now(timezone.utc).isoformat()}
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
        if all(per_statement.get(report,{}).get("status")=="success" for report in REPORTS):
            completed.add(code)
        else:
            completed.discard(code)
        state["completed"]=sorted(completed)
        state["last_code"]=code
        checkpoint.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
        stats.append({"code":code,"status":"success" if all(per_statement.get(report,{}).get("status")=="success" for report in REPORTS) else "partial","rows":len(stock_rows),"errors":errors})
        if n%25==0: print(json.dumps({"shard":a.shard_index,"processed":n,"assigned":len(assigned),"success":len(completed),"failed":len(state.get("failed",{}))}),flush=True)
        time.sleep(max(0,a.sleep))
    merged=shard/"financial-statements.jsonl.gz"
    with gzip.open(merged,"wt",encoding="utf-8") as h:
        for row in rows: h.write(json.dumps(row,ensure_ascii=False)+"\n")
    coverage_rows=build_statement_coverage(assigned,state["coverage"])
    coverage_path=shard/"coverage.jsonl"
    coverage_path.write_text("".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in coverage_rows),encoding="utf-8")
    coverage_counts={status:sum(x["status"]==status for x in coverage_rows)
                     for status in ("success","empty","failed","not_attempted")}
    pit_readiness = summarize_pit_readiness(rows)
    manifest={
      "dataset":"a_share_financial_statement_history","shard_index":a.shard_index,"shard_count":a.shard_count,
      "universe_active_codes":len(codes),"assigned_codes":len(assigned),
      "universe_source_status":universe_source_status,
      "universe_source_audit":universe_source_audit,
      "active_universe_source_complete":universe_source_audit["required_sources_complete"],
      "completed_codes":sum(code in completed for code in assigned),
      "failed_codes":sum(code in state.get("failed",{}) for code in assigned),
      "statement_coverage_rows":len(coverage_rows),"statement_coverage_counts":coverage_counts,
      "coverage_ledger":"coverage.jsonl",
      "incomplete_codes":sum(not all(state["coverage"].get(code,{}).get(report,{}).get("status")=="success" for report in REPORTS) for code in assigned),
      "rows":len(rows),"captured_at":captured,
      "provider":"AkShare stock_financial_report_sina (Sina)","statements":list(REPORTS),
      "file_sha256":hashlib.sha256(merged.read_bytes()).hexdigest(),
      "coverage_warning":"Active-code universe only; delisted issuers are not covered. Report dates are not first-publication times. Restatement/version history and strict PIT are not established.",
      "pit_readiness":pit_readiness,
      "pit_observation_timestamps_ready":pit_readiness["strict_pit_ready"],
      "strict_pit_ready":strict_pit_admission_ready(
          pit_readiness,
          universe_source_audit["required_sources_complete"],
          coverage_rows,
          len(assigned),
          len(rows)
      )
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
    require_complete_universe_sources(universe_source_audit)
    if any(row["status"] != "success" for row in coverage_rows): raise SystemExit("partial financial collection; inspect coverage.jsonl and checkpoint.json")
if __name__=="__main__": main()
