#!/usr/bin/env python3
"""Collect monthly point-in-time BaoStock industry snapshots from preserved A-share dates."""
from __future__ import annotations
import argparse,csv,gzip,json,socket,sys,time
from collections import defaultdict
from pathlib import Path
import baostock as bs

FIELDS=("updateDate","code","code_name","industry","industryClassification")

def month_end_dates(daily_path,start_date="2006-12-01"):
    last={}
    with gzip.open(daily_path,"rt",newline="",encoding="utf-8-sig") as f:
        reader=csv.DictReader(f)
        if "date" not in (reader.fieldnames or []): raise ValueError("daily file has no date column")
        for row in reader:
            day=(row.get("date") or "")[:10]
            if len(day)==10 and day>=start_date:
                month=day[:7]
                if day>last.get(month,""): last[month]=day
    return [last[k] for k in sorted(last)]

def read_result(rs):
    if rs.error_code!="0": raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
    fields=list(rs.fields); rows=[]
    while rs.next(): rows.append(list(rs.get_row_data()))
    return fields,rows

def query_snapshot(day):
    last=None
    for attempt in range(1,4):
        try:
            fields,rows=read_result(bs.query_stock_industry(date=day))
            return fields,rows,None
        except Exception as exc:
            last=str(exc)
            print(f"[ERROR] industry {day} attempt {attempt}/3: {last}",flush=True)
            if attempt<3:
                try: bs.logout()
                except Exception: pass
                time.sleep(attempt*3)
                login()
    return [],[],last

def login():
    rs=bs.login()
    if rs.error_code!="0": raise RuntimeError(f"BaoStock login failed: {rs.error_code} {rs.error_msg}")

def collect(daily_path,output_csv,summary_path,start_date="2006-12-01"):
    dates=month_end_dates(daily_path,start_date)
    if not dates: raise SystemExit("No month-end trading dates in preserved daily dataset")
    out=Path(output_csv); out.parent.mkdir(parents=True,exist_ok=True)
    summary={"schema_version":1,"source":"BaoStock query_stock_industry(date=...)",
      "snapshot_frequency":"monthly last trading session; previous-snapshot as-of use is required to avoid lookahead",
      "start_date":start_date,"requested_snapshots":len(dates),"snapshots":[],
      "limitations":[
        "Monthly snapshots are not daily point-in-time membership; they can be stale between snapshots.",
        "The returned updateDate is retained per row; historical revisions and retroactive corrections cannot be independently ruled out.",
        "BaoStock SDK does not expose query_stock_concept; this dataset covers industry only.",
        "Industry taxonomy and category names change across historical periods; cross-era normalization is still required.",
        "Historical ST/delisting and full-universe coverage remain incomplete."
      ]}
    totals=defaultdict(int); all_codes=set(); nonempty=0; errors=0
    socket.setdefaulttimeout(25)
    login()
    try:
        with gzip.open(out,"wt",newline="",encoding="utf-8") as f:
            writer=csv.writer(f); writer.writerow(["snapshot_date",*FIELDS])
            for idx,day in enumerate(dates,1):
                print(f"[SNAPSHOT] {idx}/{len(dates)} {day}",flush=True)
                fields,rows,error=query_snapshot(day)
                if error:
                    errors+=1; summary["snapshots"].append({"date":day,"ok":False,"error":error,"rows":0})
                    continue
                if not set(FIELDS).issubset(fields):
                    errors+=1; summary["snapshots"].append({"date":day,"ok":False,"error":f"Unexpected fields: {fields}","rows":len(rows)})
                    continue
                pos={k:fields.index(k) for k in FIELDS}
                codes=set(); categories=set(); updates=[]
                for row in rows:
                    code=row[pos["code"]] if len(row)>pos["code"] else ""
                    if not code: continue
                    codes.add(code); all_codes.add(code)
                    industry=row[pos["industry"]] if len(row)>pos["industry"] else ""
                    classification=row[pos["industryClassification"]] if len(row)>pos["industryClassification"] else ""
                    if industry: categories.add(industry)
                    if classification: totals[classification]+=1
                    updates.append(row[pos["updateDate"]] if len(row)>pos["updateDate"] else "")
                    writer.writerow([day,*[row[pos[k]] if len(row)>pos[k] else "" for k in FIELDS]])
                if rows: nonempty+=1
                summary["snapshots"].append({"date":day,"ok":True,"rows":len(rows),
                    "distinct_codes":len(codes),"nonempty_industry_codes":sum(1 for row in rows if row[pos["industry"]]),
                    "distinct_industries":len(categories),"min_update_date":min((x for x in updates if x),default=None),
                    "max_update_date":max((x for x in updates if x),default=None)})
                time.sleep(.2)
    finally:
        try: bs.logout()
        except Exception: pass
    summary["coverage"]={"first_snapshot":dates[0],"last_snapshot":dates[-1],
      "requested_months":len(dates),"nonempty_months":nonempty,"failed_months":errors,
      "unique_codes_seen":len(all_codes),"rows_written":sum(x.get("rows",0) for x in summary["snapshots"]),
      "classification_types_row_counts":dict(totals),"csv_gzip":out.name}
    sp=Path(summary_path); sp.parent.mkdir(parents=True,exist_ok=True)
    sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(summary["coverage"],ensure_ascii=False,indent=2),flush=True)
    if errors or nonempty<max(1,int(len(dates)*.9)): raise SystemExit("Industry snapshot coverage validation failed")
    return summary

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--daily",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--output",default="industry-output/industry-snapshots.csv.gz")
    p.add_argument("--summary",default="industry-output/industry-summary.json")
    p.add_argument("--start-date",default="2006-12-01")
    a=p.parse_args()
    if not Path(a.daily).exists(): raise SystemExit(f"Missing preserved daily dataset: {a.daily}")
    collect(a.daily,a.output,a.summary,a.start_date)

if __name__=="__main__": main()
