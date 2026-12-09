#!/usr/bin/env python3
"""Auditable first-pass A-share box-breakout backtest over the preserved BaoStock artifact.

Memory-safe implementation: DuckDB streams rows ordered by security; rolling windows
and forward paths are evaluated one security at a time in Python.
"""
from __future__ import annotations
import argparse, json, math, bisect, tempfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

def summarize(trades):
    if not trades:
        return {"trades":0,"win_rate":None,"profit_factor":None,"net_return_pct":None,
                "max_drawdown_pct":None,"avg_return_pct":None}
    returns=[t["net_return"] for t in trades]
    wins=[x for x in returns if x>0]
    losses=[x for x in returns if x<0]
    equity=peak=1.0
    max_dd=0.0
    for r in returns:
        equity *= (1+r); peak=max(peak,equity); max_dd=min(max_dd,equity/peak-1)
    gross_win=sum(wins); gross_loss=abs(sum(losses))
    compounded=math.prod(1+x for x in returns)-1
    first=date.fromisoformat(trades[0]["entry_date"])
    last=date.fromisoformat(trades[-1]["exit_date"])
    years=max((last-first).days/365.25,1/365.25)
    annualized=((1+compounded)**(1/years)-1)*100 if compounded>-1 else -100.0
    return {"trades":len(trades),"win_rate":round(len(wins)/len(trades)*100,2),
        "profit_factor":round(gross_win/gross_loss,3) if gross_loss else (None if not wins else "inf"),
        "net_return_pct":round(compounded*100,2),
        "simple_return_sum_pct":round(sum(returns)*100,2),
        "annualized_return_pct":round(annualized,2),
        "max_drawdown_pct":round(max_dd*100,2),"avg_return_pct":round(sum(returns)/len(returns)*100,3),
        "first_entry":trades[0]["entry_date"],"last_exit":trades[-1]["exit_date"]}

def load_bars(path):
    import duckdb
    con=duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET memory_limit='8GB'")
    con.execute("SET temp_directory='/tmp/duckdb-backtest-spill'")
    csv_path=str(path).replace("\\","/").replace("'","''")
    con.execute(f"""
      CREATE VIEW bars AS
      SELECT CAST(date AS DATE) d, code,
        TRY_CAST(open AS DOUBLE) o, TRY_CAST(high AS DOUBLE) h,
        TRY_CAST(low AS DOUBLE) l, TRY_CAST(close AS DOUBLE) c,
        TRY_CAST(volume AS DOUBLE) v, CAST(isST AS VARCHAR) st,
        CAST(tradestatus AS VARCHAR) ts
      FROM read_csv('{csv_path}', header=true, all_varchar=true, ignore_errors=false)
      WHERE TRY_CAST(close AS DOUBLE)>0 AND TRY_CAST(open AS DOUBLE)>0
        AND TRY_CAST(high AS DOUBLE)>0 AND TRY_CAST(low AS DOUBLE)>0
        AND TRY_CAST(volume AS DOUBLE)>=0
    """)
    return con

def process_security(code, bars):
    # bars: date, open, high, low, close, volume, ST, trade status
    trading=[i for i,b in enumerate(bars) if b[7]=='1']
    eligible=[i for i in trading if (bars[i][6] or '0')!='1']
    dates=[bars[i][0] for i in trading]
    candidates=[]
    for pos in range(20,len(eligible)):
        cur=bars[eligible[pos]]
        prior=[bars[i] for i in eligible[pos-20:pos]]
        prev10=prior[-10:]
        hi20=max(b[2] for b in prior); lo20=min(b[3] for b in prior)
        if lo20<=0: continue
        box_width=hi20/lo20-1
        if box_width>0.20: continue
        hi10=max(b[2] for b in prev10); lo10=min(b[3] for b in prev10)
        if lo10<=0 or hi10/lo10-1>box_width*0.70: continue
        avgvol=sum(b[5] for b in prior)/20
        if avgvol<=0 or cur[4]<=hi20 or cur[5]<avgvol*1.5: continue
        vr=cur[5]/avgvol; bp=(cur[4]/hi20-1)*100
        j=bisect.bisect_right(dates,cur[0])
        future=[bars[i] for i in trading[j:j+10]]
        if len(future)<10: continue
        path=[{"date":b[0].isoformat(),"open":b[1],"high":b[2],"low":b[3],"close":b[4]} for b in future]
        candidates.append({"signal_date":cur[0],"code":code,"volume_ratio":vr,
                           "breakout_pct":bp,"path":path})
    return candidates

def run(con):
    # Stream sorted rows and retain only one security's bars at a time.
    cur=con.execute("SELECT code,d,o,h,l,c,v,st,ts FROM bars ORDER BY code,d")
    candidates=[]; current_code=None; security=[]
    def flush():
        if security:
            candidates.extend(process_security(current_code,security))
    while True:
        batch=cur.fetchmany(100000)
        if not batch: break
        for row in batch:
            code,d,o,h,l,c,v,st,ts=row
            b=(d,float(o),float(h),float(l),float(c),float(v or 0),st,ts)
            if current_code is None: current_code=code
            if code!=current_code:
                flush(); security=[]; current_code=code
            security.append(b)
    flush()
    candidates.sort(key=lambda x:(x["signal_date"],-x["volume_ratio"],-x["breakout_pct"],x["code"]))
    trades=[]; next_available=date.min
    for s in candidates:
        sd=s["signal_date"]
        if sd<next_available: continue
        path=s["path"]; entry=path[0]; ep=entry["open"]
        if not ep or ep<=0: continue
        stop=ep*0.92; exit_day=path[9]; exit_price=exit_day["close"]
        reason="10-session time exit"
        for day_no,day in enumerate(path):
            # The entry session is also exposed to an intraday stop after the
            # next-session-open fill. Later sessions additionally allow gap-through.
            if day_no>0 and day["open"]<=stop:
                exit_day=day; exit_price=day["open"]; reason="gap-through stop"; break
            if day["low"]<=stop:
                exit_day=day; exit_price=stop; reason="8% stop"; break
        net=(exit_price*(1-0.0015))/(ep*(1+0.0015))-1
        trades.append({"signal_date":sd.isoformat(),"entry_date":entry["date"],
          "exit_date":exit_day["date"],"code":s["code"],
          "volume_ratio":round(float(s["volume_ratio"]),2),"breakout_pct":round(float(s["breakout_pct"]),2),
          "gross_return":exit_price/ep-1,"net_return":net,"exit_reason":reason})
        next_available=date.fromisoformat(exit_day["date"])
    buckets={"train_1990_2020":[t for t in trades if t["entry_date"]<"2021-01-01"],
      "validation_2021_2023":[t for t in trades if "2021-01-01"<=t["entry_date"]<"2024-01-01"],
      "out_of_sample_2024_plus":[t for t in trades if t["entry_date"]>="2024-01-01"],"all":trades}
    return {k:summarize(v) for k,v in buckets.items()},trades

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--output",default="backtest-output/backtest-summary.json")
    a=p.parse_args(); source=Path(a.input)
    if not source.exists(): raise SystemExit(f"Missing daily history: {source}")
    con=load_bars(source)
    try:
        stats,trades=run(con)
        counts=con.execute("SELECT COUNT(DISTINCT code),COUNT(*),MIN(d),MAX(d) FROM bars").fetchone()
    finally: con.close()
    summary={"schema_version":1,"generated_at_utc":datetime.now(timezone.utc).isoformat(),
      "dataset":{"source":"BaoStock historical artifact run 48123450347","securities":counts[0],
        "daily_rows":counts[1],"first_date":str(counts[2]),"last_date":str(counts[3]),"bse_included":False},
      "strategy":{"name":"20日箱体收敛放量突破","box_sessions":20,"max_box_width_pct":20,
        "contraction_sessions":10,"max_contraction_ratio":0.70,"min_volume_ratio":1.5,
        "breakout":"close above prior 20-session high","entry":"next trading session open",
        "holding_sessions":10,"stop_loss_pct":8,"cost_model_one_way_pct":0.15,
        "portfolio":"one position at a time; same-day candidates ranked by volume ratio then breakout margin"},
      "metrics":stats,"limitations":[
        "Raw unadjusted OHLCV was used; adjustment factors are not yet applied. Corporate actions can distort signals and returns.",
        "Historical daily price limits and queue/limit execution are unavailable; fills are not guaranteed executable.",
        "Historical point-in-time ST and delisting coverage is incomplete; current BaoStock security master is not a complete survivorship-free universe.",
        "Beijing Stock Exchange history is not included.",
        "Fixed 0.15% one-way cost is a standardized proxy, not the exact historical fee schedule.",
        "This is a first-pass research backtest, not a trading recommendation."],
      "trade_sample":trades[:30]}
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
