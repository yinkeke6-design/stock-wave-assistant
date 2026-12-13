#!/usr/bin/env python3
"""Collect BaoStock PIT financial rows for issuer candidates from a linkage artifact."""
from __future__ import annotations
import argparse,csv,gzip,json,socket,time
from pathlib import Path
import baostock as bs

TABLES=("profit","growth","operation","balance","cash_flow")
METHODS={
 "profit":"query_profit_data","growth":"query_growth_data",
 "operation":"query_operation_data","balance":"query_balance_data",
 "cash_flow":"query_cash_flow_data"
}

def read_result(rs):
    if rs.error_code!="0": raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
    fields=list(rs.fields); rows=[]
    while rs.next(): rows.append(dict(zip(fields,rs.get_row_data())))
    return fields,rows

def login():
    rs=bs.login()
    if rs.error_code!="0": raise RuntimeError(f"BaoStock login failed: {rs.error_code} {rs.error_msg}")

def load_codes(linkage_path):
    opener=gzip.open if str(linkage_path).endswith(".gz") else open
    with opener(linkage_path,"rt",encoding="utf-8") as f: report=json.load(f)
    return sorted({str(e["linked_code"]).strip() for e in report.get("edges",[]) if e.get("linked_code")})

def collect(linkage_path,output,summary_path,shard_index=0,shard_count=8,
            start_year=2025,end_year=2026,delay=0.25):
    if shard_count<1 or not 0<=shard_index<shard_count: raise ValueError("invalid shard index/count")
    codes=load_codes(linkage_path)
    assigned=[c for i,c in enumerate(codes) if i%shard_count==shard_index]
    socket.setdefaulttimeout(30)
    login()
    requests=success=errors=rows_written=0
    error_samples=[]
    out=Path(output); out.parent.mkdir(parents=True,exist_ok=True)
    try:
        with gzip.open(out,"wt",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f,fieldnames=["table","code","pubDate","statDate","payload_json"])
            writer.writeheader()
            for ci,code in enumerate(assigned,1):
                for year in range(start_year,end_year+1):
                    for quarter in range(1,5):
                        for table,method in METHODS.items():
                            requests+=1
                            last=None
                            for attempt in range(1,4):
                                try:
                                    fn=getattr(bs,method)
                                    fields,rows=read_result(fn(code=code,year=year,quarter=quarter))
                                    if not {"code","pubDate","statDate"}.issubset(fields):
                                        raise RuntimeError(f"{method} missing PIT fields: {fields}")
                                    for row in rows:
                                        if not row.get("pubDate") or not row.get("statDate"): continue
                                        writer.writerow({"table":table,"code":code,
                                            "pubDate":row["pubDate"],"statDate":row["statDate"],
                                            "payload_json":json.dumps(row,ensure_ascii=False,separators=(",",":"))})
                                        rows_written+=1
                                    success+=1
                                    break
                                except Exception as exc:
                                    last=str(exc)
                                    if attempt<3:
                                        try: bs.logout()
                                        except Exception: pass
                                        time.sleep(attempt*2)
                                        login()
                            else:
                                errors+=1
                                if len(error_samples)<30:
                                    error_samples.append({"code":code,"year":year,"quarter":quarter,
                                        "table":table,"error":last})
                            time.sleep(delay)
                if ci%25==0 or ci==len(assigned):
                    print(f"[PROGRESS] shard={shard_index}/{shard_count} codes={ci}/{len(assigned)} requests={requests} rows={rows_written} errors={errors}",flush=True)
    finally:
        try: bs.logout()
        except Exception: pass
    summary={"schema_version":1,"source":"BaoStock financial PIT APIs",
      "shard_index":shard_index,"shard_count":shard_count,
      "universe_codes":len(codes),"assigned_codes":len(assigned),
      "periods":[f"{y}Q{q}" for y in range(start_year,end_year+1) for q in range(1,5)],
      "tables":list(TABLES),"requests":requests,"successful_requests":success,
      "failed_requests":errors,"rows_written":rows_written,
      "csv_gzip":out.name,"error_samples":error_samples,
      "point_in_time_rule":"Use only rows with pubDate <= event_date; among eligible rows choose the latest pubDate per code/table/statDate."}
    sp=Path(summary_path);sp.parent.mkdir(parents=True,exist_ok=True)
    sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k!="error_samples"},ensure_ascii=False,indent=2),flush=True)
    if requests and errors/requests>0.02: raise SystemExit(f"Financial collection failure rate too high: {errors}/{requests}")
    return summary

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--linkage",required=True)
    p.add_argument("--output",required=True)
    p.add_argument("--summary",required=True)
    p.add_argument("--shard-index",type=int,default=0)
    p.add_argument("--shard-count",type=int,default=8)
    p.add_argument("--start-year",type=int,default=2025)
    p.add_argument("--end-year",type=int,default=2026)
    p.add_argument("--delay",type=float,default=0.25)
    a=p.parse_args()
    collect(a.linkage,a.output,a.summary,a.shard_index,a.shard_count,a.start_year,a.end_year,a.delay)

if __name__=="__main__": main()
