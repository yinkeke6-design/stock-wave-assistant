#!/usr/bin/env python3
"""Probe whether BaoStock exposes historical point-in-time statements before scaling collection."""
from __future__ import annotations
import argparse,gzip,json,socket,time
from collections import defaultdict
from pathlib import Path
import baostock as bs

METHODS={
 "profit":"query_profit_data","growth":"query_growth_data",
 "operation":"query_operation_data","balance":"query_balance_data",
 "cash_flow":"query_cash_flow_data"
}
YEARS=(2007,2010,2015,2020,2023,2024,2025,2026)

def read_linkage(path):
    with gzip.open(path,"rt",encoding="utf-8") as f: return json.load(f)

def sample_issuers(report,per_industry=2,max_codes=24):
    by_industry=defaultdict(set)
    for edge in report.get("edges",[]):
        code=str(edge.get("linked_code") or "").strip()
        industry=str(edge.get("industry") or "UNKNOWN").strip()
        if code: by_industry[industry].add(code)
    selected=[]
    for industry in sorted(by_industry):
        codes=sorted(by_industry[industry])
        selected.extend((industry,c) for c in codes[:per_industry])
    # Deterministic cap after one/two issuers per PIT industry.
    return selected[:max_codes]

def probe(linkage_path,output,delay=0.10,per_industry=2,max_codes=24):
    report=read_linkage(linkage_path)
    selected=sample_issuers(report,per_industry,max_codes)
    if not selected: raise RuntimeError("No linked issuers available for historical PIT probe")
    socket.setdefaulttimeout(30)
    login=bs.login()
    if login.error_code!="0": raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    totals=defaultdict(lambda:{"requests":0,"successful":0,"rows":0,"pit_fields_ok":0,"errors":0,"pub_years":set(),"sample_errors":[]})
    total_requests=0
    try:
        for industry,code in selected:
            for year in YEARS:
                for quarter in range(1,5):
                    for table,method in METHODS.items():
                        key=f"{table}:{year}"
                        s=totals[key]; s["requests"]+=1; total_requests+=1
                        try:
                            rs=getattr(bs,method)(code=code,year=year,quarter=quarter)
                            if rs.error_code!="0": raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
                            fields=list(rs.fields); n=0
                            while rs.next():
                                row=dict(zip(fields,rs.get_row_data())); n+=1
                                if row.get("pubDate") and row.get("statDate"):
                                    s["pit_fields_ok"]+=1
                                    s["pub_years"].add(str(row["pubDate"])[:4])
                            if not {"code","pubDate","statDate"}.issubset(fields):
                                raise RuntimeError(f"Missing PIT fields: {fields}")
                            s["successful"]+=1; s["rows"]+=n
                        except Exception as exc:
                            s["errors"]+=1
                            if len(s["sample_errors"])<3:
                                s["sample_errors"].append({"code":code,"quarter":quarter,"error":str(exc)[:300]})
                        time.sleep(delay)
            print(f"[PROGRESS] issuer={code} industry={industry} requests={total_requests}",flush=True)
    finally:
        try: bs.logout()
        except Exception: pass
    summary={}
    for key,v in sorted(totals.items()):
        summary[key]={**{k:x for k,x in v.items() if k not in ("pub_years","sample_errors")},
          "publication_years":sorted(v["pub_years"]),"sample_errors":v["sample_errors"]}
    result={"schema_version":1,"status":"HISTORICAL_FINANCIAL_PIT_FEASIBILITY_PROBED",
      "linkage_source_events":report.get("summary",{}).get("input_events",report.get("summary",{}).get("events")),
      "selected_issuers":[{"industry":i,"code":c} for i,c in selected],
      "years_tested":list(YEARS),"tables":list(METHODS),
      "total_requests":total_requests,"summary_by_table_year":summary,
      "limitations":["This is a deterministic feasibility sample, not full-market coverage.",
        "A successful empty response does not prove the issuer had no financial statement; it only reports API output.",
        "pubDate and statDate must both be present before a returned row can be used for PIT joins.",
        "Historical availability must be established before extending the production collector."]}
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"status":result["status"],"selected_issuers":len(selected),
      "total_requests":total_requests,"table_year_rows":{k:v["rows"] for k,v in summary.items()}},ensure_ascii=False,indent=2),flush=True)
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--linkage",required=True); p.add_argument("--output",required=True)
    p.add_argument("--delay",type=float,default=0.10)
    p.add_argument("--per-industry",type=int,default=2); p.add_argument("--max-codes",type=int,default=24)
    a=p.parse_args(); probe(a.linkage,a.output,a.delay,a.per_industry,a.max_codes)

if __name__=="__main__": main()
