#!/usr/bin/env python3
"""Probe BaoStock historical point-in-time statements with resumable JSONL checkpoints."""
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
# BaoStock quarterly financial interfaces are available from 2007 onward.
YEARS=tuple(range(2007,2027))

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
        selected.extend((industry,c) for c in sorted(by_industry[industry])[:per_industry])
    return selected[:max_codes]

def load_checkpoint(path):
    completed={}
    if not path.exists(): return completed
    with path.open("r",encoding="utf-8") as f:
        for line in f:
            try:
                item=json.loads(line)
                completed[item["key"]]=item
            except (ValueError,KeyError):
                continue
    return completed

def probe(linkage_path,output,delay=0.10,per_industry=2,max_codes=24,
          checkpoint_dir="probe-checkpoint",resume=True):
    report=read_linkage(linkage_path)
    selected=sample_issuers(report,per_industry,max_codes)
    if not selected: raise RuntimeError("No linked issuers available for historical PIT probe")
    checkpoint_path=Path(checkpoint_dir)/"requests.jsonl"
    checkpoint_path.parent.mkdir(parents=True,exist_ok=True)
    completed=load_checkpoint(checkpoint_path) if resume else {}
    if not resume and checkpoint_path.exists(): checkpoint_path.unlink()
    socket.setdefaulttimeout(30)
    login=bs.login()
    if login.error_code!="0": raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    new_requests=0
    try:
        with checkpoint_path.open("a",encoding="utf-8") as checkpoint:
            for industry,code in selected:
                issuer_new=0
                for year in YEARS:
                    for quarter in range(1,5):
                        for table,method in METHODS.items():
                            key=f"{code}|{year}|{quarter}|{table}"
                            if key in completed and completed[key].get("successful"): continue
                            item={"key":key,"code":code,"industry":industry,
                                  "year":year,"quarter":quarter,"table":table,
                                  "successful":False,"rows":0,"pit_fields_ok":0,
                                  "publication_years":[],"error":None}
                            try:
                                rs=getattr(bs,method)(code=code,year=year,quarter=quarter)
                                if rs.error_code!="0": raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
                                fields=list(rs.fields)
                                if not {"code","pubDate","statDate"}.issubset(fields):
                                    raise RuntimeError(f"Missing PIT fields: {fields}")
                                while rs.next():
                                    row=dict(zip(fields,rs.get_row_data()))
                                    item["rows"]+=1
                                    if row.get("pubDate") and row.get("statDate"):
                                        item["pit_fields_ok"]+=1
                                        py=str(row["pubDate"])[:4]
                                        if py not in item["publication_years"]:
                                            item["publication_years"].append(py)
                                item["successful"]=True
                            except Exception as exc:
                                item["error"]=str(exc)[:300]
                            checkpoint.write(json.dumps(item,ensure_ascii=False)+"\n")
                            checkpoint.flush()
                            completed[key]=item
                            new_requests+=1
                            issuer_new+=1
                            time.sleep(delay)
                print(f"[PROGRESS] issuer={code} industry={industry} new_requests={issuer_new} total_completed={len(completed)}",flush=True)
    finally:
        try: bs.logout()
        except Exception: pass

    totals=defaultdict(lambda:{"requests":0,"successful":0,"rows":0,"pit_fields_ok":0,
                                "errors":0,"pub_years":set(),"sample_errors":[]})
    for item in completed.values():
        key=f'{item["table"]}:{item["year"]}'
        s=totals[key]; s["requests"]+=1
        s["successful"]+=int(item["successful"])
        s["rows"]+=item["rows"]; s["pit_fields_ok"]+=item["pit_fields_ok"]
        if not item["successful"]:
            s["errors"]+=1
            if len(s["sample_errors"])<3:
                s["sample_errors"].append({"code":item["code"],"quarter":item["quarter"],"error":item["error"]})
        s["pub_years"].update(item["publication_years"])
    summary={}
    for key,v in sorted(totals.items()):
        summary[key]={**{k:x for k,x in v.items() if k not in ("pub_years","sample_errors")},
          "publication_years":sorted(v["pub_years"]),"sample_errors":v["sample_errors"]}
    expected=len(selected)*len(YEARS)*4*len(METHODS)
    result={"schema_version":2,"status":"HISTORICAL_FINANCIAL_PIT_FEASIBILITY_PROBED",
      "linkage_source_events":report.get("summary",{}).get("input_events",report.get("summary",{}).get("events")),
      "selected_issuers":[{"industry":i,"code":c} for i,c in selected],
      "years_tested":list(YEARS),"tables":list(METHODS),
      "total_requests":len(completed),"expected_requests":expected,
      "new_requests_this_run":new_requests,"resumed":bool(resume),
      "summary_by_table_year":summary,
      "limitations":["Stratified sample only; not full-market coverage.",
        "Successful empty responses do not prove no historical statement existed.",
        "Both pubDate and statDate are required for PIT use; pubDate must be on or before the simulated decision date.",
        "This feasibility probe does not validate statement restatements or completeness of all quarterly filings."]}
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"status":result["status"],"issuers":len(selected),
      "completed_requests":len(completed),"expected_requests":expected,
      "new_requests":new_requests,"errors":sum(v["errors"] for v in summary.values())},
      ensure_ascii=False,indent=2),flush=True)
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--linkage",required=True); p.add_argument("--output",required=True)
    p.add_argument("--delay",type=float,default=0.10)
    p.add_argument("--per-industry",type=int,default=2); p.add_argument("--max-codes",type=int,default=24)
    p.add_argument("--checkpoint-dir",default="probe-checkpoint")
    p.add_argument("--no-resume",action="store_true")
    a=p.parse_args()
    probe(a.linkage,a.output,a.delay,a.per_industry,a.max_codes,a.checkpoint_dir,not a.no_resume)

if __name__=="__main__": main()
