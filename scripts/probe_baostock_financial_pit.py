#!/usr/bin/env python3
"""Probe BaoStock financial statement schemas for publication-date-safe PIT joins."""
from __future__ import annotations
import argparse, json, socket, time
from pathlib import Path
import baostock as bs

METHODS=("query_profit_data","query_growth_data","query_operation_data",
         "query_balance_data","query_cash_flow_data")

def read_result(rs):
    if rs.error_code!="0":
        raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
    fields=list(rs.fields); rows=[]
    while rs.next(): rows.append(dict(zip(fields,rs.get_row_data())))
    return fields,rows

def latest_published_statement(rows,event_date):
    eligible=[row for row in rows if row.get("pubDate") and row["pubDate"]<=event_date]
    return max(eligible,key=lambda row:(row.get("pubDate",""),row.get("statDate",""))) if eligible else None

def probe(code="sh.600000",year=2025,quarter=3):
    socket.setdefaulttimeout(25)
    login=bs.login()
    if login.error_code!="0": raise RuntimeError(f"BaoStock login failed: {login.error_msg}")
    results={}
    try:
        for method in METHODS:
            fn=getattr(bs,method,None)
            if fn is None:
                results[method]={"ok":False,"error":"SDK method unavailable","fields":[],"rows":0}
                continue
            last=None
            for attempt in range(1,4):
                try:
                    fields,rows=read_result(fn(code=code,year=year,quarter=quarter))
                    results[method]={"ok":True,"fields":fields,"rows":len(rows),
                        "has_pubDate":"pubDate" in fields,"has_statDate":"statDate" in fields,
                        "sample":rows[:2]}
                    break
                except Exception as exc:
                    last=str(exc)
                    if attempt<3: time.sleep(attempt*2)
            else:
                results[method]={"ok":False,"error":last,"fields":[],"rows":0}
    finally:
        try: bs.logout()
        except Exception: pass
    required=[name for name in METHODS if not (
        results.get(name,{}).get("ok") and results[name].get("has_pubDate")
        and results[name].get("has_statDate"))]
    report={"schema_version":1,"source":"BaoStock financial statement query APIs",
        "probe_code":code,"report_year":year,"report_quarter":quarter,
        "point_in_time_join_keys":["code","pubDate","statDate"],
        "all_tables_pit_capable":not required,"tables_missing_pit_fields":required,
        "tables":results,
        "rule":"A statement is eligible only when pubDate <= event_date; statDate alone must never be used as the availability date."}
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--code",default="sh.600000")
    p.add_argument("--year",type=int,default=2025)
    p.add_argument("--quarter",type=int,default=3)
    p.add_argument("--output",default="financial-pit-schema-probe.json")
    a=p.parse_args()
    report=probe(a.code,a.year,a.quarter)
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="tables"},ensure_ascii=False,indent=2))
    for name,table in report["tables"].items():
        print(name, "fields=",table.get("fields"),"rows=",table.get("rows"),"sample=",table.get("sample"))
    if not report["all_tables_pit_capable"]:
        raise SystemExit("One or more BaoStock financial tables lack pubDate/statDate; do not build PIT joins from statDate only.")

if __name__=="__main__": main()
