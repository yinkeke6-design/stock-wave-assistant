#!/usr/bin/env python3
"""Derive daily market breadth and observed suspension transitions from raw daily bars.

This is explicitly an observation-derived dataset: missing rows are not silently
classified as suspensions, and it does not reconstruct historical exchange limit rules.
"""
import argparse, csv, gzip, hashlib, json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

def open_text(path):
    p=Path(path)
    return gzip.open(p,"rt",encoding="utf-8",newline="") if p.suffix==".gz" else p.open("r",encoding="utf-8",newline="")

def derive(source, out):
    source=Path(source); out=Path(out); out.mkdir(parents=True,exist_ok=True)
    by_day=defaultdict(list); by_code=defaultdict(list)
    with open_text(source) as f:
        reader=csv.DictReader(f)
        required={"date","code","close","preclose","volume","amount","tradestatus","pctChg","isST"}
        missing=required-set(reader.fieldnames or [])
        if missing: raise ValueError("daily source missing fields: "+",".join(sorted(missing)))
        for row in reader:
            day=row["date"].strip(); code=row["code"].strip()
            if not day or not code: continue
            by_day[day].append(row); by_code[code].append(row)
    breadth_path=out/"market_breadth_daily.csv"
    with breadth_path.open("w",encoding="utf-8",newline="") as f:
        fields=["date","observed_securities","advancers","decliners","unchanged","unknown_change",
                "suspended_observed","trading_observed","total_amount","total_volume",
                "advance_decline_ratio","source","calculated_at"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for day,rows in sorted(by_day.items()):
            up=down=flat=unknown=susp=trading=0; amount=volume=0.0
            for r in rows:
                try:
                    status=str(r["tradestatus"]).strip()
                    if status=="0": susp+=1
                    elif status=="1": trading+=1
                    else: unknown+=1
                    pct=float(r["pctChg"])
                    if pct>0: up+=1
                    elif pct<0: down+=1
                    elif pct==0: flat+=1
                    else: unknown+=1
                except (ValueError,TypeError): unknown+=1
                try: amount+=float(r["amount"] or 0)
                except ValueError: pass
                try: volume+=float(r["volume"] or 0)
                except ValueError: pass
            w.writerow({"date":day,"observed_securities":len(rows),"advancers":up,"decliners":down,
                "unchanged":flat,"unknown_change":unknown,"suspended_observed":susp,
                "trading_observed":trading,"total_amount":f"{amount:.4f}","total_volume":f"{volume:.4f}",
                "advance_decline_ratio":f"{up/down:.6f}" if down else "",
                "source":"BaoStock daily rows; observed universe only",
                "calculated_at":datetime.now(timezone.utc).isoformat()})
    suspension_path=out/"suspension_observations.csv"
    transitions=0
    with suspension_path.open("w",encoding="utf-8",newline="") as f:
        fields=["code","date","tradestatus","observation","previous_observed_date","previous_tradestatus",
                "source","evidence_limit"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for code,rows in sorted(by_code.items()):
            rows.sort(key=lambda x:x["date"]); prev=None
            for r in rows:
                status=str(r["tradestatus"]).strip()
                if status=="0":
                    w.writerow({"code":code,"date":r["date"],"tradestatus":status,
                        "observation":"provider_marked_non_trading",
                        "previous_observed_date":prev["date"] if prev else "",
                        "previous_tradestatus":prev["tradestatus"] if prev else "",
                        "source":"BaoStock tradestatus","evidence_limit":"Observed rows only; not exchange notice verification"})
                    transitions+=1
                prev=r
    source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
    manifest={"schema_version":1,"source_file":str(source),"source_sha256":source_hash,
        "source":"BaoStock daily_all.csv.gz","market_breadth_days":len(by_day),
        "securities_observed":len(by_code),"suspension_observations":transitions,
        "coverage_status":"partial_inherited","pit_ready":False,
        "limitations":["Derived only from source rows actually present; missing securities/dates are not interpreted as suspensions.",
          "tradestatus=0 is a provider observation, not a substitute for exchange suspension/resumption notices.",
          "Daily breadth universe is limited to the source file's observed securities and date coverage.",
          "No historical price-limit/ST/board rule reconstruction is performed."],
        "generated_at":datetime.now(timezone.utc).isoformat()}
    (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),"utf-8")
    print(json.dumps(manifest,ensure_ascii=False))
    return manifest

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",required=True); p.add_argument("--output",default="derived-market-history")
    a=p.parse_args(); derive(a.input,a.output)

if __name__=="__main__": main()
