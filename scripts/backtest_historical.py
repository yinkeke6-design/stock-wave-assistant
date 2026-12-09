#!/usr/bin/env python3
"""Auditable first-pass A-share box-breakout backtest over the preserved BaoStock artifact.

Important: input OHLCV is unadjusted. Results are explicitly provisional until
corporate-action adjustment and historical price-limit execution checks are added.
"""
from __future__ import annotations
import argparse, csv, gzip, json, math
from collections import defaultdict
from datetime import date
from pathlib import Path

def q(v):
    try:
        x=float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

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
        equity *= (1+r)
        peak=max(peak,equity)
        max_dd=min(max_dd,equity/peak-1)
    gross_win=sum(wins)
    gross_loss=abs(sum(losses))
    return {
        "trades":len(trades),
        "win_rate":round(len(wins)/len(trades)*100,2),
        "profit_factor":round(gross_win/gross_loss,3) if gross_loss else (None if not wins else "inf"),
        "net_return_pct":round((math.prod(1+x for x in returns)-1)*100,2),
        "max_drawdown_pct":round(max_dd*100,2),
        "avg_return_pct":round(sum(returns)/len(returns)*100,3),
        "first_entry":trades[0]["entry_date"],"last_exit":trades[-1]["exit_date"]
    }

def load_bars(path):
    # DuckDB streams the 18m-row gzip CSV without loading the full file into RAM.
    import duckdb
    con=duckdb.connect()
    con.execute("PRAGMA threads=2")
    csv_path = str(path).replace("\\", "/").replace("'", "''")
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

def run(con):
    # Signal at close: 20-session prior box <=20%, recent 10-session range
    # <=70% of the prior 20-session range, close breaks prior 20-session high,
    # and volume >=1.5x prior 20-session average. ST and suspended bars excluded.
    con.execute("""
      CREATE TEMP TABLE signals AS
      WITH x AS (
        SELECT *,
          COUNT(*) OVER w20 n20,
          MAX(h) OVER w20 hi20, MIN(l) OVER w20 lo20,
          AVG(v) OVER w20 avgv20,
          MAX(h) OVER w10 hi10, MIN(l) OVER w10 lo10
        FROM bars
        WHERE ts='1' AND COALESCE(st,'0')<>'1'
        WINDOW
          w20 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),
          w10 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING)
      )
      SELECT d signal_date, code, c signal_close,
        v/NULLIF(avgv20,0) volume_ratio,
        (c/NULLIF(hi20,0)-1)*100 breakout_pct
      FROM x
      WHERE n20=20 AND lo20>0 AND hi20/lo20-1<=0.20
        AND hi10>=lo10 AND (hi10/NULLIF(lo10,0)-1) <= (hi20/lo20-1)*0.70
        AND c>hi20 AND v>=avgv20*1.5
    """)
    con.execute("""
      CREATE TEMP TABLE future AS
      SELECT s.signal_date,s.code,s.volume_ratio,s.breakout_pct,
        f.d trade_date,f.o,f.h,f.l,f.c,
        ROW_NUMBER() OVER(PARTITION BY s.signal_date,s.code ORDER BY f.d) rn
      FROM signals s JOIN bars f ON f.code=s.code AND f.d>s.signal_date AND f.ts='1'
      QUALIFY rn<=10
    """)
    rows=con.execute("""
      SELECT signal_date,code,volume_ratio,breakout_pct,trade_date,o,h,l,c,rn
      FROM future ORDER BY signal_date,volume_ratio DESC,breakout_pct DESC,code,rn
    """).fetchall()
    by_signal=defaultdict(list)
    for r in rows:
        sd,code,vr,bp,td,o,h,l,c,rn=r
        by_signal[(sd,code)].append({"date":td.isoformat(),"open":o,"high":h,"low":l,"close":c})
    sigs=con.execute("""
      SELECT signal_date,code,volume_ratio,breakout_pct
      FROM signals ORDER BY signal_date,volume_ratio DESC,breakout_pct DESC,code
    """).fetchall()
    trades=[]
    next_available=date.min
    for sd,code,vr,bp in sigs:
        if sd < next_available:
            continue
        path=by_signal.get((sd,code),[])
        if len(path)<10:
            continue
        entry=path[0]
        ep=entry["open"]
        if not ep or ep<=0:
            continue
        stop=ep*0.92
        exit_day=path[9]
        exit_price=exit_day["close"]
        reason="10-session time exit"
        # T+1: stop checks begin on the session after entry.
        for day in path[1:]:
            if day["open"]<=stop:
                exit_day=day; exit_price=day["open"]; reason="gap-through stop"; break
            if day["low"]<=stop:
                exit_day=day; exit_price=stop; reason="8% stop"; break
        gross=exit_price/ep-1
        # Fixed 0.15% per side for commission/tax/transfer/slippage proxy.
        net=(exit_price*(1-0.0015))/(ep*(1+0.0015))-1
        trades.append({
          "signal_date":sd.isoformat(),"entry_date":entry["date"],
          "exit_date":exit_day["date"],"code":code,
          "volume_ratio":round(float(vr),2),"breakout_pct":round(float(bp),2),
          "gross_return":gross,"net_return":net,"exit_reason":reason
        })
        next_available=exit_day["date"]
        next_available=date.fromisoformat(next_available)
    # Fixed chronological partitions; no parameter tuning on validation/OOS.
    buckets={
      "train_1990_2020":[t for t in trades if t["entry_date"]<"2021-01-01"],
      "validation_2021_2023":[t for t in trades if "2021-01-01"<=t["entry_date"]<"2024-01-01"],
      "out_of_sample_2024_plus":[t for t in trades if t["entry_date"]>="2024-01-01"],
      "all":[t for t in trades]
    }
    stats={k:summarize(v) for k,v in buckets.items()}
    return stats,trades,con

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--output",default="backtest-output/backtest-summary.json")
    a=p.parse_args()
    source=Path(a.input)
    if not source.exists(): raise SystemExit(f"Missing daily history: {source}")
    con=load_bars(source)
    stats,trades,con=run(con)
    counts=con.execute("SELECT COUNT(DISTINCT code),COUNT(*),MIN(d),MAX(d) FROM bars").fetchone()
    summary={
      "schema_version":1,"generated_at_utc":__import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
      "dataset":{"source":"BaoStock historical artifact run 48123450347",
        "securities":counts[0],"daily_rows":counts[1],
        "first_date":str(counts[2]),"last_date":str(counts[3]),
        "bse_included":False},
      "strategy":{"name":"20日箱体收敛放量突破","box_sessions":20,"max_box_width_pct":20,
        "contraction_sessions":10,"max_contraction_ratio":0.70,
        "min_volume_ratio":1.5,"breakout":"close above prior 20-session high",
        "entry":"next trading session open","holding_sessions":10,
        "stop_loss_pct":8,"cost_model_one_way_pct":0.15,
        "portfolio":"one position at a time; same-day candidates ranked by volume ratio then breakout margin"},
      "metrics":stats,
      "limitations":[
        "Raw unadjusted OHLCV was used; adjustment factors are not yet applied. Corporate actions can distort signals and returns.",
        "Historical daily price limits and queue/limit execution are unavailable; fills are not guaranteed executable.",
        "Historical point-in-time ST and delisting coverage is incomplete; current BaoStock security master is not a complete survivorship-free universe.",
        "Beijing Stock Exchange history is not included.",
        "Fixed 0.15% one-way cost is a standardized proxy, not the exact historical fee schedule.",
        "This is a first-pass research backtest, not a trading recommendation."
      ],
      "trade_sample":trades[:30]
    }
    out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    con.close()

if __name__=="__main__": main()

# Workflow trigger validation: code is executed by historical-strategy-backtest.yml.
