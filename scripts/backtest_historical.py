#!/usr/bin/env python3
"""Point-in-time adjusted A-share box-breakout backtest over the preserved BaoStock artifact.

Daily OHLC is multiplied by the latest BaoStock backAdjustFactor whose event date
is <= the bar date (ASOF join). Activity expansion uses traded amount, not raw
share volume, to avoid share-count jumps around splits/bonus issues.
"""
from __future__ import annotations
import argparse, json, math, bisect
from datetime import date, datetime, timezone
from pathlib import Path

def summarize(trades):
    if not trades:
        return {"trades":0,"win_rate":None,"profit_factor":None,"net_return_pct":None,
                "max_drawdown_pct":None,"avg_return_pct":None}
    returns=[t["net_return"] for t in trades]
    wins=[x for x in returns if x>0]
    losses=[x for x in returns if x<0]
    # Closed-trade compounding and daily-close marked-to-market drawdown
    # are kept separate; daily returns include flat marks on suspension dates.
    equity=peak=1.0
    closed_trade_dd=0.0
    for r in returns:
        equity *= (1+r); peak=max(peak,equity); closed_trade_dd=min(closed_trade_dd,equity/peak-1)
    daily_returns=[r for t in trades for r in t.get("daily_returns",[])]
    daily_equity=daily_peak=1.0
    daily_dd=0.0
    for r in daily_returns:
        daily_equity *= (1+r); daily_peak=max(daily_peak,daily_equity)
        daily_dd=min(daily_dd,daily_equity/daily_peak-1)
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
        "max_drawdown_pct":round(daily_dd*100,2),
        "max_closed_trade_drawdown_pct":round(closed_trade_dd*100,2),
        "avg_return_pct":round(sum(returns)/len(returns)*100,3),
        "first_entry":trades[0]["entry_date"],"last_exit":trades[-1]["exit_date"]}

def load_bars(path, factor_path):
    import duckdb
    con=duckdb.connect()
    con.execute("SET threads=1")
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET memory_limit='5GB'")
    con.execute("SET max_temp_directory_size='20GB'")
    con.execute("SET temp_directory='/tmp/duckdb-backtest-spill'")
    csv_path=str(path).replace("\\","/").replace("'","''")
    factor_csv=str(factor_path).replace("\\","/").replace("'","''")
    con.execute(f"""
      CREATE VIEW raw_daily AS
      SELECT CAST(date AS DATE) d, code,
        TRY_CAST(open AS DOUBLE) ro, TRY_CAST(high AS DOUBLE) rh,
        TRY_CAST(low AS DOUBLE) rl, TRY_CAST(close AS DOUBLE) rc,
        TRY_CAST(amount AS DOUBLE) amount,
        TRY_CAST(pctChg AS DOUBLE) pct,
        CAST(isST AS VARCHAR) st, CAST(tradestatus AS VARCHAR) ts
      FROM read_csv('{csv_path}', header=true, all_varchar=true, ignore_errors=false)
    """)
    con.execute(f"""
      CREATE VIEW factors AS
      SELECT code, CAST(dividOperateDate AS DATE) fd,
        TRY_CAST(backAdjustFactor AS DOUBLE) factor
      FROM read_csv('{factor_csv}', header=true, all_varchar=true, ignore_errors=false)
      WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0
    """)
    con.execute("""
      CREATE VIEW first_factor AS
      SELECT code, FIRST(factor ORDER BY fd) AS initial_factor
      FROM factors GROUP BY code
    """)
    # ASOF join uses only factor events on or before each bar. Bars before the first recorded event use 1.0; never borrow a future factor backward.
    con.execute("""
      CREATE VIEW bars AS
      SELECT b.d,b.code,
        b.ro*COALESCE(f.factor,1.0) AS o,
        b.rh*COALESCE(f.factor,1.0) AS h,
        b.rl*COALESCE(f.factor,1.0) AS l,
        b.rc*COALESCE(f.factor,1.0) AS c,
        COALESCE(b.amount,0.0) AS activity,
        b.st,b.ts,b.pct,
        COALESCE(f.factor,1.0) AS applied_factor,
        (f.factor IS NOT NULL) AS has_factor_record
      FROM raw_daily b
      ASOF LEFT JOIN factors f
        ON b.code=f.code AND b.d>=f.fd
      WHERE b.rc>0 AND b.ro>0 AND b.rh>0 AND b.rl>0
        AND COALESCE(b.amount,0.0)>=0
    """)
    return con

def process_security(code, bars, calendar_dates, calendar_pos):
    # bars: date, adjusted OHLC, traded amount, isST, tradestatus.
    # Missing dates are treated as suspended/non-tradable using the
    # exchange-wide calendar derived from the preserved daily dataset.
    by_date={b[0]:b for b in bars}
    def limit_state(b):
        prices=b[1:5]
        flat=(max(prices)-min(prices))<=max(1e-8,abs(b[1])*1e-7)
        pct=float(b[8] or 0.0)
        # Conservative screen: one-price bars with a >=4.5% move are treated
        # as limit-locked. This catches common 5/10/20/30% regimes but is not
        # a full reconstruction of historical board/ST limit rules.
        return flat and pct>=4.5, flat and pct<=-4.5
    trading=[i for i,b in enumerate(bars)
             if str(b[7]).strip()=='1' and all(v is not None and v>0 for v in b[1:5])]
    eligible=[i for i in trading if str(bars[i][6]).strip() not in ('1','true','True')]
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
        avg_activity=sum(b[5] for b in prior)/20
        if avg_activity<=0 or cur[4]<=hi20 or cur[5]<avg_activity*1.5: continue
        activity_ratio=cur[5]/avg_activity; bp=(cur[4]/hi20-1)*100

        # Enter at the next tradable open, but count holding time by exchange
        # sessions. This prevents multi-year suspensions from extending a
        # nominal 10-session holding period by years.
        j=bisect.bisect_right(dates,cur[0])
        if j>=len(trading): continue
        entry_bar=bars[trading[j]]
        entry_date=entry_bar[0]
        entry_locked_up,entry_locked_down=limit_state(entry_bar)
        if entry_locked_up or entry_locked_down:
            continue
        start=calendar_pos.get(entry_date)
        if start is None or start+9>=len(calendar_dates): continue
        market_days=calendar_dates[start:start+10]
        path=[]
        for d in market_days:
            b=by_date.get(d)
            tradable=bool(b and str(b[7]).strip()=='1' and
                          all(v is not None and v>0 for v in b[1:5]))
            _,locked_down=limit_state(b) if tradable else (False,False)
            path.append({"date":d.isoformat(),"tradable":tradable,"locked_down":locked_down,
                "open":b[1] if tradable else None,"high":b[2] if tradable else None,
                "low":b[3] if tradable else None,"close":b[4] if tradable else None})
        unresolved=False
        if not path[-1]["tradable"] or path[-1]["locked_down"]:
            resume=None
            resume_j=bisect.bisect_right(dates,market_days[-1])
            for d in dates[resume_j:]:
                b=by_date[d]
                _,resume_locked_down=limit_state(b)
                if not resume_locked_down:
                    resume={"date":d.isoformat(),"tradable":True,"locked_down":False,
                            "open":b[1],"high":b[2],"low":b[3],"close":b[4]}
                    break
            if resume is None:
                unresolved=True
            else:
                path.append(resume)
        candidates.append({"signal_date":cur[0],"code":code,"activity_ratio":activity_ratio,
                           "breakout_pct":bp,"path":path,"unresolved":unresolved})
    return candidates
def run(con):
    calendar_dates=[r[0] for r in con.execute("SELECT DISTINCT d FROM raw_daily ORDER BY d").fetchall()]
    calendar_pos={d:i for i,d in enumerate(calendar_dates)}
    cur=con.execute("SELECT code,d,o,h,l,c,activity,st,ts,pct FROM bars ORDER BY code,d")
    candidates=[]; current_code=None; security=[]
    def flush():
        if security:
            candidates.extend(process_security(current_code,security,calendar_dates,calendar_pos))
    while True:
        batch=cur.fetchmany(100000)
        if not batch: break
        for row in batch:
            code,d,o,h,l,c,activity,st,ts,pct=row
            b=(d,float(o),float(h),float(l),float(c),float(activity or 0),st,ts,float(pct or 0))
            if current_code is None: current_code=code
            if code!=current_code:
                flush(); security=[]; current_code=code
            security.append(b)
    flush()
    candidates.sort(key=lambda x:(x["signal_date"],-x["activity_ratio"],-x["breakout_pct"],x["code"]))
    trades=[]; next_available=date.min; open_positions=0
    for s in candidates:
        sd=s["signal_date"]
        if sd<next_available: continue
        path=s["path"]; entry=path[0]; ep=entry["open"]
        if not ep or ep<=0: continue
        stop=ep*0.92; exit_day=None; exit_price=None; reason=None
        for day_no,day in enumerate(path):
            # T+1: no sale on entry day. Suspended dates count toward the
            # holding clock but have no executable open/low.
            if day_no==0 or not day["tradable"] or day.get("locked_down",False):
                continue
            # If the 10-session clock expired during a suspension, sell at
            # the first resumed open; do not simulate an intraday stop after
            # the position was already due for exit.
            if day_no>=10:
                exit_day=day; exit_price=day["open"]
                reason="gap-through stop" if day["open"]<=stop else "time exit after suspension"
                break
            if day["open"]<=stop:
                exit_day=day; exit_price=day["open"]; reason="gap-through stop"; break
            if day["low"]<=stop:
                exit_day=day; exit_price=stop; reason="8% stop"; break
        if exit_day is None:
            if s["unresolved"]:
                open_positions=1
                next_available=date.max
                break
            if len(path)>10 and (not path[9]["tradable"] or path[9].get("locked_down",False)):
                exit_day=path[10]; exit_price=exit_day["open"]; reason="time exit after suspension/limit lock"
            else:
                exit_day=path[9]; exit_price=exit_day["close"]; reason="10-exchange-session time exit"
        net=(exit_price*(1-0.0015))/(ep*(1+0.0015))-1
        daily_returns=[]; previous_mark=ep
        for day_no,day in enumerate(path):
            if day_no==0:
                mark=day["close"]
            elif day["date"]==exit_day["date"]:
                mark=exit_price
            elif day["tradable"]:
                mark=day["close"]
            else:
                mark=previous_mark
            if mark is None or mark<=0: continue
            daily_returns.append(mark/previous_mark-1)
            previous_mark=mark
            if day["date"]==exit_day["date"]: break
        # Apply entry and exit transaction costs on their actual event days.
        if daily_returns:
            daily_returns[0]=(entry["close"]/(ep*(1+0.0015)))-1
            daily_returns[-1]=(1+daily_returns[-1])*(1-0.0015)-1
        trades.append({"signal_date":sd.isoformat(),"entry_date":entry["date"],
          "exit_date":exit_day["date"],"code":s["code"],
          "activity_ratio":round(float(s["activity_ratio"]),2),"breakout_pct":round(float(s["breakout_pct"]),2),
          "gross_return":exit_price/ep-1,"net_return":net,"daily_returns":daily_returns,
          "exit_reason":reason,
          "holding_calendar_days":(date.fromisoformat(exit_day["date"])-date.fromisoformat(entry["date"])).days})
        next_available=date.fromisoformat(exit_day["date"])
    buckets={"train_1990_2020":[t for t in trades if t["entry_date"]<"2021-01-01" and t["exit_date"]<"2021-01-01"],
      "validation_2021_2023":[t for t in trades if "2021-01-01"<=t["entry_date"]<"2024-01-01" and t["exit_date"]<"2024-01-01"],
      "out_of_sample_2024_plus":[t for t in trades if t["entry_date"]>="2024-01-01"],"all":trades}
    boundary_crossing=[t for t in trades if t["entry_date"]<"2024-01-01" and
                       ((t["entry_date"]<"2021-01-01" and t["exit_date"]>="2021-01-01") or
                        ("2021-01-01"<=t["entry_date"]<"2024-01-01" and t["exit_date"]>="2024-01-01"))]
    by_year={}
    for t in trades: by_year.setdefault(t["entry_date"][:4],[]).append(t)
    return {k:summarize(v) for k,v in buckets.items()},trades,open_positions,len(calendar_dates),len(boundary_crossing),{y:summarize(v) for y,v in sorted(by_year.items())}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--factors",default="merged-dataset/adjust_factors_all.csv.gz")
    p.add_argument("--output",default="backtest-output/backtest-summary.json")
    a=p.parse_args(); source=Path(a.input); factor_source=Path(a.factors)
    if not source.exists(): raise SystemExit(f"Missing daily history: {source}")
    if not factor_source.exists(): raise SystemExit(f"Missing adjustment factors: {factor_source}")
    con=load_bars(source,factor_source)
    try:
        stats,trades,open_positions,calendar_sessions,boundary_crossing,by_year=run(con)
        counts=con.execute("SELECT COUNT(DISTINCT code),COUNT(*),MIN(d),MAX(d) FROM bars").fetchone()
        factor_coverage=con.execute("SELECT COUNT(*) FROM bars WHERE has_factor_record").fetchone()[0]
    finally: con.close()
    summary={"schema_version":2,"generated_at_utc":datetime.now(timezone.utc).isoformat(),
      "dataset":{"source":"BaoStock historical artifact run 48123450347","securities":counts[0],
        "daily_rows":counts[1],"exchange_calendar_sessions":calendar_sessions,
        "first_date":str(counts[2]),"last_date":str(counts[3]),"bse_included":False,
        "rows_with_factor_record":factor_coverage,"rows_using_1x_default":counts[1]-factor_coverage},
      "price_adjustment":{"field":"backAdjustFactor","method":"latest factor event date <= daily bar date; bars before the first recorded event use 1.0 to prevent future-factor leakage"},
      "strategy":{"name":"20日箱体收敛放量突破（逐日后复权）","box_sessions":20,"max_box_width_pct":20,
        "contraction_sessions":10,"max_contraction_ratio":0.70,"min_activity_ratio":1.5,
        "activity_metric":"daily traded amount (BaoStock amount), not raw share volume",
        "breakout":"adjusted close above prior 20-session adjusted high","entry":"next trading session adjusted open",
        "holding_sessions":10,"holding_clock":"exchange sessions; suspended and locked-limit sessions count",
        "limit_lock_heuristic":"one-price bar with absolute pctChg >=4.5%; conservative proxy, not exact historical regime",
        "stop_loss_pct":8,"cost_model_one_way_pct":0.15,
        "portfolio":"one position at a time; same-day candidates ranked by traded-amount ratio then breakout margin"},
      "metrics":stats,"open_positions_at_dataset_end":open_positions,
      "boundary_crossing_trades_excluded_from_train_validation":boundary_crossing,
      "by_entry_year":by_year,
      "exit_reason_counts":{reason:sum(1 for t in trades if t["exit_reason"]==reason)
                            for reason in sorted({t["exit_reason"] for t in trades})},
      "longest_holds":sorted(trades,key=lambda t:t.get("holding_calendar_days",0),reverse=True)[:20],
      "trade_details":trades,
      "limitations":[
        "Adjusted OHLC uses BaoStock backAdjustFactor effective on or before each bar; factor-event continuity was empirically checked on 58,656 events.",
        "Traded amount is used as the activity expansion measure; historical share-volume normalization across all corporate actions is not assumed.",
        "One-price bars with absolute pctChg >=4.5% are conservatively treated as limit-locked for entry/exit; this heuristic does not reconstruct historical board/ST limit rules or queue depth.",
        "Historical point-in-time ST and delisting coverage is incomplete; current BaoStock security master is not a complete survivorship-free universe.",
        "Signal lookback uses tradable bars only. Holding duration counts 10 exchange-wide sessions; missing or suspended stock bars are non-tradable, and exit waits for the first tradable, non-limit-down session after expiry. An unresolved position at dataset end blocks later entries.",
        "The exchange calendar is the union of dates present in the BaoStock daily dataset; BSE is not included in this calendar.",
        "Beijing Stock Exchange history is not included.",
        "Fixed 0.15% one-way cost is a standardized proxy, not the exact historical fee schedule.",
        "Maximum drawdown uses daily-close marked-to-market returns while positions are open; intraday mark-to-market excursions are not fully captured. Closed-trade drawdown is reported separately.",
        "This is a research backtest, not a trading recommendation."],
      "trade_sample":trades[:30]}
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
