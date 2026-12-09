#!/usr/bin/env python3
"""Collect monthly point-in-time BaoStock industry snapshots from preserved A-share dates."""
from __future__ import annotations
import argparse,csv,gzip,json,socket,sys,time,datetime as dt
from collections import defaultdict
from pathlib import Path
import baostock as bs

FIELDS=("updateDate","code","code_name","industry","industryClassification")

def month_end_dates_from_calendar(fields,rows,start_date="2006-12-01"):
    if "calendar_date" not in fields or "is_trading_day" not in fields:
        raise ValueError(f"trade calendar fields missing: {fields}")
    date_i=fields.index("calendar_date"); trading_i=fields.index("is_trading_day")
    last={}
    for row in rows:
        day=(row[date_i] or "")[:10]
        if len(day)==10 and day>=start_date and row[trading_i]=="1":
            month=day[:7]
            if day>last.get(month,""): last[month]=day
    return [last[k] for k in sorted(last)]

def shard_dates(dates,shard_index=0,shard_count=1):
    if shard_count<1 or shard_index<0 or shard_index>=shard_count:
        raise ValueError("Invalid shard index/count")
    return [day for idx,day in enumerate(dates) if idx%shard_count==shard_index]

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

def collect(output_csv,summary_path,start_date="2006-12-01",shard_index=0,shard_count=1):
    socket.setdefaulttimeout(25)
    login()
    try:
        calendar_fields,calendar_rows=read_result(bs.query_trade_dates(start_date=start_date,
            end_date=(dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=8)).date().isoformat()))
        all_dates=month_end_dates_from_calendar(calendar_fields,calendar_rows,start_date)
        dates=shard_dates(all_dates,shard_index,shard_count)
    except Exception:
        try: bs.logout()
        except Exception: pass
        raise
    if not dates:
        try: bs.logout()
        except Exception: pass
        raise SystemExit("BaoStock trade calendar returned no month-end trading dates")
    out=Path(output_csv); out.parent.mkdir(parents=True,exist_ok=True)
    summary={"schema_version":1,"source":"BaoStock query_trade_dates + query_stock_industry(date=...)",
      "snapshot_frequency":"monthly last trading session; previous-snapshot as-of use is required to avoid lookahead",
      "start_date":start_date,"shard_index":shard_index,"shard_count":shard_count,"calendar_trading_days":sum(1 for row in calendar_rows if row[calendar_fields.index("is_trading_day")]=="1"),"requested_snapshots":len(dates),"snapshots":[],
      "limitations":[
        "Monthly snapshots are not daily point-in-time membership; they can be stale between snapshots.",
        "The returned updateDate is retained per row; historical revisions and retroactive corrections cannot be independently ruled out.",
        "BaoStock SDK does not expose query_stock_concept; this dataset covers industry only.",
        "Industry taxonomy and category names change across historical periods; cross-era normalization is still required.",
        "Historical ST/delisting and full-universe coverage remain incomplete."
      ]}
    totals=defaultdict(int); all_codes=set(); nonempty=0; errors=0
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
      "requested_months":len(dates),"nonempty_months":nonempty,"failed_months":errors,"shard_index":shard_index,"shard_count":shard_count,
      "unique_codes_seen":len(all_codes),"rows_written":sum(x.get("rows",0) for x in summary["snapshots"]),
      "classification_types_row_counts":dict(totals),"csv_gzip":out.name}
    sp=Path(summary_path); sp.parent.mkdir(parents=True,exist_ok=True)
    sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(summary["coverage"],ensure_ascii=False,indent=2),flush=True)
    if errors or nonempty<max(1,int(len(dates)*.9)): raise SystemExit("Industry snapshot coverage validation failed")
    return summary

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="industry-output/industry-snapshots.csv.gz")
    p.add_argument("--summary",default="industry-output/industry-summary.json")
    p.add_argument("--start-date",default="2006-12-01")
    p.add_argument("--shard-index",type=int,default=0)
    p.add_argument("--shard-count",type=int,default=1)
    a=p.parse_args()
    collect(a.output,a.summary,a.start_date,a.shard_index,a.shard_count)

if __name__=="__main__": main()
