#!/usr/bin/env python3
"""Point-in-time adjusted A-share box-breakout backtest over the preserved BaoStock artifact.

Filtered strategy streams are independently simulated alongside their parent strategy.

Daily OHLC is multiplied by the latest BaoStock backAdjustFactor whose event date
is <= the bar date (ASOF join). Activity expansion uses traded amount, not raw
share volume, to avoid share-count jumps around splits/bonus issues.
"""
from __future__ import annotations
import argparse, json, math, bisect, csv
from datetime import date, datetime, timezone, timedelta
from collections import deque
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

def summarize_breadth_groups(trades):
    """Descriptive, non-compounded diagnostics; regime subsets are not a tradable equity curve."""
    groups = {"below_40pct": [], "40_to_55pct": [], "55pct_and_above": [], "missing": []}
    for t in trades:
        b = t.get("market_breadth_5d")
        if b is None: key = "missing"
        elif b < 0.40: key = "below_40pct"
        elif b < 0.55: key = "40_to_55pct"
        else: key = "55pct_and_above"
        groups[key].append(t)
    out = {}
    for key, items in groups.items():
        rs = [float(t["net_return"]) for t in items]
        wins = sum(x for x in rs if x > 0)
        losses = abs(sum(x for x in rs if x < 0))
        out[key] = {"trades": len(rs),
          "win_rate_pct": round(sum(x > 0 for x in rs) / len(rs) * 100, 2) if rs else None,
          "profit_factor": round(wins / losses, 3) if losses else ("inf" if wins else None),
          "avg_net_return_pct": round(sum(rs) / len(rs) * 100, 3) if rs else None,
          "simple_return_sum_pct": round(sum(rs) * 100, 2) if rs else None}
    return out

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

def process_security(code, bars, calendar_dates, calendar_pos, security_meta=None, market_breadth=None, market_features=None):
    security_meta=security_meta or {}
    market_breadth=market_breadth or {}
    market_features=market_features or {}
    # bars: date, adjusted OHLC, traded amount, isST, tradestatus, pctChg.
    by_date={b[0]:b for b in bars}
    trading=[i for i,b in enumerate(bars)
             if str(b[7]).strip()=='1' and all(v is not None and v>0 for v in b[1:5])]
    eligible=[i for i in trading if str(bars[i][6]).strip() not in ('1','true','True')]
    dates=[bars[i][0] for i in trading]
    eligible_bars=[bars[i] for i in eligible]
    n=len(eligible_bars)
    candidates={"01_box_contraction":[],"02_trend_breakout":[],"03_pullback_reclaim":[],
                "04_breadth_filtered_box":[],"05_breakout_retest":[],"05_filtered_retest":[],
                "06_oversold_reversal":[],"06_oversold_reversal_breadth_below40":[],"06_oversold_reversal_breadth_below40_not_rising":[],
                "07_false_break_reclaim_120":[],
                "07_false_break_reclaim_180":[],"07_false_break_reclaim_250":[],"08_long_base_breakout_retest_120":[]}
    if n<20: return candidates

    def limit_state(b):
        prices=b[1:5]
        flat=(max(prices)-min(prices))<=max(1e-8,abs(b[1])*1e-7)
        pct=float(b[8] or 0.0)
        return flat and pct>=4.5, flat and pct<=-4.5

    prefix_close=[0.0]; prefix_amount=[0.0]
    for b in eligible_bars:
        prefix_close.append(prefix_close[-1]+b[4])
        prefix_amount.append(prefix_amount[-1]+b[5])

    # Monotonic deque tracks the previous 55-session high in O(1) amortized time.
    high55=deque()
    for k in range(min(20,n)):
        while high55 and high55[-1][1]<=eligible_bars[k][2]: high55.pop()
        high55.append((k,eligible_bars[k][2]))
    breakout_flags=[]; breakout_events=[]; long_base_breakouts=[]

    def add_candidate(strategy_id,cur,activity_ratio,breakout_pct,extra_fields=None):
        j=bisect.bisect_right(dates,cur[0])
        if j>=len(trading): return
        entry_bar=bars[trading[j]]
        if str(entry_bar[6]).strip() in ('1','true','True'): return
        entry_locked_up,entry_locked_down=limit_state(entry_bar)
        if entry_locked_up or entry_locked_down: return
        entry_date=entry_bar[0]
        start=calendar_pos.get(entry_date)
        # Keep the full predeclared exit horizon available. The research grid
        # tests holding periods up to 20 exchange sessions; a 10-session path
        # silently clamps 15/20-session exits to day 10 and invalidates that sweep.
        max_holding_sessions=20
        if start is None or start+max_holding_sessions>=len(calendar_dates): return
        market_days=calendar_dates[start:start+max_holding_sessions+1]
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
            if resume is None: unresolved=True
            else: path.append(resume)
        candidates[strategy_id].append({"signal_date":cur[0],"code":code,
            "activity_ratio":activity_ratio,"breakout_pct":breakout_pct,
            "path":path,"unresolved":unresolved,
            "market_breadth_5d":market_breadth.get(cur[0]),
            "market_features":market_features.get(cur[0],{}),
            "last_stock_date":bars[-1][0].isoformat(),"last_stock_close":bars[-1][4],
            "security_status":security_meta.get("status"),
            "security_out_date":security_meta.get("outDate"),
            "security_name":security_meta.get("code_name"),
            **(extra_fields or {})})

    for pos in range(20,n):
        cur=eligible_bars[pos]
        prior=eligible_bars[pos-20:pos]
        prev10=prior[-10:]
        hi20=max(b[2] for b in prior); lo20=min(b[3] for b in prior)
        hi10=max(b[2] for b in prev10); lo10=min(b[3] for b in prev10)
        avg_activity=(prefix_amount[pos]-prefix_amount[pos-20])/20
        breakout=cur[4]>hi20
        activity_ratio=cur[5]/avg_activity if avg_activity>0 else 0.0
        bp=(cur[4]/hi20-1)*100 if hi20>0 else 0.0

        # Strategy 01: tight box + contraction + high-volume close breakout.
        if avg_activity>0 and lo20>0 and breakout:
            box_width=hi20/lo20-1
            contraction_ok=(lo10>0 and hi10/lo10-1<=box_width*0.70)
            if box_width<=0.20 and contraction_ok and cur[5]>=avg_activity*1.5:
                add_candidate("01_box_contraction",cur,activity_ratio,bp)
                # Strategy 04 adds a point-in-time market breadth risk-on filter.
                if market_breadth.get(cur[0],0.0)>=0.55:
                    add_candidate("04_breadth_filtered_box",cur,activity_ratio,bp)

        # Trend filters use prefix sums; the 55-session high uses the deque above.
        ma20=(prefix_close[pos]-prefix_close[pos-20])/20
        ma60=(prefix_close[pos]-prefix_close[pos-60])/60 if pos>=60 else None
        recent_breakout=any(breakout_flags[-10:])

        # Strategy 02: 55-session Donchian breakout in an established uptrend.
        if pos>=55 and ma60 is not None and avg_activity>0 and high55:
            hi55=high55[0][1]
            if cur[4]>hi55 and ma20>ma60 and cur[4]>ma20 and cur[5]>=avg_activity*1.5:
                add_candidate("02_trend_breakout",cur,activity_ratio,(cur[4]/hi55-1)*100)

        # Strategy 05: retest the prior 20-session breakout level after a
        # high-volume breakout; require a controlled 2%-3% touch zone,
        # contracted pullback turnover, and a close reclaim above the level.
        valid_events=[e for e in breakout_events if 3<=pos-e["pos"]<=10]
        if valid_events and avg_activity>0:
            event=valid_events[-1]
            pullback=eligible_bars[event["pos"]+1:pos]
            if len(pullback)>=2:
                level=event["level"]
                retest_low=min(b[3] for b in pullback)
                retest_close_low=min(b[4] for b in pullback)
                retest_amount=sum(b[5] for b in pullback)/len(pullback)
                retest_ok=(level*0.98<=retest_low<=level*1.03 and
                           retest_close_low>=level*0.97 and
                           retest_amount<=avg_activity*0.85)
                reclaim_ok=(cur[4]>level and cur[4]>prior[-1][2] and
                            cur[4]<=level*1.08 and cur[5]>=avg_activity*1.20)
                if retest_ok and reclaim_ok:
                    breakout_pct=(cur[4]/level-1)*100
                    activity_ratio=cur[5]/avg_activity
                    retest_features={
                        "signal_close_vs_ma20":(cur[4]/ma20-1) if ma20>0 else None,
                        "signal_close_vs_ma60":(cur[4]/ma60-1) if ma60 and ma60>0 else None,
                        "ma20_vs_ma60":(ma20/ma60-1) if ma60 and ma60>0 else None,
                        "pullback_depth_pct":(level-retest_low)/level*100,
                        "pullback_amount_ratio":retest_amount/avg_activity if avg_activity>0 else None
                    }
                    add_candidate("05_breakout_retest",cur,activity_ratio,breakout_pct,retest_features)
                    # Pre-specified 05 filter is applied at signal-generation time.
                    # This creates a separate candidate stream and independent
                    # portfolio simulation; it is not a post-hoc filter of trades.
                    if breakout_pct<=5 and 1.2<=activity_ratio<=2.5:
                        add_candidate("05_filtered_retest",cur,activity_ratio,breakout_pct,retest_features)

        # Strategy 06: sharp five-session drawdown followed by a bullish reclaim.
        # Signal is evaluated only with information available at the signal close;
        # execution remains next eligible session open under the shared T+1 model.
        if pos>=5 and eligible_bars[pos-5][4]>0 and avg_activity>0:
            ret5=cur[4]/eligible_bars[pos-5][4]-1
            if ret5<=-0.12 and cur[4]>prior[-1][2] and cur[4]>cur[1] and cur[5]>=avg_activity:
                add_candidate("06_oversold_reversal",cur,cur[5]/avg_activity,
                              (cur[4]/prior[-1][2]-1)*100)
                # Independent market-regime candidate: same oversold reclaim,
                # but only when the point-in-time 5-session-smoothed MA60 breadth
                # is below 40%. This is a predeclared follow-up to the broad
                # event-study regime split; it is not a post-trade filter.
                if market_breadth.get(cur[0]) is not None and market_breadth[cur[0]]<0.40:
                    add_candidate("06_oversold_reversal_breadth_below40",
                                  cur,cur[5]/avg_activity,
                                  (cur[4]/prior[-1][2]-1)*100)
                    breadth_change=market_features.get(cur[0],{}).get("breadth_ma60_change_5d")
                    if breadth_change is not None and breadth_change<=0:
                        add_candidate("06_oversold_reversal_breadth_below40_not_rising",
                                      cur,cur[5]/avg_activity,
                                      (cur[4]/prior[-1][2]-1)*100,
                                      {"breadth_change_5d":breadth_change})

        # Strategy 07: long-base false-break recovery, an exploratory pre-ignition
        # hypothesis. The base excludes the most recent 20 sessions. A recent
        # downside undercut must recover through the base floor on this close;
        # the signal must remain below the old ceiling (not chase a breakout).
        # This describes observable prices only and makes no claim about intent.
        if pos>=140 and ma60 is not None and avg_activity>0:
            recent_under=eligible_bars[max(0,pos-5):pos]
            for base_sessions in (120,180,250):
                if pos < base_sessions+20: continue
                base=eligible_bars[pos-base_sessions-20:pos-20]
                if len(base)!=base_sessions: continue
                base_high=max(b[2] for b in base)
                base_low=min(b[3] for b in base)
                if base_low<=0 or base_high/base_low-1>0.45: continue
                undercut_lows=[b[3] for b in recent_under
                               if b[3]<base_low*0.985 and b[3]>=base_low*0.94]
                if not undercut_lows: continue
                prior_close=eligible_bars[pos-1][4]
                first_reclaim=(prior_close<=base_low*1.01 and cur[4]>base_low*1.01)
                trend_ok=(cur[4]>=ma20*0.98 and ma20>=ma60*0.94)
                pre_breakout=(cur[4]<=base_high*0.97)
                activity_ok=(0.80<=activity_ratio<=2.50)
                if first_reclaim and trend_ok and pre_breakout and activity_ok:
                    deepest=min(undercut_lows)
                    extra={
                      "base_sessions":base_sessions,
                      "base_width_pct":(base_high/base_low-1)*100,
                      "undercut_depth_pct":(base_low-deepest)/base_low*100,
                      "close_vs_base_ceiling_pct":(cur[4]/base_high-1)*100,
                      "signal_close_vs_ma20":(cur[4]/ma20-1) if ma20>0 else None,
                      "ma20_vs_ma60":(ma20/ma60-1) if ma60>0 else None
                    }
                    add_candidate(f"07_false_break_reclaim_{base_sessions}",cur,
                                  activity_ratio,(cur[4]/base_low-1)*100,extra)

        # Strategy 08: 120-session base breakout followed by a controlled,
        # low-activity retest and close reclaim. The base excludes the latest
        # 20 sessions; all levels are calculated using information available
        # on the event/signal date only.
        if pos>=140 and avg_activity>0:
            base=eligible_bars[pos-140:pos-20]
            if len(base)==120:
                base_high=max(b[2] for b in base)
                base_low=min(b[3] for b in base)
                base_activity=(prefix_amount[pos-20]-prefix_amount[pos-140])/120
                if base_low>0 and base_high/base_low-1<=0.45 and base_activity>0:
                    previous_close=eligible_bars[pos-1][4]
                    if previous_close<=base_high and cur[4]>base_high and cur[5]>=base_activity*1.5:
                        long_base_breakouts.append({
                            "pos":pos,"level":base_high,
                            "base_width_pct":(base_high/base_low-1)*100,
                            "base_activity_ratio":cur[5]/base_activity})
        recent_long_breakouts=[e for e in long_base_breakouts if 3<=pos-e["pos"]<=10]
        if recent_long_breakouts and avg_activity>0:
            event=recent_long_breakouts[-1]
            pullback=eligible_bars[event["pos"]+1:pos]
            if len(pullback)>=2:
                level=event["level"]
                retest_low=min(b[3] for b in pullback)
                retest_close_low=min(b[4] for b in pullback)
                retest_amount=sum(b[5] for b in pullback)/len(pullback)
                retest_ok=(level*0.98<=retest_low<=level*1.03 and
                           retest_close_low>=level*0.97 and
                           retest_amount<=avg_activity*0.85)
                reclaim_ok=(cur[4]>level and cur[4]>prior[-1][2] and
                            cur[4]<=level*1.08 and cur[5]>=avg_activity*1.20)
                if retest_ok and reclaim_ok:
                    add_candidate("08_long_base_breakout_retest_120",cur,
                        cur[5]/avg_activity,(cur[4]/level-1)*100,{
                          "base_sessions":120,
                          "base_width_pct":event["base_width_pct"],
                          "base_breakout_activity_ratio":event["base_activity_ratio"],
                          "pullback_depth_pct":(level-retest_low)/level*100,
                          "pullback_amount_ratio":retest_amount/avg_activity})

        # Strategy 03: after a recent 20-session breakout, buy a low-volume
        # pullback toward MA20 only when price reclaims the prior session high.
        if pos>=60 and recent_breakout and ma60 is not None and ma20>ma60 and avg_activity>0:
            last5=prior[-5:]
            pullback_low=min(b[3] for b in last5)
            pullback_amount=sum(b[5] for b in last5)/5
            previous_high=prior[-1][2]
            pullback_ok=(ma20*0.90<=pullback_low<=ma20*1.05 and
                         pullback_amount<=avg_activity*0.85)
            rebound_ok=(cur[4]>previous_high and cur[4]>ma20 and cur[4]<=ma20*1.08)
            if pullback_ok and rebound_ok and cur[5]>=avg_activity*1.20:
                add_candidate("03_pullback_reclaim",cur,cur[5]/avg_activity,
                              (cur[4]/previous_high-1)*100)

        breakout_flags.append(breakout)
        if breakout and avg_activity>0 and cur[5]>=avg_activity*1.5:
            breakout_events.append({"pos":pos,"level":hi20})
        breakout_events=[e for e in breakout_events if pos-e["pos"]<=10]
        long_base_breakouts=[e for e in long_base_breakouts if pos-e["pos"]<=10]
        while high55 and high55[-1][1]<=cur[2]: high55.pop()
        high55.append((pos,cur[2]))
        while high55 and high55[0][0]<=pos-55: high55.popleft()
    return candidates

def simulate_candidates(candidates, one_way_cost=0.0015, stop_loss_pct=8, holding_sessions=10):
    candidates.sort(key=lambda x:(x["signal_date"],-x["activity_ratio"],-x["breakout_pct"],x["code"]))
    trades=[]; next_available=date.min; open_positions=0; unresolved_position=None; delisted_proxy_count=0
    for s in candidates:
        sd=s["signal_date"]
        if sd<next_available: continue
        path=s["path"]; entry=path[0]; ep=entry["open"]
        if not ep or ep<=0: continue
        stop=ep*(1-stop_loss_pct/100); exit_day=None; exit_price=None; reason=None
        for day_no,day in enumerate(path):
            if day_no==0 or not day["tradable"] or day.get("locked_down",False):
                continue
            if day["open"]<=stop:
                exit_day=day; exit_price=day["open"]; reason="gap-through stop"; break
            if day["low"]<=stop:
                exit_day=day; exit_price=stop; reason=f"{stop_loss_pct}% stop"; break
        if exit_day is None:
            if s["unresolved"]:
                status=str(s.get("security_status") or "").strip()
                out_date_raw=str(s.get("security_out_date") or "").strip()
                if status=="0" or out_date_raw:
                    # BaoStock confirms delisting. Release the single-position
                    # slot only on outDate, using the last observed close as an
                    # explicitly approximate liquidation price.
                    last_date=date.fromisoformat(s["last_stock_date"])
                    try: out_date=date.fromisoformat(out_date_raw) if out_date_raw else last_date
                    except ValueError: out_date=last_date
                    exit_date=max(last_date,out_date)
                    exit_price=float(s["last_stock_close"])
                    if exit_date<=date.fromisoformat(entry["date"]):
                        net=-1.0; daily_returns=[-1.0]; exit_price=0.0
                        reason="delisted before T+1 exit (write-off proxy)"
                    else:
                        net=(exit_price*(1-one_way_cost))/(ep*(1+one_way_cost))-1
                        daily_returns=[]; previous_mark=ep
                        for day_no,day in enumerate(path):
                            day_date=date.fromisoformat(day["date"])
                            if day_date>exit_date: break
                            if day_date==exit_date: mark=exit_price
                            elif day_no==0: mark=day["close"]
                            elif day["tradable"]: mark=day["close"]
                            else: mark=previous_mark
                            if mark is None or mark<=0: continue
                            daily_returns.append(mark/previous_mark-1)
                            previous_mark=mark
                        if not daily_returns: daily_returns=[net]
                        elif date.fromisoformat(path[-1]["date"])<exit_date:
                            daily_returns.append(exit_price/previous_mark-1)
                        daily_returns[0]=(entry["close"]/(ep*(1+one_way_cost)))-1
                        daily_returns[-1]=(1+daily_returns[-1])*(1-one_way_cost)-1
                        reason="delisted last-observed-close proxy"
                    trades.append({"signal_date":sd.isoformat(),"entry_date":entry["date"],
                      "exit_date":exit_date.isoformat(),"code":s["code"],
                      "activity_ratio":round(float(s["activity_ratio"]),2),
                      "breakout_pct":round(float(s["breakout_pct"]),2),
                      "gross_return":exit_price/ep-1,"net_return":net,"daily_returns":daily_returns,
                      "exit_reason":reason,"delisted_proxy":True,
                      "market_breadth_5d":s.get("market_breadth_5d"),
                      "market_features":s.get("market_features",{}),
                      "holding_calendar_days":(exit_date-date.fromisoformat(entry["date"])).days})
                    delisted_proxy_count+=1
                    next_available=exit_date
                    continue
                open_positions=1
                unresolved_position={"code":s["code"],"signal_date":sd.isoformat(),
                  "entry_date":entry["date"],"last_stock_date":s["last_stock_date"],
                  "last_stock_close":s["last_stock_close"],
                  "security_status":s.get("security_status"),
                  "security_out_date":s.get("security_out_date"),
                  "security_name":s.get("security_name")}
                next_available=date.max
                break
            target_idx=min(max(1,int(holding_sessions)),len(path)-1)
            if not path[target_idx]["tradable"] or path[target_idx].get("locked_down",False):
                next_idx=next((i for i in range(target_idx+1,len(path))
                               if path[i]["tradable"] and not path[i].get("locked_down",False)),None)
                if next_idx is None:
                    open_positions=1
                    unresolved_position={"code":s["code"],"signal_date":sd.isoformat(),
                      "entry_date":entry["date"],"last_stock_date":s["last_stock_date"],
                      "last_stock_close":s["last_stock_close"],
                      "security_status":s.get("security_status"),
                      "security_out_date":s.get("security_out_date"),
                      "security_name":s.get("security_name")}
                    next_available=date.max
                    break
                exit_day=path[next_idx]; exit_price=exit_day["open"]
                reason=f"time exit after {holding_sessions} sessions; delayed for suspension/limit lock"
            else:
                exit_day=path[target_idx]; exit_price=exit_day["close"]
                reason=f"{holding_sessions}-exchange-session time exit"
        net=(exit_price*(1-one_way_cost))/(ep*(1+one_way_cost))-1
        daily_returns=[]; previous_mark=ep
        for day_no,day in enumerate(path):
            if day_no==0: mark=day["close"]
            elif day["date"]==exit_day["date"]: mark=exit_price
            elif day["tradable"]: mark=day["close"]
            else: mark=previous_mark
            if mark is None or mark<=0: continue
            daily_returns.append(mark/previous_mark-1)
            previous_mark=mark
            if day["date"]==exit_day["date"]: break
        if daily_returns:
            daily_returns[0]=(entry["close"]/(ep*(1+one_way_cost)))-1
            daily_returns[-1]=(1+daily_returns[-1])*(1-one_way_cost)-1
        trades.append({"signal_date":sd.isoformat(),"entry_date":entry["date"],
          "exit_date":exit_day["date"],"code":s["code"],
          "activity_ratio":round(float(s["activity_ratio"]),2),"breakout_pct":round(float(s["breakout_pct"]),2),
          "gross_return":exit_price/ep-1,"net_return":net,"daily_returns":daily_returns,
          "exit_reason":reason,"market_breadth_5d":s.get("market_breadth_5d"),
          "market_features":s.get("market_features",{}),
          "holding_calendar_days":(date.fromisoformat(exit_day["date"])-date.fromisoformat(entry["date"])).days})
        next_available=date.fromisoformat(exit_day["date"])
    return trades,open_positions,unresolved_position,delisted_proxy_count


def summarize_multi_position_period(items, slot_count, period_start, period_end):
    """Rebuild a fixed-slot portfolio for one chronological split, with idle cash retained."""
    start=date.fromisoformat(period_start); end=date.fromisoformat(period_end)
    eligible=[x for x in items
      if date.fromisoformat(x["trade"]["entry_date"])>=start
      and date.fromisoformat(x["trade"]["exit_date"])<end]
    slots=[{"available":date.min,"daily":{}} for _ in range(slot_count)]
    assigned=[]
    for item in sorted(eligible,key=lambda x:(x["trade"]["entry_date"],
                                               x["trade"]["signal_date"],x["trade"]["code"])):
        trade=item["trade"]; entry_date=date.fromisoformat(trade["entry_date"])
        available=[(slot["available"],i) for i,slot in enumerate(slots)
                   if slot["available"]<=entry_date]
        if not available: continue
        _,idx=min(available); slot=slots[idx]
        path=item["candidate"]["path"]; returns=trade.get("daily_returns",[])
        dates=[d["date"] for d in path[:len(returns)]]
        if len(returns)>len(dates): dates.append(trade["exit_date"])
        for day,ret in zip(dates,returns):
            slot["daily"][day]=slot["daily"].get(day,1.0)*(1.0+float(ret))
        slot["available"]=date.fromisoformat(trade["exit_date"])
        assigned.append(trade)
    all_dates=sorted({day for slot in slots for day in slot["daily"]})
    values=[1.0/slot_count for _ in slots]
    equity=1.0; peak=1.0; max_dd=0.0
    for day in all_dates:
        for i,slot in enumerate(slots):
            if day in slot["daily"]: values[i]*=slot["daily"][day]
        equity=sum(values); peak=max(peak,equity)
        max_dd=min(max_dd,equity/peak-1.0)
    wins=[t["net_return"] for t in assigned if t["net_return"]>0]
    losses=[t["net_return"] for t in assigned if t["net_return"]<0]
    years=max((end-start).days/365.25,1/365.25)
    cagr=((equity**(1.0/years)-1.0)*100.0) if equity>0 else -100.0
    return {"trades":len(assigned),
      "win_rate_pct":round(100.0*len(wins)/len(assigned),2) if assigned else None,
      "profit_factor":round(sum(wins)/abs(sum(losses)),3) if losses else ("inf" if wins else None),
      "portfolio_return_pct":round((equity-1.0)*100.0,2),
      "portfolio_cagr_pct":round(cagr,2),
      "daily_marked_drawdown_pct":round(max_dd*100.0,2),
      "period_start":period_start,"period_end_exclusive":period_end}


def simulate_multi_position_portfolio(candidates, max_positions, one_way_cost=0.0015, stop_loss_pct=8, holding_sessions=10):
    """Independent 05 candidate execution plus an equal-slot portfolio simulation."""
    ranked=sorted(candidates,key=lambda x:(x["signal_date"],-x["activity_ratio"],-x["breakout_pct"],x["code"]))
    isolated=[]
    for candidate in ranked:
        trades,opened,unresolved,delisted=simulate_candidates([dict(candidate)],one_way_cost,stop_loss_pct,holding_sessions)
        if trades:
            trade=trades[0]
            isolated.append({"candidate":candidate,"trade":trade,"unresolved":False,
                             "exit_date":date.fromisoformat(trade["exit_date"])})
        elif opened and unresolved:
            isolated.append({"candidate":candidate,"trade":None,"unresolved":True,
                             "exit_date":date.max,"unresolved_detail":unresolved})
    selected=[]; active=[]
    for item in isolated:
        c=item["candidate"]; signal=c["signal_date"]
        active=[p for p in active if p["exit_date"]>signal]
        if max_positions is not None and len(active)>=max_positions: continue
        if any(p["code"]==c["code"] for p in active): continue
        selected.append(item)
        active.append({"code":c["code"],"exit_date":item["exit_date"]})
    completed=[x for x in selected if x["trade"] is not None]
    if max_positions is None:
        events=[]
        for x in selected:
            start=date.fromisoformat(x["trade"]["entry_date"]) if x["trade"] else x["candidate"]["path"][0]["date"]
            events.append((str(start),1))
            if x["exit_date"]!=date.max: events.append((x["exit_date"].isoformat(),-1))
        running=peak_slots=0
        for _,delta in sorted(events,key=lambda z:(z[0],z[1])):
            running+=delta; peak_slots=max(peak_slots,running)
        slot_count=max(1,peak_slots)
    else:
        slot_count=max_positions
    slots=[{"available":date.min,"equity":1.0/slot_count,"daily":{}} for _ in range(slot_count)]
    assigned=[]
    for item in sorted(completed,key=lambda x:(x["trade"]["entry_date"],x["trade"]["signal_date"],x["trade"]["code"])):
        trade=item["trade"]; entry_date=date.fromisoformat(trade["entry_date"])
        available=[(s["available"],i) for i,s in enumerate(slots) if s["available"]<=entry_date]
        if not available: continue
        _,slot_idx=min(available); slot=slots[slot_idx]
        path=item["candidate"]["path"]; returns=trade.get("daily_returns",[])
        dates=[d["date"] for d in path[:len(returns)]]
        if len(returns)>len(dates): dates.append(trade["exit_date"])
        for day,ret in zip(dates,returns):
            slot["daily"][day]=slot["daily"].get(day,1.0)*(1.0+float(ret))
        slot["available"]=date.fromisoformat(trade["exit_date"])
        assigned.append(trade)
    all_dates=sorted({d for s in slots for d in s["daily"]})
    equity=1.0; peak=1.0; max_dd=0.0; curve=[]
    slot_values=[1.0/slot_count for _ in slots]
    for day in all_dates:
        for i,slot in enumerate(slots):
            if day in slot["daily"]: slot_values[i]*=slot["daily"][day]
        equity=sum(slot_values); peak=max(peak,equity)
        max_dd=min(max_dd,equity/peak-1.0)
        curve.append({"date":day,"equity":round(equity,8)})
    years=max((date.fromisoformat(all_dates[-1])-date.fromisoformat(all_dates[0])).days/365.25,1/365.25) if all_dates else None
    cagr=((equity**(1.0/years)-1.0)*100) if years and equity>0 else (-100.0 if years else None)
    wins=sum(1 for t in assigned if t["net_return"]>0)
    gross_win=sum(t["net_return"] for t in assigned if t["net_return"]>0)
    gross_loss=abs(sum(t["net_return"] for t in assigned if t["net_return"]<0))
    dataset_end=max((x["candidate"]["path"][-1]["date"] for x in selected
                      if x["candidate"].get("path")),default="2026-12-09")
    period_audit={
      "train_1990_2020":summarize_multi_position_period(
        completed,slot_count,"1990-12-19","2021-01-01"),
      "validation_2021_2023":summarize_multi_position_period(
        completed,slot_count,"2021-01-01","2024-01-01"),
      "out_of_sample_2024_plus":summarize_multi_position_period(
        completed,slot_count,"2024-01-01",
        (date.fromisoformat(dataset_end)+timedelta(days=1)).isoformat())
    }
    return {
        "max_positions":"unlimited" if max_positions is None else max_positions,
        "portfolio_slots":slot_count,
        "candidate_signals":len(candidates),"selected_positions":len(selected),
        "completed_trades":len(assigned),
        "unresolved_positions":sum(1 for x in selected if x["unresolved"]),
        "skipped_for_capacity_or_same_stock":len(isolated)-len(selected),
        "trade_win_rate_pct":round(100*wins/len(assigned),2) if assigned else None,
        "trade_profit_factor":round(gross_win/gross_loss,3) if gross_loss else ("inf" if gross_win else None),
        "portfolio_total_return_pct":round((equity-1)*100,2) if all_dates else None,
        "portfolio_cagr_pct":round(cagr,2) if cagr is not None else None,
        "portfolio_max_drawdown_pct":round(max_dd*100,2) if all_dates else None,
        "period_audit":period_audit,
        "portfolio_equity_curve":curve,"trades":assigned
    }


def analyze_trades(trades):
    buckets={"train_1990_2020":[t for t in trades if t["entry_date"]<"2021-01-01" and t["exit_date"]<"2021-01-01"],
      "validation_2021_2023":[t for t in trades if "2021-01-01"<=t["entry_date"]<"2024-01-01" and t["exit_date"]<"2024-01-01"],
      "out_of_sample_2024_plus":[t for t in trades if t["entry_date"]>="2024-01-01"],"all":trades}
    boundary_crossing=[t for t in trades if t["entry_date"]<"2024-01-01" and
                       ((t["entry_date"]<"2021-01-01" and t["exit_date"]>="2021-01-01") or
                        ("2021-01-01"<=t["entry_date"]<"2024-01-01" and t["exit_date"]>="2024-01-01"))]
    by_year={}
    for t in trades: by_year.setdefault(t["entry_date"][:4],[]).append(t)
    writeoff_metrics={}
    for key,items in buckets.items():
        stressed=[]
        for t in items:
            if t.get("delisted_proxy"):
                x=dict(t); x["net_return"]=-1.0; x["daily_returns"]=[-1.0]
                stressed.append(x)
            else: stressed.append(t)
        writeoff_metrics[key]=summarize(stressed)
    return {"metrics":{k:summarize(v) for k,v in buckets.items()},
      "delisting_writeoff_sensitivity":writeoff_metrics,
      "delisted_proxy_count":sum(1 for t in trades if t.get("delisted_proxy")),
      "boundary_crossing":len(boundary_crossing),
      "by_entry_year":{y:summarize(v) for y,v in sorted(by_year.items())},
      "exit_reason_counts":{reason:sum(1 for t in trades if t["exit_reason"]==reason)
                            for reason in sorted({t["exit_reason"] for t in trades})},
      "trades":trades,
      "market_breadth_regimes":summarize_breadth_groups(trades),
      "market_breadth_by_period":{
        "train_1990_2020":summarize_breadth_groups(buckets["train_1990_2020"]),
        "validation_2021_2023":summarize_breadth_groups(buckets["validation_2021_2023"]),
        "out_of_sample_2024_plus":summarize_breadth_groups(buckets["out_of_sample_2024_plus"]),
        "all":summarize_breadth_groups(trades)
      }}

def run(con,security_meta=None):
    security_meta=security_meta or {}
    calendar_dates=[r[0] for r in con.execute("SELECT DISTINCT d FROM raw_daily ORDER BY d").fetchall()]
    calendar_pos={d:i for i,d in enumerate(calendar_dates)}
    # Point-in-time market regime features. Every value is computed from
    # information available at that day's close and smoothed over the trailing
    # five exchange sessions; execution remains next-session open.
    breadth_rows=con.execute("""
      WITH rolling AS (
        SELECT code,d,c,
          AVG(c) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) ma20,
          AVG(c) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
          LAG(c,1) OVER(PARTITION BY code ORDER BY d) c1,
          LAG(c,5) OVER(PARTITION BY code ORDER BY d) c5,
          LAG(c,20) OVER(PARTITION BY code ORDER BY d) c20,
          COUNT(*) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) n60
        FROM bars
        WHERE ts='1' AND COALESCE(st,'0') NOT IN ('1','true','True')
      )
      SELECT d,
        AVG(CASE WHEN c>ma20 THEN 1.0 ELSE 0.0 END) breadth_ma20,
        AVG(CASE WHEN c>ma60 THEN 1.0 ELSE 0.0 END) breadth_ma60,
        AVG(CASE WHEN c>c1 THEN 1.0 ELSE 0.0 END) advancers_1d,
        AVG(CASE WHEN c>c5 THEN 1.0 ELSE 0.0 END) advancers_5d,
        AVG(CASE WHEN c>c20 THEN 1.0 ELSE 0.0 END) advancers_20d,
        COUNT(*) stocks
      FROM rolling WHERE n60=60 AND c1 IS NOT NULL AND c5 IS NOT NULL AND c20 IS NOT NULL
      GROUP BY d ORDER BY d
    """).fetchall()
    raw_features=[]
    for row in breadth_rows:
        d=row[0]
        raw_features.append((d,{
          "breadth_ma20":float(row[1]),"breadth_ma60":float(row[2]),
          "advancers_1d":float(row[3]),"advancers_5d":float(row[4]),
          "advancers_20d":float(row[5]),"stocks":int(row[6])}))
    market_features={}
    for i,(d,_) in enumerate(raw_features):
        window=raw_features[max(0,i-4):i+1]
        keys=("breadth_ma20","breadth_ma60","advancers_1d","advancers_5d","advancers_20d")
        market_features[d]={key:sum(x[1][key] for x in window)/len(window) for key in keys}
        market_features[d]["stocks"]=raw_features[i][1]["stocks"]
        if i>=5:
            prior_i=i-5
            prior_window=raw_features[max(0,prior_i-4):prior_i+1]
            prior_breadth=sum(x[1]["breadth_ma60"] for x in prior_window)/len(prior_window)
            market_features[d]["breadth_ma60_change_5d"]=market_features[d]["breadth_ma60"]-prior_breadth
        else:
            market_features[d]["breadth_ma60_change_5d"]=None
    market_breadth={d:v["breadth_ma60"] for d,v in market_features.items()}
    market_stats={"days":len(market_features),
      "risk_on_days":sum(1 for v in market_breadth.values() if v>=0.55),
      "risk_on_days_pct":round(100*sum(1 for v in market_breadth.values() if v>=0.55)/len(market_breadth),2) if market_breadth else None,
      "mean_5day_breadth_pct":round(100*sum(market_breadth.values())/len(market_breadth),2) if market_breadth else None,
      "mean_5day_ma20_breadth_pct":round(100*sum(v["breadth_ma20"] for v in market_features.values())/len(market_features),2) if market_features else None,
      "mean_5day_advancers_5d_pct":round(100*sum(v["advancers_5d"] for v in market_features.values())/len(market_features),2) if market_features else None}
    cur=con.execute("SELECT code,d,o,h,l,c,activity,st,ts,pct FROM bars ORDER BY code,d")
    candidates={"01_box_contraction":[],"02_trend_breakout":[],"03_pullback_reclaim":[],
                "04_breadth_filtered_box":[],"05_breakout_retest":[],"05_filtered_retest":[],
                "06_oversold_reversal":[],"06_oversold_reversal_breadth_below40":[],"06_oversold_reversal_breadth_below40_not_rising":[],
                "07_false_break_reclaim_120":[],"07_false_break_reclaim_180":[],
                "07_false_break_reclaim_250":[],"08_long_base_breakout_retest_120":[]}
    current_code=None; security=[]
    def flush():
        if security:
            found=process_security(current_code,security,calendar_dates,calendar_pos,
                                   security_meta.get(current_code,{}),market_breadth,market_features)
            for key,items in found.items(): candidates[key].extend(items)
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
    results={}
    names={"01_box_contraction":"20日箱体收敛放量突破",
           "02_trend_breakout":"55日趋势新高突破（MA20>MA60）",
           "03_pullback_reclaim":"强势突破后缩量回踩MA20再转强",
           "04_breadth_filtered_box":"市场广度过滤的20日箱体突破",
           "05_breakout_retest":"20日箱顶回踩确认再启动",
           "05_filtered_retest":"05筛选条件在信号生成阶段应用（独立重模拟）",
           "06_oversold_reversal":"急跌后放量收复前高反转",
           "06_oversold_reversal_breadth_below40":"急跌收复前高＋市场广度低于40%",
           "06_oversold_reversal_breadth_below40_not_rising":"急跌收复前高＋市场广度低于40%且5日广度不再恶化",
           "07_false_break_reclaim_120":"120日蓄势区假跌破修复（探索组）",
           "07_false_break_reclaim_180":"180日蓄势区假跌破修复（探索组）",
           "07_false_break_reclaim_250":"250日蓄势区假跌破修复（探索组）",
           "08_long_base_breakout_retest_120":"120日长期蓄势突破—缩量回踩—重新站回"}
    for key,items in candidates.items():
        trades,open_positions,unresolved_position,delisted_proxy_count=simulate_candidates(items)
        analysis=analyze_trades(trades)
        results[key]={"name":names[key],"metrics":analysis["metrics"],
          "trade_count":len(trades),"open_positions_at_dataset_end":open_positions,
          "unresolved_position":unresolved_position,"delisted_proxy_count":delisted_proxy_count,
          "delisting_writeoff_sensitivity":analysis["delisting_writeoff_sensitivity"],
          "market_breadth_regimes":analysis["market_breadth_regimes"],
          "market_breadth_by_period":analysis["market_breadth_by_period"],
          "boundary_crossing_trades_excluded_from_train_validation":analysis["boundary_crossing"],
          "by_entry_year":analysis["by_entry_year"],"exit_reason_counts":analysis["exit_reason_counts"],
          "trades":trades}
    # Strict-cost, capacity and winner-concentration audit for the
    # independently generated low-breadth oversold-reversal stream.
    key06b="06_oversold_reversal_breadth_below40"
    stream06b=candidates[key06b]
    strict06b,opened06b,unresolved06b,delisted06b=simulate_candidates(
        list(stream06b),one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
    analysis06b=analyze_trades(strict06b)
    oos06b=[t for t in strict06b if t["entry_date"]>="2024-01-01"]
    ranked06b=sorted(oos06b,key=lambda t:t["net_return"],reverse=True)
    exclusions06b={}
    for top_n in (3,5):
        excluded={(t["signal_date"],t["code"]) for t in ranked06b[:top_n]}
        remaining=[x for x in stream06b
                   if (x["signal_date"].isoformat(),x["code"]) not in excluded]
        rerun,_,_,_=simulate_candidates(list(remaining),one_way_cost=0.0030,
                                        stop_loss_pct=8,holding_sessions=10)
        exclusions06b[f"excluding_top{top_n}_resimulated_oos"]=analyze_trades(rerun)["metrics"]["out_of_sample_2024_plus"]
    capacities06b={}
    for capacity,label in ((1,"1"),(3,"3")):
        capacities06b[label]=simulate_multi_position_portfolio(
            stream06b,capacity,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
    results[key06b]["strict_cost_audit"]={
        "one_way_cost_pct":0.30,"stop_loss_pct":8,"holding_sessions":10,
        "metrics":analysis06b["metrics"],"by_entry_year":analysis06b["by_entry_year"],
        "top_winner_concentration":exclusions06b,"portfolio_capacities":capacities06b,
        "open_positions_at_dataset_end":opened06b,"unresolved_position":unresolved06b,
        "delisted_proxy_count":delisted06b
    }

    # New predeclared 06 breadth-state candidate: only buy oversold reclaims
    # when market breadth is below 40% and its 5-session smoothed value is not rising.
    # Evaluate a fixed stop/holding grid, 0.30% one-way costs, and OOS winner removal.
    key06c="06_oversold_reversal_breadth_below40_not_rising"
    stream06c=candidates[key06c]
    matrix06c={}
    for stop in (8,10,12):
        for holding in (10,15,20):
            trades06c,opened06c,unresolved06c,delisted06c=simulate_candidates(
                list(stream06c),one_way_cost=0.0030,stop_loss_pct=stop,
                holding_sessions=holding)
            analysis06c=analyze_trades(trades06c)
            oos06c=[t for t in trades06c if t["entry_date"]>="2024-01-01"]
            ranked06c=sorted(oos06c,key=lambda t:t["net_return"],reverse=True)
            exclusions06c={}
            for top_n in (3,5):
                excluded={(t["signal_date"],t["code"]) for t in ranked06c[:top_n]}
                remaining=[x for x in stream06c
                    if (x["signal_date"].isoformat(),x["code"]) not in excluded]
                rerun06c,_,_,_=simulate_candidates(
                    list(remaining),one_way_cost=0.0030,stop_loss_pct=stop,
                    holding_sessions=holding)
                exclusions06c[f"excluding_top{top_n}_resimulated_oos"]=(
                    analyze_trades(rerun06c)["metrics"]["out_of_sample_2024_plus"])
            matrix06c[f"stop_{stop}_hold_{holding}"]={
                "candidate_signals":len(stream06c),
                "completed_trades":len(trades06c),
                "metrics":analysis06c["metrics"],
                "by_entry_year":{y:x for y,x in analysis06c["by_entry_year"].items() if y>="2021"},
                "top_winner_exclusions":exclusions06c,
                "open_positions_at_dataset_end":opened06c,
                "unresolved_position":unresolved06c,
                "delisted_proxy_count":delisted06c}
    capacity06c={}
    for capacity,label in ((1,"1"),(3,"3")):
        capacity06c[label]=simulate_multi_position_portfolio(
            stream06c,capacity,one_way_cost=0.0030,stop_loss_pct=10,
            holding_sessions=20)
    results[key06c]["breadth_state_robustness_audit"]={
        "candidate_rule":"06 oversold reclaim + market breadth <40% + 5-session smoothed breadth change <=0",
        "one_way_cost_pct":0.30,
        "stop_loss_pct":[8,10,12],
        "holding_sessions":[10,15,20],
        "selection_note":"Predeclared 3x3 stop/holding grid; train and validation first, OOS diagnostic only. OOS top-3/top-5 exclusions are independently re-simulated. Capacity 1/3 uses stop 10% and 20 sessions.",
        "results":matrix06c,
        "portfolio_capacities":capacity06c}
    
    # Strategy 07 robustness audit: higher costs, limited capacity, and
    # OOS top-winner removal for each predeclared base length.
    for strategy_key in ("07_false_break_reclaim_120","07_false_break_reclaim_180",
                         "07_false_break_reclaim_250"):
        stream=candidates[strategy_key]
        strict_trades,strict_open,strict_unresolved,strict_delisted=simulate_candidates(
            list(stream),one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
        strict_analysis=analyze_trades(strict_trades)
        oos_trades=[t for t in strict_trades if t["entry_date"]>="2024-01-01"]
        ranked=sorted(oos_trades,key=lambda t:t["net_return"],reverse=True)
        concentration={}
        for top_n in (3,5):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:top_n]}
            remaining=[x for x in stream
                       if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun,_,_,_=simulate_candidates(list(remaining),one_way_cost=0.0030,
                                            stop_loss_pct=8,holding_sessions=10)
            concentration[f"excluding_top{top_n}_resimulated_oos"]=analyze_trades(rerun)["metrics"]["out_of_sample_2024_plus"]
        capacities={}
        for capacity,label in ((1,"1"),(3,"3")):
            capacities[label]=simulate_multi_position_portfolio(
                stream,capacity,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
        results[strategy_key]["strict_cost_audit"]={
          "one_way_cost_pct":0.30,
          "metrics":strict_analysis["metrics"],
          "by_entry_year":strict_analysis["by_entry_year"],
          "top_winner_concentration":concentration,
          "portfolio_capacities":capacities,
          "open_positions_at_dataset_end":strict_open,
          "unresolved_position":strict_unresolved,
          "delisted_proxy_count":strict_delisted
        }

    # Predeclared 07 quality-gate x exit-horizon matrix. This only tightens
    # the original 120/180/250-day candidate streams; it does not pretend to
    # discover signals excluded by the base definition. All cells use 0.30%
    # one-way costs and an 8% stop. Top-winner exclusions are re-simulated
    # within each cell so later eligible signals can take the freed slot.
    quality_exit_gates={
      "base_all":lambda x:True,
      "undercut_le_3pct":lambda x:x.get("undercut_depth_pct") is not None and x["undercut_depth_pct"]<=3.0,
      "undercut_le_4pct":lambda x:x.get("undercut_depth_pct") is not None and x["undercut_depth_pct"]<=4.0,
      "base_width_le_35pct":lambda x:x.get("base_width_pct") is not None and x["base_width_pct"]<=35.0,
      "trend_aligned":lambda x:x.get("ma20_vs_ma60") is not None and x.get("signal_close_vs_ma20") is not None and x["ma20_vs_ma60"]>=0 and x["signal_close_vs_ma20"]>=0,
      "market_breadth_ma60_ge_50pct":lambda x:x.get("market_features",{}).get("breadth_ma60") is not None and x["market_features"]["breadth_ma60"]>=0.50,
      "shallow_trend_breadth":lambda x:x.get("undercut_depth_pct") is not None and x["undercut_depth_pct"]<=3.0 and x.get("ma20_vs_ma60") is not None and x.get("signal_close_vs_ma20") is not None and x["ma20_vs_ma60"]>=0 and x["signal_close_vs_ma20"]>=0 and x.get("market_features",{}).get("breadth_ma60") is not None and x["market_features"]["breadth_ma60"]>=0.50
    }
    for strategy_key in ("07_false_break_reclaim_120","07_false_break_reclaim_180",
                         "07_false_break_reclaim_250"):
        stream=candidates[strategy_key]
        matrix={}
        for gate_name,gate in quality_exit_gates.items():
            chosen=[x for x in stream if gate(x)]
            for holding in (5,7,10,15,20):
                trades,opened,unresolved,delisted=simulate_candidates(
                    list(chosen),one_way_cost=0.0030,stop_loss_pct=8,
                    holding_sessions=holding)
                analysis=analyze_trades(trades)
                oos=[t for t in trades if t["entry_date"]>="2024-01-01"]
                ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
                exclusions={}
                for top_n in (3,5):
                    excluded={(t["signal_date"],t["code"]) for t in ranked[:top_n]}
                    remaining=[x for x in chosen
                      if (x["signal_date"].isoformat(),x["code"]) not in excluded]
                    rerun,_,_,_=simulate_candidates(
                        list(remaining),one_way_cost=0.0030,stop_loss_pct=8,
                        holding_sessions=holding)
                    exclusions[f"excluding_top{top_n}_resimulated_oos"]=(
                        analyze_trades(rerun)["metrics"]["out_of_sample_2024_plus"])
                matrix[f"{gate_name}_hold_{holding}"]={
                  "candidate_signals":len(chosen),
                  "completed_trades":len(trades),
                  "metrics":analysis["metrics"],
                  "by_entry_year":{y:v for y,v in analysis["by_entry_year"].items() if y>="2021"},
                  "top_winner_exclusions":exclusions,
                  "open_positions_at_dataset_end":opened,
                  "unresolved_position":unresolved,
                  "delisted_proxy_count":delisted
                }
        results[strategy_key]["predeclared_quality_exit_matrix"]={
          "matrix_cells":len(matrix),
          "quality_gates":list(quality_exit_gates.keys()),
          "holding_sessions":[5,7,10,15,20],
          "one_way_cost_pct":0.30,
          "stop_loss_pct":8,
          "selection_note":"Exploratory within-base candidate matrix. Compare train and validation first; inspect untouched OOS only after gate/exit choices are frozen. Each OOS top-3/top-5 exclusion is independently re-simulated. Does not test candidates outside the original base definition.",
          "results":matrix
        }

    # Strategy 08 strict-cost exit-horizon audit. The candidate stream is
    # generated before execution; each holding horizon is independently
    # simulated at 0.30% one-way cost and an 8% stop. OOS top-winner removal
    # re-simulates the remaining candidate stream to release occupied slots.
    stream08=candidates["08_long_base_breakout_retest_120"]
    matrix08={}
    for holding in (5,7,10,15,20):
        trades08,opened08,unresolved08,delisted08=simulate_candidates(
            list(stream08),one_way_cost=0.0030,stop_loss_pct=8,
            holding_sessions=holding)
        analysis08=analyze_trades(trades08)
        oos08=[t for t in trades08 if t["entry_date"]>="2024-01-01"]
        ranked08=sorted(oos08,key=lambda t:t["net_return"],reverse=True)
        exclusions08={}
        for top_n in (3,5):
            excluded={(t["signal_date"],t["code"]) for t in ranked08[:top_n]}
            remaining=[x for x in stream08
                if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun08,_,_,_=simulate_candidates(
                list(remaining),one_way_cost=0.0030,stop_loss_pct=8,
                holding_sessions=holding)
            exclusions08[f"excluding_top{top_n}_resimulated_oos"]=(
                analyze_trades(rerun08)["metrics"]["out_of_sample_2024_plus"])
        matrix08[f"hold_{holding}"]={
            "candidate_signals":len(stream08),"completed_trades":len(trades08),
            "metrics":analysis08["metrics"],
            "by_entry_year":{y:v for y,v in analysis08["by_entry_year"].items() if y>="2021"},
            "oos_top_winner_exclusions":exclusions08,
            "open_positions_at_dataset_end":opened08,
            "unresolved_position":unresolved08,"delisted_proxy_count":delisted08}
    results["08_long_base_breakout_retest_120"]["strict_cost_exit_matrix"]={
        "base_sessions":120,"base_width_max_pct":45,
        "one_way_cost_pct":0.30,"stop_loss_pct":8,
        "holding_sessions":[5,7,10,15,20],
        "selection_note":"Predeclared 120-session base breakout, next 3-10 sessions controlled retest and reclaim; train/validation/OOS and top-winner exclusions are reported separately.",
        "results":matrix08}

    # Controlled stop/holding matrix for strategy 08. Costs are fixed at
    # 0.30% one-way; vary only stop and holding horizon. Top-5 OOS winners
    # are removed from the candidate stream and the portfolio is re-simulated.
    stop_holding_matrix08={}
    for stop_pct in (6,8,10,12):
        for holding in (5,10,15,20):
            trades08,opened08,unresolved08,delisted08=simulate_candidates(
                list(stream08),one_way_cost=0.0030,stop_loss_pct=stop_pct,
                holding_sessions=holding)
            analysis08=analyze_trades(trades08)
            oos08=[t for t in trades08 if t["entry_date"]>="2024-01-01"]
            ranked08=sorted(oos08,key=lambda t:t["net_return"],reverse=True)
            excluded={(t["signal_date"],t["code"]) for t in ranked08[:5]}
            remaining=[x for x in stream08
                if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun08,_,_,_=simulate_candidates(
                list(remaining),one_way_cost=0.0030,stop_loss_pct=stop_pct,
                holding_sessions=holding)
            stop_holding_matrix08[f"stop_{stop_pct}_hold_{holding}"]={
                "candidate_signals":len(stream08),"completed_trades":len(trades08),
                "metrics":analysis08["metrics"],
                "by_entry_year":{y:v for y,v in analysis08["by_entry_year"].items() if y>="2021"},
                "excluding_top5_resimulated_oos":analyze_trades(rerun08)["metrics"]["out_of_sample_2024_plus"],
                "open_positions_at_dataset_end":opened08,
                "unresolved_position":unresolved08,"delisted_proxy_count":delisted08}
    results["08_long_base_breakout_retest_120"]["stop_holding_matrix"]={
        "one_way_cost_pct":0.30,"stop_loss_pct":[6,8,10,12],
        "holding_sessions":[5,10,15,20],
        "selection_note":"Predeclared 4x4 stop/holding sensitivity. Select using train and validation only; OOS and top-5 removal are diagnostic.",
        "results":stop_holding_matrix08}

    # Multi-stock portfolio audits for both the original and pre-filtered 05
    # candidate streams. Each capacity is selected chronologically and then
    # independently summarized in train, validation and untouched OOS periods.
    for strategy_key in ("05_breakout_retest","05_filtered_retest"):
        multi_position_audit={}
        for capacity,label in ((1,"1"),(3,"3"),(5,"5"),(10,"10"),(None,"unlimited")):
            multi_position_audit[label]=simulate_multi_position_portfolio(
                candidates[strategy_key],capacity)
        results[strategy_key]["multi_position_portfolio_audit"]=multi_position_audit

    # Pre-specified robustness checks for the strongest exploratory candidate.
    # Re-simulate after filtering candidates (rather than filtering completed trades)
    # so rejected signals correctly release the single-position slot.
    base=results["05_breakout_retest"]["trades"]
    oos=[t for t in base if t["entry_date"]>="2024-01-01"]
    winners=sorted(oos,key=lambda t:t["net_return"],reverse=True)
    gross_positive=sum(t["net_return"] for t in oos if t["net_return"]>0)
    net_sum=sum(t["net_return"] for t in oos)
    top3_keys={(t["signal_date"],t["code"]) for t in winners[:3]}
    top5_keys={(t["signal_date"],t["code"]) for t in winners[:5]}
    remaining_top3=[x for x in candidates["05_breakout_retest"]
                    if (x["signal_date"].isoformat(),x["code"]) not in top3_keys]
    remaining_top5=[x for x in candidates["05_breakout_retest"]
                    if (x["signal_date"].isoformat(),x["code"]) not in top5_keys]
    trades_without_top3,_,_,_=simulate_candidates(list(remaining_top3))
    trades_without_top5,_,_,_=simulate_candidates(list(remaining_top5))
    audit_without_top3=analyze_trades(trades_without_top3)
    audit_without_top5=analyze_trades(trades_without_top5)
    concentration={
      "oos_trades":len(oos),
      "top3_share_of_positive_gross_pct":round(100*sum(t["net_return"] for t in winners[:3])/gross_positive,2) if gross_positive>0 else None,
      "top3_share_of_net_sum_pct":round(100*sum(t["net_return"] for t in winners[:3])/net_sum,2) if net_sum>0 else None,
      "excluding_top3_re_simulated_oos":audit_without_top3["metrics"]["out_of_sample_2024_plus"],
      "excluding_top3_re_simulated_by_year":audit_without_top3["by_entry_year"],
      "excluding_top5_re_simulated_oos":audit_without_top5["metrics"]["out_of_sample_2024_plus"],
      "excluding_top5_re_simulated_by_year":audit_without_top5["by_entry_year"]
    }
    results["05_breakout_retest"]["oos_concentration_audit"]=concentration
    breadth_experiments={}
    for threshold in (0.40,0.55):
        selected=[x for x in candidates["05_breakout_retest"]
                  if x.get("market_breadth_5d") is not None and x["market_breadth_5d"]>=threshold]
        filtered_trades,filtered_open,filtered_unresolved,filtered_delisted=simulate_candidates(list(selected))
        filtered_analysis=analyze_trades(filtered_trades)
        breadth_experiments[f"breadth_at_least_{int(threshold*100)}pct"]={
          "threshold_pct":int(threshold*100),"candidate_signals":len(selected),
          "trade_count":len(filtered_trades),"metrics":filtered_analysis["metrics"],
          "by_entry_year":filtered_analysis["by_entry_year"],
          "open_positions_at_dataset_end":filtered_open,
          "unresolved_position":filtered_unresolved,
          "delisted_proxy_count":filtered_delisted
        }
    results["05_breakout_retest"]["breadth_filter_experiments"]=breadth_experiments

    # Pre-declared market regime filters for the independently simulated 05
    # filtered-retest candidate stream. "2 of 3" requires broad participation
    # across medium-term trend, short-term trend and 5-session advance breadth.
    filtered_candidates=candidates["05_filtered_retest"]
    regime_rules={
      "breadth_ma60_at_least_55pct":lambda f: f.get("breadth_ma60",0)>=0.55,
      "two_of_three_at_least_50pct":lambda f: sum(
        f.get(k,0)>=0.50 for k in ("breadth_ma20","breadth_ma60","advancers_5d"))>=2,
      "advancers_5d_at_least_55pct":lambda f: f.get("advancers_5d",0)>=0.55
    }
    regime_audits={}
    for rule_name,rule in regime_rules.items():
        selected=[x for x in filtered_candidates if rule(x.get("market_features",{}))]
        selected_trades,selected_open,selected_unresolved,selected_delisted=simulate_candidates(list(selected))
        selected_analysis=analyze_trades(selected_trades)
        # Re-run the same selected candidate stream at higher one-way transaction costs.
        # This is a genuine candidate-level re-simulation, not a post-hoc haircut.
        cost_sensitivity={}
        for fee in (0.0015,0.0020,0.0030):
          fee_trades,fee_open,fee_unresolved,fee_delisted=simulate_candidates(list(selected),one_way_cost=fee)
          fee_analysis=analyze_trades(fee_trades)
          cost_sensitivity[f"one_way_{fee*100:.2f}pct"]={
            "metrics":fee_analysis["metrics"],
            "open_positions_at_dataset_end":fee_open,
            "unresolved_position":fee_unresolved,
            "delisted_proxy_count":fee_delisted}
        oos_trades=[t for t in selected_trades if t["entry_date"]>="2024-01-01"]
        ranked=sorted(oos_trades,key=lambda t:t["net_return"],reverse=True)
        gross_positive=sum(t["net_return"] for t in oos_trades if t["net_return"]>0)
        net_sum=sum(t["net_return"] for t in oos_trades)
        def re_sim_without(top_n):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:top_n]}
            kept=[x for x in selected if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun,_,_,_=simulate_candidates(list(kept))
            return analyze_trades(rerun)["metrics"]["out_of_sample_2024_plus"]
        # Strict follow-up: all costs, concentration exclusions and capacity
        # variants below use the same 0.30% one-way cost, 8% stop and 10-session exit.
        strict_trades,strict_open,strict_unresolved,strict_delisted=simulate_candidates(
            list(selected),one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
        strict_analysis=analyze_trades(strict_trades)
        strict_oos=[t for t in strict_trades if t["entry_date"]>="2024-01-01"]
        strict_ranked=sorted(strict_oos,key=lambda t:t["net_return"],reverse=True)
        strict_concentration={}
        for top_n in (3,5):
            strict_excluded={(t["signal_date"],t["code"]) for t in strict_ranked[:top_n]}
            strict_kept=[x for x in selected
                if (x["signal_date"].isoformat(),x["code"]) not in strict_excluded]
            strict_rerun,_,_,_=simulate_candidates(
                list(strict_kept),one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
            strict_concentration[f"excluding_top{top_n}_resimulated_oos"]=analyze_trades(
                strict_rerun)["metrics"]["out_of_sample_2024_plus"]
        strict_capacities={}
        for capacity,label in ((1,"1"),(3,"3"),(5,"5")):
            portfolio=simulate_multi_position_portfolio(
                selected,capacity,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
            cap_oos=[t for t in portfolio["trades"] if t["entry_date"]>="2024-01-01"]
            cap_ranked=sorted(cap_oos,key=lambda t:t["net_return"],reverse=True)
            cap_concentration={}
            for top_n in (3,5):
                cap_excluded={(t["signal_date"],t["code"]) for t in cap_ranked[:top_n]}
                cap_kept=[x for x in selected
                    if (x["signal_date"].isoformat(),x["code"]) not in cap_excluded]
                cap_rerun=simulate_multi_position_portfolio(
                    cap_kept,capacity,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
                cap_concentration[f"excluding_top{top_n}"]={
                    "period_audit":cap_rerun["period_audit"],
                    "completed_trades":cap_rerun["completed_trades"],
                    "trade_profit_factor":cap_rerun["trade_profit_factor"],
                    "portfolio_cagr_pct":cap_rerun["portfolio_cagr_pct"],
                    "portfolio_max_drawdown_pct":cap_rerun["portfolio_max_drawdown_pct"]}
            strict_capacities[label]={
                "base":portfolio,"oos_concentration":cap_concentration}
        strict_cost_audit={
          "one_way_cost_pct":0.30,"stop_loss_pct":8,"holding_sessions":10,
          "metrics":strict_analysis["metrics"],"by_entry_year":strict_analysis["by_entry_year"],
          "excluding_top_winners":strict_concentration,
          "portfolio_capacities":strict_capacities,
          "open_positions_at_dataset_end":strict_open,
          "unresolved_position":strict_unresolved,"delisted_proxy_count":strict_delisted}
        regime_audits[rule_name]={
          "candidate_signals":len(selected),"trade_count":len(selected_trades),
          "metrics":selected_analysis["metrics"],"by_entry_year":selected_analysis["by_entry_year"],
          "transaction_cost_sensitivity":cost_sensitivity,
          "oos_concentration":{
            "oos_trades":len(oos_trades),
            "top3_share_of_net_sum_pct":round(100*sum(t["net_return"] for t in ranked[:3])/net_sum,2) if net_sum>0 else None,
            "top3_share_of_positive_gross_pct":round(100*sum(t["net_return"] for t in ranked[:3])/gross_positive,2) if gross_positive>0 else None,
            "excluding_top3_re_simulated":re_sim_without(3),
            "excluding_top5_re_simulated":re_sim_without(5)},
          "strict_cost_030_audit":strict_cost_audit,
          "open_positions_at_dataset_end":selected_open,
          "unresolved_position":selected_unresolved,"delisted_proxy_count":selected_delisted}
    results["05_filtered_retest"]["breadth_filter_experiments"]=regime_audits

    # Stock-level retest quality and trend-alignment hypotheses.
    # Each gate is applied to candidates before a fresh single-position simulation.
    stock_quality_gates = {
      "signal_above_ma20_and_ma20_above_ma60": lambda x: x.get("signal_close_vs_ma20") is not None and x.get("ma20_vs_ma60") is not None and x["signal_close_vs_ma20"]>0 and x["ma20_vs_ma60"]>0,
      "ma20_above_ma60": lambda x: x.get("ma20_vs_ma60") is not None and x["ma20_vs_ma60"]>0,
      "pullback_depth_at_most_1_5pct": lambda x: x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5,
      "pullback_amount_at_most_70pct": lambda x: x.get("pullback_amount_ratio") is not None and x["pullback_amount_ratio"]<=0.70,
      "trend_plus_shallow_low_volume_retest": lambda x: x.get("signal_close_vs_ma20") is not None and x.get("ma20_vs_ma60") is not None and x.get("pullback_depth_pct") is not None and x.get("pullback_amount_ratio") is not None and x["signal_close_vs_ma20"]>0 and x["ma20_vs_ma60"]>0 and x["pullback_depth_pct"]<=2.0 and x["pullback_amount_ratio"]<=0.75
    }
    stock_quality_audits={}
    for gate_name,gate in stock_quality_gates.items():
        chosen=[x for x in filtered_candidates if gate(x)]
        gate_trades,gate_open,gate_unresolved,gate_delisted=simulate_candidates(
            list(chosen),one_way_cost=0.0030,stop_loss_pct=8)
        gate_analysis=analyze_trades(gate_trades)
        gate_oos=[t for t in gate_trades if t["entry_date"]>="2024-01-01"]
        ranked=sorted(gate_oos,key=lambda t:t["net_return"],reverse=True)
        excluded={(t["signal_date"],t["code"]) for t in ranked[:3]}
        kept=[x for x in chosen if (x["signal_date"].isoformat(),x["code"]) not in excluded]
        no_top3,_,_,_=simulate_candidates(list(kept),one_way_cost=0.0030,stop_loss_pct=8)
        stock_quality_audits[gate_name]={
          "candidate_signals":len(chosen),"trade_count":len(gate_trades),
          "metrics":gate_analysis["metrics"],"by_entry_year":gate_analysis["by_entry_year"],
          "oos_excluding_top3_re_simulated":analyze_trades(no_top3)["metrics"]["out_of_sample_2024_plus"],
          "open_positions_at_dataset_end":gate_open,
          "unresolved_position":gate_unresolved,"delisted_proxy_count":gate_delisted}
    results["05_filtered_retest"]["stock_level_retest_quality_sensitivity"]=stock_quality_audits

    # Portfolio-capacity audit for the predeclared trend-aligned retest gate.
    # This is evaluated at 0.30% one-way cost (stricter than the base 0.15%).
    trend_aligned_candidates=[x for x in filtered_candidates
      if stock_quality_gates["signal_above_ma20_and_ma20_above_ma60"](x)]
    trend_aligned_portfolio={}
    for capacity,label in ((1,"1"),(2,"2"),(3,"3"),(5,"5")):
        trend_aligned_portfolio[label]=simulate_multi_position_portfolio(
            trend_aligned_candidates,capacity,one_way_cost=0.0030,stop_loss_pct=8)
    results["05_filtered_retest"]["trend_aligned_multi_position_audit"]={
      "candidate_signals":len(trend_aligned_candidates),
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "capacities":trend_aligned_portfolio}

    # Full candidate-stream audit of the 7-session exit hypothesis.
    # Filters are applied before portfolio selection; all capacities share
    # the same 0.30% one-way cost and 8% stop.
    seven_session_portfolio={}
    for capacity,label in ((1,"1"),(2,"2"),(3,"3"),(5,"5")):
        base=simulate_multi_position_portfolio(
            filtered_candidates,capacity,one_way_cost=0.0030,
            stop_loss_pct=8,holding_sessions=7)
        oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
        ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
        def rerun_without_top(n):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:n]}
            remaining=[x for x in filtered_candidates
                       if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun=simulate_multi_position_portfolio(
                remaining,capacity,one_way_cost=0.0030,
                stop_loss_pct=8,holding_sessions=7)
            return {"period_audit":rerun["period_audit"],
                    "completed_trades":rerun["completed_trades"],
                    "trade_profit_factor":rerun["trade_profit_factor"]}
        seven_session_portfolio[label]={
            "base":base,
            "oos_excluding_top3_resimulation":rerun_without_top(3),
            "oos_excluding_top5_resimulation":rerun_without_top(5)}
    results["05_filtered_retest"]["seven_session_exit_multi_position_audit"]={
      "candidate_signals":len(filtered_candidates),
      "holding_sessions_after_entry":7,
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "capacities":seven_session_portfolio}

    # Cost-matched 10-session control and 7-session market-breadth portfolio
    # tests. Filters are applied to the full candidate stream before slot
    # allocation, then top winners are removed and the portfolio re-simulated.
    ten_session_control=simulate_multi_position_portfolio(
        filtered_candidates,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=10)
    results["05_filtered_retest"]["ten_session_cost_matched_multi_position_audit"]={
      "candidate_signals":len(filtered_candidates),"holding_sessions_after_entry":10,
      "max_positions":3,"one_way_cost_pct":0.30,"stop_loss_pct":8,
      "portfolio":ten_session_control}

    breadth_seven_audits={}
    for threshold in (0.55,0.60):
        chosen=[x for x in filtered_candidates
          if x.get("market_features",{}).get("breadth_ma60") is not None
          and x["market_features"]["breadth_ma60"]>=threshold]
        base=simulate_multi_position_portfolio(
            chosen,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=7)
        oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
        ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
        def breadth_rerun_without_top(n):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:n]}
            remaining=[x for x in chosen
              if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun=simulate_multi_position_portfolio(
                remaining,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=7)
            return {"period_audit":rerun["period_audit"],
                    "completed_trades":rerun["completed_trades"],
                    "trade_profit_factor":rerun["trade_profit_factor"]}
        breadth_seven_audits[f"breadth_ma60_at_least_{int(threshold*100)}pct"]={
          "candidate_signals":len(chosen),"base":base,
          "oos_excluding_top3_resimulation":breadth_rerun_without_top(3),
          "oos_excluding_top5_resimulation":breadth_rerun_without_top(5)}
    results["05_filtered_retest"]["seven_session_breadth_multi_position_audit"]={
      "holding_sessions_after_entry":7,"max_positions":3,
      "one_way_cost_pct":0.30,"stop_loss_pct":8,"gates":breadth_seven_audits}

    # Batch research matrix: one-factor sweeps and predeclared interactions.
    # All cells use the same 3-slot portfolio, 0.30% one-way cost and 8% stop.
    # Top-winner exclusions are candidate-level re-simulations, not trade deletion.
    def compact_portfolio_grid(chosen, holding):
        base=simulate_multi_position_portfolio(
            chosen,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=holding)
        oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
        ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
        def rerun_without(n):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:n]}
            remaining=[x for x in chosen
              if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun=simulate_multi_position_portfolio(
                remaining,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=holding)
            return {"period_audit":rerun["period_audit"],
              "completed_trades":rerun["completed_trades"],
              "trade_profit_factor":rerun["trade_profit_factor"],
              "portfolio_cagr_pct":rerun["portfolio_cagr_pct"],
              "portfolio_max_drawdown_pct":rerun["portfolio_max_drawdown_pct"]}
        return {"candidate_signals":len(chosen),"holding_sessions":holding,
          "completed_trades":base["completed_trades"],
          "trade_profit_factor":base["trade_profit_factor"],
          "portfolio_cagr_pct":base["portfolio_cagr_pct"],
          "portfolio_max_drawdown_pct":base["portfolio_max_drawdown_pct"],
          "period_audit":base["period_audit"],
          "oos_excluding_top3":rerun_without(3),
          "oos_excluding_top5":rerun_without(5)}

    batch_matrix={}
    # Holding period sweep on the unfiltered candidate stream.
    for holding in (5,7,10,15,20):
        batch_matrix[f"holding_{holding}_sessions"]=compact_portfolio_grid(
            filtered_candidates,holding)
    # Market breadth level sweep; no threshold is presumed optimal.
    for threshold in (0.45,0.50,0.55,0.60,0.65):
        chosen=[x for x in filtered_candidates
          if x.get("market_features",{}).get("breadth_ma60") is not None
          and x["market_features"]["breadth_ma60"]>=threshold]
        batch_matrix[f"breadth60_{int(threshold*100)}_holding7"]=compact_portfolio_grid(chosen,7)
    # Stock-level retest quality sweeps.
    for depth in (1.0,1.5,2.0,2.5):
        chosen=[x for x in filtered_candidates
          if x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=depth]
        batch_matrix[f"pullback_depth_le_{depth}_holding7"]=compact_portfolio_grid(chosen,7)
    for volume_ratio in (0.60,0.70,0.80,0.90):
        chosen=[x for x in filtered_candidates
          if x.get("pullback_amount_ratio") is not None
          and x["pullback_amount_ratio"]<=volume_ratio]
        batch_matrix[f"pullback_amount_ratio_le_{volume_ratio}_holding7"]=compact_portfolio_grid(chosen,7)
    # Joint breadth x pullback-depth x contraction matrix.
    for breadth in (0.50,0.55,0.60):
      for depth in (1.5,2.0,2.5):
        for volume_ratio in (0.70,0.80,0.90):
          chosen=[x for x in filtered_candidates
            if x.get("pullback_depth_pct") is not None
            and x.get("pullback_amount_ratio") is not None
            and x.get("market_features",{}).get("breadth_ma60") is not None
            and x["pullback_depth_pct"]<=depth
            and x["pullback_amount_ratio"]<=volume_ratio
            and x["market_features"]["breadth_ma60"]>=breadth]
          key=f"joint_b{int(breadth*100)}_d{depth}_v{volume_ratio}"
          batch_matrix[key]=compact_portfolio_grid(chosen,7)
    results["05_filtered_retest"]["batch_parameter_matrix"]={
      "matrix_cells":len(batch_matrix),"max_positions":3,
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "selection_note":"Exploratory grid; compare predeclared periods and top-winner exclusions; do not select by OOS alone.",
      "results":batch_matrix}

    # Independent capacity x breadth x holding-period grid. This isolates
    # whether a market participation gate remains useful with a realistic
    # single-slot portfolio, rather than relying on overlapping 3-slot trades.
    breadth_capacity_matrix={}
    for capacity in (1,3):
      for threshold in (0.45,0.50,0.55,0.60,0.65):
        chosen=[x for x in filtered_candidates
          if x.get("market_features",{}).get("breadth_ma60") is not None
          and x["market_features"]["breadth_ma60"]>=threshold]
        for holding in (5,7,10,15,20):
          base=simulate_multi_position_portfolio(
            chosen,capacity,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=holding)
          oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
          ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
          exclusions={}
          for top_n in (3,5):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:top_n]}
            kept=[x for x in chosen
              if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun=simulate_multi_position_portfolio(
              kept,capacity,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=holding)
            exclusions[f"top{top_n}"]= {
              "period_audit":rerun["period_audit"],
              "completed_trades":rerun["completed_trades"],
              "trade_profit_factor":rerun["trade_profit_factor"],
              "portfolio_cagr_pct":rerun["portfolio_cagr_pct"],
              "portfolio_max_drawdown_pct":rerun["portfolio_max_drawdown_pct"]}
          cell={
            "candidate_signals":len(chosen),
            "base":{
              "completed_trades":base["completed_trades"],
              "trade_profit_factor":base["trade_profit_factor"],
              "portfolio_cagr_pct":base["portfolio_cagr_pct"],
              "portfolio_max_drawdown_pct":base["portfolio_max_drawdown_pct"],
              "period_audit":base["period_audit"]},
            "oos_excluding_top_winners":exclusions}
          # Preserve the actual OOS trades for the predeclared leading audit cell.
          # This makes the small-sample result inspectable by stock, date and exit reason.
          if capacity==1 and threshold==0.60 and holding==10:
            cell["oos_trade_details"]=[{
              "signal_date":t["signal_date"],"entry_date":t["entry_date"],
              "exit_date":t["exit_date"],"code":t["code"],
              "net_return_pct":round(t["net_return"]*100,2),
              "exit_reason":t["exit_reason"],
              "market_features":t.get("market_features",{}),
              "holding_calendar_days":t.get("holding_calendar_days")
            } for t in base["trades"] if t["entry_date"]>="2024-01-01"]
          breadth_capacity_matrix[f"capacity{capacity}_breadth{int(threshold*100)}_hold{holding}"]=cell
    results["05_filtered_retest"]["breadth_capacity_holding_matrix"]={
      "matrix_cells":len(breadth_capacity_matrix),
      "capacities":[1,3],"breadth_ma60_thresholds_pct":[45,50,55,60,65],
      "holding_sessions":[5,7,10,15,20],
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "selection_note":"Predeclared full grid; compare train/validation/OOS and top-winner re-simulations. No OOS-only optimization.",
      "results":breadth_capacity_matrix}

    # Independent portfolio audit for the 05 shallow-retest hypothesis.
    # The single-position sensitivity suggested <=1.5% pullback depth may
    # generalize across splits; now test capacity and exits on full candidate flow.
    five_candidates=candidates["05_filtered_retest"]
    five_quality_gates={
      "all_filtered_candidates":lambda x:True,
      "pullback_depth_le_1_5":lambda x:x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5,
      "pullback_depth_le_2_0":lambda x:x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=2.0,
      "pullback_amount_le_70pct":lambda x:x.get("pullback_amount_ratio") is not None and x["pullback_amount_ratio"]<=0.70,
      "trend_and_shallow_1_5":lambda x:x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5 and x.get("signal_close_vs_ma20") is not None and x.get("ma20_vs_ma60") is not None and x["signal_close_vs_ma20"]>0 and x["ma20_vs_ma60"]>0,
      "breadth55_and_shallow_1_5":lambda x:x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5 and x.get("market_features",{}).get("breadth_ma60",0)>=0.55,
    }
    five_quality_portfolios={}
    for gate_name,gate in five_quality_gates.items():
      chosen=[x for x in five_candidates if gate(x)]
      for holding in (7,10):
        for capacity in (1,2,3):
          base=simulate_multi_position_portfolio(chosen,capacity,one_way_cost=0.0030,
              stop_loss_pct=8,holding_sessions=holding)
          cell={"candidate_signals":len(chosen),"holding_sessions":holding,
                "max_positions":capacity,"base":{k:v for k,v in base.items() if k!="trades"}}
          if capacity==3:
            oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
            ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
            for n in (3,5):
              excluded={(t["signal_date"],t["code"]) for t in ranked[:n]}
              remaining=[x for x in chosen if (x["signal_date"].isoformat(),x["code"]) not in excluded]
              rerun=simulate_multi_position_portfolio(remaining,capacity,one_way_cost=0.0030,
                  stop_loss_pct=8,holding_sessions=holding)
              cell[f"oos_excluding_top{n}_resimulation"]={k:v for k,v in rerun.items() if k!="trades"}
          five_quality_portfolios[f"{gate_name}_hold{holding}_cap{capacity}"]=cell
    results["05_filtered_retest"]["quality_gate_multi_position_audit"]={
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "holding_sessions":[7,10],"capacities":[1,2,3],
      "gates":list(five_quality_gates.keys()),
      "results":five_quality_portfolios}

    # Independent strategy-06 batch: oversold reversal candidates are tested
    # as a full candidate stream, not as a post-hoc subset of completed trades.
    # All cells use 3 equal slots, 0.30% one-way cost and an 8% stop.
    six_candidates=candidates["06_oversold_reversal"]
    def compact_six_grid(chosen,holding):
        base=simulate_multi_position_portfolio(
            chosen,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=holding)
        oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
        ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
        def rerun_without(n):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:n]}
            remaining=[x for x in chosen
              if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun=simulate_multi_position_portfolio(
                remaining,3,one_way_cost=0.0030,stop_loss_pct=8,holding_sessions=holding)
            return {"period_audit":rerun["period_audit"],
              "completed_trades":rerun["completed_trades"],
              "trade_profit_factor":rerun["trade_profit_factor"],
              "portfolio_cagr_pct":rerun["portfolio_cagr_pct"],
              "portfolio_max_drawdown_pct":rerun["portfolio_max_drawdown_pct"]}
        return {"candidate_signals":len(chosen),"holding_sessions":holding,
          "completed_trades":base["completed_trades"],
          "trade_profit_factor":base["trade_profit_factor"],
          "portfolio_cagr_pct":base["portfolio_cagr_pct"],
          "portfolio_max_drawdown_pct":base["portfolio_max_drawdown_pct"],
          "period_audit":base["period_audit"],
          "oos_excluding_top3":rerun_without(3),
          "oos_excluding_top5":rerun_without(5)}
    six_matrix={}
    for holding in (5,7,10,15):
        six_matrix[f"holding_{holding}"]=compact_six_grid(six_candidates,holding)
    for threshold in (0.45,0.50,0.55,0.60,0.65):
        chosen=[x for x in six_candidates
          if x.get("market_features",{}).get("breadth_ma60") is not None
          and x["market_features"]["breadth_ma60"]>=threshold]
        six_matrix[f"breadth60_{int(threshold*100)}_holding7"]=compact_six_grid(chosen,7)
    for activity in (1.0,1.5,2.0,2.5):
        chosen=[x for x in six_candidates if x.get("activity_ratio",0)>=activity]
        six_matrix[f"activity_{activity}_holding7"]=compact_six_grid(chosen,7)
    for breadth in (0.45,0.55,0.65):
      for activity in (1.5,2.0,2.5):
        chosen=[x for x in six_candidates
          if x.get("activity_ratio",0)>=activity
          and x.get("market_features",{}).get("breadth_ma60") is not None
          and x["market_features"]["breadth_ma60"]>=breadth]
        six_matrix[f"joint_b{int(breadth*100)}_a{activity}"]=compact_six_grid(chosen,7)
    # Focused refinement around the activity-expansion signal. This is a
    # predeclared threshold x holding-period grid, not an OOS-only optimizer.
    activity_holding_refinement={}
    for activity in (2.0,2.2,2.4,2.6,2.8,3.0,3.5):
      chosen=[x for x in six_candidates if x.get("activity_ratio",0)>=activity]
      for holding in (7,10,15):
        activity_holding_refinement[f"activity_{activity}_holding{holding}"]=compact_six_grid(chosen,holding)
    results["06_oversold_reversal"]["activity_holding_refinement"]={
      "matrix_cells":len(activity_holding_refinement),"max_positions":3,
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "thresholds":[2.0,2.2,2.4,2.6,2.8,3.0,3.5],
      "holding_sessions":[7,10,15],
      "results":activity_holding_refinement}
    results["06_oversold_reversal"]["multi_position_parameter_matrix"]={
      "matrix_cells":len(six_matrix),"max_positions":3,
      "one_way_cost_pct":0.30,"stop_loss_pct":8,
      "selection_note":"Independent candidate-stream experiment; inspect train/validation/OOS and top-3/top-5 exclusions; do not choose by OOS alone.",
      "results":six_matrix}

    # Capacity/holding audit for both high-priority candidates. This fills the
    # gap between event statistics and deployable finite-slot portfolio tests.
    # Every cell replays the complete candidate stream at 0.30% one-way cost;
    # top-3/top-5 OOS winners are removed at candidate level and the portfolio
    # is rebuilt so later signals can occupy the released slots.
    def capacity_exit_robustness(chosen, strategy_label):
        audit={}
        for capacity in (1,3,5):
            for holding in (5,7,10,15):
                base=simulate_multi_position_portfolio(
                    chosen,capacity,one_way_cost=0.0030,
                    stop_loss_pct=8,holding_sessions=holding)
                oos=[t for t in base["trades"] if t["entry_date"]>="2024-01-01"]
                ranked=sorted(oos,key=lambda t:t["net_return"],reverse=True)
                exclusions={}
                for top_n in (3,5):
                    excluded={(t["signal_date"],t["code"]) for t in ranked[:top_n]}
                    kept=[x for x in chosen
                          if (x["signal_date"].isoformat(),x["code"]) not in excluded]
                    rerun=simulate_multi_position_portfolio(
                        kept,capacity,one_way_cost=0.0030,
                        stop_loss_pct=8,holding_sessions=holding)
                    exclusions[f"excluding_top{top_n}_oos_winners"]={
                        "period_audit":rerun["period_audit"],
                        "completed_trades":rerun["completed_trades"],
                        "trade_profit_factor":rerun["trade_profit_factor"],
                        "portfolio_cagr_pct":rerun["portfolio_cagr_pct"],
                        "portfolio_max_drawdown_pct":rerun["portfolio_max_drawdown_pct"]}
                audit[f"capacity_{capacity}_holding_{holding}"]={
                    "candidate_signals":len(chosen),
                    "completed_trades":base["completed_trades"],
                    "trade_profit_factor":base["trade_profit_factor"],
                    "portfolio_total_return_pct":base["portfolio_total_return_pct"],
                    "portfolio_cagr_pct":base["portfolio_cagr_pct"],
                    "portfolio_max_drawdown_pct":base["portfolio_max_drawdown_pct"],
                    "period_audit":base["period_audit"],
                    "oos_top_winner_resimulations":exclusions}
        return {
            "strategy":strategy_label,"max_positions":[1,3,5],
            "holding_sessions":[5,7,10,15],"one_way_cost_pct":0.30,
            "stop_loss_pct":8,"matrix_cells":len(audit),
            "selection_note":"No OOS-only selection. A candidate advances only if train, validation and OOS are coherent, the 1/3/5-slot portfolio is viable, and removing top 3/5 OOS winners does not destroy results.",
            "results":audit}

    results["06_oversold_reversal"]["capacity_exit_robustness_audit"]=(
        capacity_exit_robustness(six_candidates,"急跌反包"))
    results["08_long_base_breakout_retest_120"]["capacity_exit_robustness_audit"]=(
        capacity_exit_robustness(stream08,"120日蓄势突破回踩"))

    # Pre-declared interaction tests: combine shallow stock-level retests with
    # broad-market participation regimes. Each candidate set is independently
    # re-simulated at 0.30% one-way cost and an 8% stop; top-3/top-5 winners are
    # removed at candidate level and the portfolio is re-simulated.
    combined_retest_gates = {
      "breadth55_and_shallow_retest15": lambda x: x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5 and x.get("market_features",{}).get("breadth_ma60",0)>=0.55,
      "breadth50_advancers50_and_shallow_retest15": lambda x: x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5 and x.get("market_features",{}).get("breadth_ma60",0)>=0.50 and x.get("market_features",{}).get("advancers_5d",0)>=0.50,
      "improving_breadth45_and_shallow_retest15": lambda x: x.get("pullback_depth_pct") is not None and x["pullback_depth_pct"]<=1.5 and x.get("market_features",{}).get("breadth_ma60",0)>=0.45 and x.get("market_features",{}).get("breadth_ma20",0)>=x.get("market_features",{}).get("breadth_ma60",0)
    }
    combined_retest_audits={}
    for gate_name,gate in combined_retest_gates.items():
        chosen=[x for x in filtered_candidates if gate(x)]
        gate_trades,gate_open,gate_unresolved,gate_delisted=simulate_candidates(
            list(chosen),one_way_cost=0.0030,stop_loss_pct=8)
        gate_analysis=analyze_trades(gate_trades)
        gate_oos=[t for t in gate_trades if t["entry_date"]>="2024-01-01"]
        ranked=sorted(gate_oos,key=lambda t:t["net_return"],reverse=True)
        def combined_resim_without(top_n):
            excluded={(t["signal_date"],t["code"]) for t in ranked[:top_n]}
            kept=[x for x in chosen if (x["signal_date"].isoformat(),x["code"]) not in excluded]
            rerun,_,_,_=simulate_candidates(list(kept),one_way_cost=0.0030,stop_loss_pct=8)
            return analyze_trades(rerun)["metrics"]["out_of_sample_2024_plus"]
        combined_retest_audits[gate_name]={
          "candidate_signals":len(chosen),"trade_count":len(gate_trades),
          "metrics":gate_analysis["metrics"],"by_entry_year":gate_analysis["by_entry_year"],
          "oos_excluding_top3_re_simulated":combined_resim_without(3),
          "oos_excluding_top5_re_simulated":combined_resim_without(5),
          "open_positions_at_dataset_end":gate_open,
          "unresolved_position":gate_unresolved,"delisted_proxy_count":gate_delisted}
    results["05_filtered_retest"]["combined_market_stock_retest_sensitivity"]=combined_retest_audits

    # Exit-risk sensitivity for the strongest pre-declared breadth regime.
    # Same candidate stream and one-position rules; vary only the stop distance.
    selected=[x for x in filtered_candidates
              if x.get("market_features",{}).get("breadth_ma60",0)>=0.55]
    stop_sensitivity={}
    for stop_pct in (6,8,10,12):
        stop_trades,stop_open,stop_unresolved,stop_delisted=simulate_candidates(
            list(selected),stop_loss_pct=stop_pct)
        stop_analysis=analyze_trades(stop_trades)
        oos_stop=[t for t in stop_trades if t["entry_date"]>="2024-01-01"]
        ranked_stop=sorted(oos_stop,key=lambda t:t["net_return"],reverse=True)
        top3_stop={(t["signal_date"],t["code"]) for t in ranked_stop[:3]}
        remaining=[x for x in selected
                   if (x["signal_date"].isoformat(),x["code"]) not in top3_stop]
        no_top3,_,_,_=simulate_candidates(list(remaining),stop_loss_pct=stop_pct)
        stop_sensitivity[f"stop_{stop_pct}pct"]={
          "metrics":stop_analysis["metrics"],
          "by_entry_year":stop_analysis["by_entry_year"],
          "oos_without_top3_re_simulated":analyze_trades(no_top3)["metrics"]["out_of_sample_2024_plus"],
          "open_positions_at_dataset_end":stop_open,
          "unresolved_position":stop_unresolved,
          "delisted_proxy_count":stop_delisted}
    results["05_filtered_retest"]["stop_loss_sensitivity_breadth_ma60_55pct"]=stop_sensitivity

    # Joint robustness matrix: vary stop distance and transaction costs together.
    # Every cell independently re-simulates the same breadth-filtered candidate stream.
    joint_sensitivity={}
    for fee in (0.0015,0.0020,0.0030):
        fee_key=f"one_way_{fee*100:.2f}pct"
        joint_sensitivity[fee_key]={}
        for stop_pct in (6,8,10,12):
            joint_trades,joint_open,joint_unresolved,joint_delisted=simulate_candidates(
                list(selected),one_way_cost=fee,stop_loss_pct=stop_pct)
            joint_analysis=analyze_trades(joint_trades)
            joint_sensitivity[fee_key][f"stop_{stop_pct}pct"]={
                "metrics":joint_analysis["metrics"],
                "open_positions_at_dataset_end":joint_open,
                "unresolved_position":joint_unresolved,
                "delisted_proxy_count":joint_delisted}
    results["05_filtered_retest"]["joint_cost_stop_sensitivity_breadth_ma60_55pct"]=joint_sensitivity

    # Breadth threshold sweep: determine whether the 55% gate is robust or
    # merely a narrow threshold selected from this dataset. Re-simulate signals.
    breadth_threshold_sweep={}
    for threshold in (0.45,0.50,0.55,0.60,0.65):
        threshold_selected=[x for x in filtered_candidates
          if x.get("market_features",{}).get("breadth_ma60") is not None
          and x["market_features"]["breadth_ma60"]>=threshold]
        threshold_trades,threshold_open,threshold_unresolved,threshold_delisted=simulate_candidates(
          list(threshold_selected),one_way_cost=0.0030,stop_loss_pct=8)
        threshold_analysis=analyze_trades(threshold_trades)
        oos_threshold=[t for t in threshold_trades if t["entry_date"]>="2024-01-01"]
        ranked_threshold=sorted(oos_threshold,key=lambda t:t["net_return"],reverse=True)
        excluded={(t["signal_date"],t["code"]) for t in ranked_threshold[:3]}
        kept=[x for x in threshold_selected
          if (x["signal_date"].isoformat(),x["code"]) not in excluded]
        no_top3,_,_,_=simulate_candidates(list(kept),one_way_cost=0.0030,stop_loss_pct=8)
        breadth_threshold_sweep[f"breadth_ma60_at_least_{int(threshold*100)}pct"]={
          "threshold_pct":int(threshold*100),"candidate_signals":len(threshold_selected),
          "trade_count":len(threshold_trades),"metrics":threshold_analysis["metrics"],
          "by_entry_year":threshold_analysis["by_entry_year"],
          "oos_excluding_top3_re_simulated":analyze_trades(no_top3)["metrics"]["out_of_sample_2024_plus"],
          "open_positions_at_dataset_end":threshold_open,
          "unresolved_position":threshold_unresolved,"delisted_proxy_count":threshold_delisted}
    results["05_filtered_retest"]["breadth_threshold_sensitivity"]=breadth_threshold_sweep

    # Pre-declared conjunctive regime checks: breadth trend must be confirmed
    # by recent participation. These are robustness tests, not threshold tuning.
    participation_gates = {
      "breadth55_and_advancers5d50": lambda f: f.get("breadth_ma60",0)>=0.55 and f.get("advancers_5d",0)>=0.50,
      "breadth55_and_advancers5d55": lambda f: f.get("breadth_ma60",0)>=0.55 and f.get("advancers_5d",0)>=0.55,
      "breadth55_and_advancers5d60": lambda f: f.get("breadth_ma60",0)>=0.55 and f.get("advancers_5d",0)>=0.60,
      "breadth20_55_and_breadth60_55": lambda f: f.get("breadth_ma20",0)>=0.55 and f.get("breadth_ma60",0)>=0.55,
      # New predeclared regime hypotheses: improving breadth, not just a high level.
      "breadth60_45_and_breadth20_above_breadth60": lambda f: f.get("breadth_ma60",0)>=0.45 and f.get("breadth_ma20",0)>=f.get("breadth_ma60",0),
      "breadth60_50_and_breadth20_leads_by5": lambda f: f.get("breadth_ma60",0)>=0.50 and f.get("breadth_ma20",0)>=f.get("breadth_ma60",0)+0.05,
      "breadth60_45_and_improving_plus_advancers50": lambda f: f.get("breadth_ma60",0)>=0.45 and f.get("breadth_ma20",0)>=f.get("breadth_ma60",0) and f.get("advancers_5d",0)>=0.50
    }
    participation_sensitivity={}
    for gate_name,gate in participation_gates.items():
        chosen=[x for x in filtered_candidates if gate(x.get("market_features",{}))]
        gate_trades,gate_open,gate_unresolved,gate_delisted=simulate_candidates(
          list(chosen),one_way_cost=0.0030,stop_loss_pct=8)
        gate_analysis=analyze_trades(gate_trades)
        gate_oos=[t for t in gate_trades if t["entry_date"]>="2024-01-01"]
        gate_ranked=sorted(gate_oos,key=lambda t:t["net_return"],reverse=True)
        gate_excluded={(t["signal_date"],t["code"]) for t in gate_ranked[:3]}
        gate_kept=[x for x in chosen
          if (x["signal_date"].isoformat(),x["code"]) not in gate_excluded]
        gate_no_top3,_,_,_=simulate_candidates(list(gate_kept),one_way_cost=0.0030,stop_loss_pct=8)
        participation_sensitivity[gate_name]={
          "candidate_signals":len(chosen),"trade_count":len(gate_trades),
          "metrics":gate_analysis["metrics"],"by_entry_year":gate_analysis["by_entry_year"],
          "oos_excluding_top3_re_simulated":analyze_trades(gate_no_top3)["metrics"]["out_of_sample_2024_plus"],
          "open_positions_at_dataset_end":gate_open,
          "unresolved_position":gate_unresolved,"delisted_proxy_count":gate_delisted}
    results["05_filtered_retest"]["participation_confirmation_sensitivity"]=participation_sensitivity
    return results,len(calendar_dates),market_stats

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--factors",default="merged-dataset/adjust_factors_all.csv.gz")
    p.add_argument("--securities",default="merged-dataset/securities.csv")
    p.add_argument("--output",default="backtest-output/backtest-summary.json")
    a=p.parse_args(); source=Path(a.input); factor_source=Path(a.factors); security_source=Path(a.securities)
    if not source.exists(): raise SystemExit(f"Missing daily history: {source}")
    if not factor_source.exists(): raise SystemExit(f"Missing adjustment factors: {factor_source}")
    security_meta={}
    if security_source.exists():
        with open(security_source,newline="",encoding="utf-8-sig") as sf:
            for row in csv.DictReader(sf):
                if row.get("code"):
                    security_meta[row["code"]]={"status":row.get("status"),
                        "outDate":row.get("outDate"),"code_name":row.get("code_name")}
    con=load_bars(source,factor_source)
    try:
        strategy_results,calendar_sessions,market_stats=run(con,security_meta)
        primary=strategy_results["01_box_contraction"]
        stats=primary["metrics"]; trades=primary["trades"]
        open_positions=primary["open_positions_at_dataset_end"]
        unresolved_position=primary["unresolved_position"]
        boundary_crossing=primary["boundary_crossing_trades_excluded_from_train_validation"]
        by_year=primary["by_entry_year"]
        counts=con.execute("SELECT COUNT(DISTINCT code),COUNT(*),MIN(d),MAX(d) FROM bars").fetchone()
        factor_coverage=con.execute("SELECT COUNT(*) FROM bars WHERE has_factor_record").fetchone()[0]
        pct_audit=con.execute("""
          SELECT MIN(pct),MAX(pct),quantile_cont(ABS(pct),0.99),
            SUM(CASE WHEN ABS(pct)>=4.5 THEN 1 ELSE 0 END),
            SUM(CASE WHEN ABS(pct)>=4.5 AND ABS(h-l)<=GREATEST(1e-8,ABS(o)*1e-7) THEN 1 ELSE 0 END)
          FROM bars WHERE pct IS NOT NULL
        """).fetchone()
    finally: con.close()
    summary={"schema_version":3,"generated_at_utc":datetime.now(timezone.utc).isoformat(),
      "dataset":{"source":"BaoStock historical artifact run 48123450347","securities":counts[0],
        "daily_rows":counts[1],"security_master_rows":len(security_meta),
        "exchange_calendar_sessions":calendar_sessions,"market_breadth":market_stats,
        "first_date":str(counts[2]),"last_date":str(counts[3]),"bse_included":False,
        "rows_with_factor_record":factor_coverage,"rows_using_1x_default":counts[1]-factor_coverage,
        "pct_change_audit":{"min_pct":pct_audit[0],"max_pct":pct_audit[1],
          "abs_pct_99th_percentile":pct_audit[2],"rows_abs_pct_ge_4_5":pct_audit[3],
          "one_price_limit_proxy_rows":pct_audit[4]}},
      "price_adjustment":{"field":"backAdjustFactor","method":"latest factor event date <= daily bar date; bars before the first recorded event use 1.0 to prevent future-factor leakage"},
      "strategy":{"name":"20日箱体收敛放量突破（逐日后复权）","box_sessions":20,"max_box_width_pct":20,
        "contraction_sessions":10,"max_contraction_ratio":0.70,"min_activity_ratio":1.5,
        "activity_metric":"daily traded amount (BaoStock amount), not raw share volume",
        "breakout":"adjusted close above prior 20-session adjusted high","entry":"next trading session adjusted open",
        "holding_sessions":10,"holding_clock":"10 full exchange sessions after entry; entry date is day 0; suspended and locked-limit sessions count",
        "limit_lock_heuristic":"one-price bar with absolute pctChg >=4.5%; conservative proxy, not exact historical regime",
        "stop_loss_pct":8,"cost_model_one_way_pct":0.15,
        "portfolio":"one position at a time; same-day candidates ranked by traded-amount ratio then breakout margin"},
      "strategy_definitions":{
        "01_box_contraction":"20日箱体宽度<=20%，最近10日波幅收敛到箱体宽度70%以内，收盘突破前20日高点，成交额>=20日均额1.5倍。",
        "02_trend_breakout":"收盘突破前55个可交易日最高价，MA20>MA60且收盘高于MA20，成交额>=20日均额1.5倍。",
        "03_pullback_reclaim":"此前10个可交易日内出现20日新高；此前5日低点回到MA20的90%-105%，5日均额<=20日均额85%；当日收盘重新站上前一日高点及MA20，且成交额>=20日均额1.2倍、收盘不高于MA20的108%。",
        "04_breadth_filtered_box":"策略01全部条件不变，额外要求全市场非ST、正常交易股票中，收盘高于各自MA60的比例，最近5个市场交易日平均>=55%。",
        "05_breakout_retest":"此前20日高点放量收盘突破且成交额>=前20日均额1.5倍；3-10个可交易日后，回踩最低价触及突破位的98%-103%，回踩期间最低收盘不低于突破位97%，回踩均额<=当前前20日均额85%；当日收盘重新站上突破位及前一日高点、不高于突破位108%，成交额>=前20日均额1.2倍，次日入场。",
        "05_filtered_retest":"在05原始信号全部条件上，信号确认日突破幅度<=5%，成交额/前20日均额在1.2-2.5之间；在生成候选信号时应用过滤条件，并对过滤后的全部候选独立重跑单仓模拟。",
        "06_oversold_reversal":"过去5个可交易日收盘跌幅<=12%；信号日收盘高于前一交易日最高价且收阳线，成交额不低于前20日均额；次日开盘入场。",
        "06_oversold_reversal_breadth_below40_not_rising":"在06信号上增加5日平滑全市场MA60上方股票比例低于40%，且该比例较5个交易日前不升高；次日开盘入场。",
        "07_false_break_reclaim_120/180/250":"此前120/180/250个可交易日形成宽度<=45%的蓄势区（不含最近20日）；最近5日内最低价短暂跌破箱底1.5%-6%，信号日首次收盘收复箱底1%；MA20不低于MA60的94%，收盘不低于MA20的98%，且仍低于箱顶3%以上；成交额为前20日均额0.8-2.5倍。仅为可观察价格行为，不推断操盘意图。"
      },
      "metrics":stats,"strategy_results":{k:{"name":v["name"],"metrics":v["metrics"],
        "trade_count":v["trade_count"],"open_positions_at_dataset_end":v["open_positions_at_dataset_end"],
        "unresolved_position":v["unresolved_position"],"delisted_proxy_count":v["delisted_proxy_count"],
        "delisting_writeoff_sensitivity":v["delisting_writeoff_sensitivity"],
        "market_breadth_regimes":v["market_breadth_regimes"],
        "market_breadth_by_period":v.get("market_breadth_by_period",{}),
        "by_entry_year":v.get("by_entry_year",{}),
        "oos_concentration_audit":v.get("oos_concentration_audit"),
        "breadth_filter_experiments":v.get("breadth_filter_experiments"),
        "stop_loss_sensitivity_breadth_ma60_55pct":v.get("stop_loss_sensitivity_breadth_ma60_55pct"),
        "joint_cost_stop_sensitivity_breadth_ma60_55pct":v.get("joint_cost_stop_sensitivity_breadth_ma60_55pct"),
        "breadth_threshold_sensitivity":v.get("breadth_threshold_sensitivity"),
        "participation_confirmation_sensitivity":v.get("participation_confirmation_sensitivity"),
        "stock_level_retest_quality_sensitivity":v.get("stock_level_retest_quality_sensitivity"),
        "trend_aligned_multi_position_audit":v.get("trend_aligned_multi_position_audit"),
        "seven_session_exit_multi_position_audit":v.get("seven_session_exit_multi_position_audit"),
        "ten_session_cost_matched_multi_position_audit":v.get("ten_session_cost_matched_multi_position_audit"),
        "seven_session_breadth_multi_position_audit":v.get("seven_session_breadth_multi_position_audit"),
        "batch_parameter_matrix":v.get("batch_parameter_matrix"),
        "breadth_capacity_holding_matrix":v.get("breadth_capacity_holding_matrix"),
        "quality_gate_multi_position_audit":v.get("quality_gate_multi_position_audit"),
        "multi_position_parameter_matrix":v.get("multi_position_parameter_matrix"),
        "capacity_exit_robustness_audit":v.get("capacity_exit_robustness_audit"),
        "activity_holding_refinement":v.get("activity_holding_refinement"),
        "combined_market_stock_retest_sensitivity":v.get("combined_market_stock_retest_sensitivity"),
        "multi_position_portfolio_audit":v.get("multi_position_portfolio_audit"),
        "strict_cost_audit":v.get("strict_cost_audit"),
        "strict_cost_exit_matrix":v.get("strict_cost_exit_matrix"),
        "stop_holding_matrix":v.get("stop_holding_matrix"),
        "boundary_crossing_trades_excluded_from_train_validation":v["boundary_crossing_trades_excluded_from_train_validation"]}
        for k,v in strategy_results.items()},
      "strategy_trade_details":{k:v["trades"] for k,v in strategy_results.items()},
      "open_positions_at_dataset_end":open_positions,"unresolved_position":unresolved_position,
      "unresolved_positions_by_strategy":{k:v["unresolved_position"] for k,v in strategy_results.items()},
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
        "BaoStock-confirmed delisted positions with no tradable resumption are liquidated at the last observed close on outDate as a proxy; a separate full-write-off sensitivity is reported because actual delisting settlement and sellability are unavailable.",
        "Strategies 02-05 are fixed exploratory hypotheses tested with the same execution/cost model. Market regime features use the available BaoStock non-ST trading universe, are calculated at each signal-day close, and are smoothed over the trailing five exchange sessions; BSE and incomplete historical security coverage can affect the breadth denominator.",
        "Strategy 06 still requires point-in-time historical limit-up rules; strategy 07 requires point-in-time sector/industry membership history.",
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
    print(json.dumps({"dataset":summary["dataset"],"strategy_results":summary["strategy_results"],
      "open_positions_at_dataset_end":summary["open_positions_at_dataset_end"],
      "boundary_crossing_trades_excluded_from_train_validation":summary["boundary_crossing_trades_excluded_from_train_validation"]},
      ensure_ascii=False,indent=2))
if __name__=="__main__": main()
