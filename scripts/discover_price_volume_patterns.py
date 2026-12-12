#!/usr/bin/env python3
"""Point-in-time A-share price/volume event discovery; not a portfolio backtest."""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
from statistics import median

COST = 0.0015
PERIODS = ("train_1990_2020", "validation_2021_2023", "out_of_sample_2024_plus")
HORIZONS = (5, 10, 20)
SIGNALS = {
    "trend_pullback_reclaim": "MA20>MA60; 5-session pullback; close reclaims prior high with amount expansion",
    "oversold_reversal": "5-session loss <=12%; bullish close above prior high with normal-or-higher amount",
    "momentum_continuation": "20-session gain >=15%; MA20>MA60; close>MA20; amount ratio 1.0-2.5",
    "contraction_breakout": "Prior 20-session range <=25%; 10-session range contracts <=65%; close breaks prior high on >=1.5x amount",
    "volume_climax_strength": "Daily gain >=6%; amount >=2x prior 20-session average; close in upper quartile of range",
    "55_session_trend_breakout": "Close breaks prior 55-session high; MA20>MA60; positive 60-session momentum",
    "120_session_base_breakout": "120-session base width <=45%; close breaks the base high with MA20>MA60 and controlled amount expansion",
    "volatility_squeeze_breakout": "20-session range <=30%; 10-session range contracts <=55% of it; breakout with trend and amount confirmation",
    "high_tight_flag_breakout": "60-session gain >=30%; tight 20-session consolidation; breakout with trend and amount confirmation",
    "breadth_confirmed_leader": "Market breadth >=55%; stock 20-session gain >=10%; new 20-session high with trend and amount confirmation",
    "120_base_contraction_breakout": "120-session base width <=35%; last 20-session range <=18%; last 10-session range contracts <=70% of 20-session range; breakout above base high with trend and controlled amount expansion",
    "volatility_squeeze_breadth_confirmed": "20-session volatility squeeze breakout with MA20>MA60, controlled amount expansion, and 5-day market breadth >=55%",
    "contraction_breakout_breadth_rising": "20-session contraction breakout with >=55% market breadth and improving 5-day breadth trend",
}

def _core_stats(events):
    if not events:
        return {"events":0,"win_rate_pct":None,"profit_factor":None,"mean_net_return_pct":None,
                "median_net_return_pct":None,"p10_net_return_pct":None,"p90_net_return_pct":None}
    rs=sorted(float(x["net_return"]) for x in events)
    wins=sum(x for x in rs if x>0); losses=-sum(x for x in rs if x<0)
    def pct(x): return round(x*100,3)
    def q(v):
        pos=(len(rs)-1)*v; lo=math.floor(pos); hi=math.ceil(pos)
        return rs[lo] if lo==hi else rs[lo]*(hi-pos)+rs[hi]*(pos-lo)
    return {"events":len(rs),"win_rate_pct":round(sum(x>0 for x in rs)/len(rs)*100,2),
        "profit_factor":round(wins/losses,3) if losses else ("inf" if wins else None),
        "mean_net_return_pct":pct(sum(rs)/len(rs)),"median_net_return_pct":pct(median(rs)),
        "p10_net_return_pct":pct(q(.10)),"p90_net_return_pct":pct(q(.90))}

def summarize(events):
    if not events:
        empty=_core_stats([])
        return {**empty,"mean_mae_pct":None,"mean_mfe_pct":None,"unique_signal_dates":0,
                "max_one_day_event_share_pct":None,"top_5_days_event_share_pct":None,
                "top_signal_dates":[],"excluding_top_1_signal_date":empty,
                "excluding_top_2_signal_dates":empty,"excluding_top_5_signal_dates":empty,
                "excluding_2024":empty}
    core=_core_stats(events)
    def pct(x): return round(x*100,3)
    daily={}
    for e in events: daily.setdefault(e["signal_date"],[]).append(float(e["net_return"]))
    ranked=sorted(daily.items(),key=lambda x:(-len(x[1]),x[0]))
    top5=sum(len(v) for _,v in ranked[:5])
    top_dates=[{"date":day,"events":len(vals),
        "mean_net_return_pct":pct(sum(vals)/len(vals)),
        "win_rate_pct":round(sum(v>0 for v in vals)/len(vals)*100,2)}
        for day,vals in ranked[:5]]
    def excluding_top(n):
        excluded={day for day,_ in ranked[:n]}
        return _core_stats([e for e in events if e["signal_date"] not in excluded])
    return {**core,
        "mean_mae_pct":pct(sum(float(x["mae"]) for x in events)/len(events)),
        "mean_mfe_pct":pct(sum(float(x["mfe"]) for x in events)/len(events)),
        "unique_signal_dates":len(daily),
        "max_one_day_event_share_pct":round(max(map(len,daily.values()))/len(events)*100,2),
        "top_5_days_event_share_pct":round(top5/len(events)*100,2),
        "top_signal_dates":top_dates,
        "excluding_top_1_signal_date":excluding_top(1),
        "excluding_top_2_signal_dates":excluding_top(2),
        "excluding_top_5_signal_dates":excluding_top(5),
        "excluding_2024":_core_stats([e for e in events if not e["signal_date"].startswith("2024")])}

def period_for(e):
    s,x=e["signal_date"],e["exit_date"]
    if s<"2021-01-01" and x<"2021-01-01": return "train_1990_2020"
    if "2021-01-01"<=s<"2024-01-01" and x<"2024-01-01": return "validation_2021_2023"
    if s>="2024-01-01": return "out_of_sample_2024_plus"
    return None

def non_overlapping(events,horizon):
    chosen=[]; next_rn={}
    for e in sorted(events,key=lambda x:(x["code"],x["rn"],x["signal_date"])):
        code,rn=e["code"],int(e["rn"])
        if rn<next_rn.get(code,-1): continue
        chosen.append(e); next_rn[code]=rn+horizon
    return chosen

def build_report(events,dataset):
    report={"schema_version":5,"study":"A-share point-in-time price/volume event discovery",
      "dataset":dataset,"cost_model":{"one_way_pct":COST*100,"round_trip_approx_pct":0.30},
      "execution":{"signal":"signal-date close","entry":"next eligible stock-session open",
        "exit":"close after 5/10/20 eligible stock sessions","universe":"tradestatus=1, non-ST rows",
        "overlap":"raw events and per-stock non-overlap cooldown samples both reported","not_a_portfolio":True},
      "signals":SIGNALS,"results":{}}
    for signal in SIGNALS:
        report["results"][signal]={"description":SIGNALS[signal],"horizons":{}}
        for h in HORIZONS:
            subset=[e for e in events if e["signal"]==signal and e["horizon"]==h]
            samples={"all_events":subset,"non_overlapping_per_stock":non_overlapping(subset,h)}
            groups={}
            for label,sample in samples.items():
                groups[label]={"all":summarize(sample)}
                for p in PERIODS: groups[label][p]=summarize([e for e in sample if e["period"]==p])
                groups[label]["by_year"]={y:summarize([e for e in sample if e["signal_date"].startswith(y) and e["exit_date"].startswith(y)])
                    for y in sorted({e["signal_date"][:4] for e in sample})}
                regimes=("below_40pct","40_to_55pct","55pct_and_above","missing")
                groups[label]["market_breadth"]={}
                for regime in regimes:
                    groups[label]["market_breadth"][regime]=summarize([e for e in sample if e["breadth_regime"]==regime])
                groups[label]["market_breadth_by_period"]={}
                for period in PERIODS:
                    period_events=[e for e in sample if e["period"]==period]
                    groups[label]["market_breadth_by_period"][period]={regime:summarize([e for e in period_events if e["breadth_regime"]==regime]) for regime in regimes}
                if signal=="oversold_reversal":
                    groups[label]["market_breadth_by_period"]={}
                    groups[label]["market_breadth_state_by_period"]={}
                    groups[label]["market_breadth_state_by_year"]={}
                    states=("below_40_rising","below_40_not_rising","40_to_55_rising","40_to_55_not_rising","above_55_rising","above_55_not_rising","missing")
                    for period in PERIODS:
                        period_events=[e for e in sample if e["period"]==period]
                        groups[label]["market_breadth_by_period"][period]={regime:summarize([e for e in period_events if e["breadth_regime"]==regime]) for regime in regimes}
                        groups[label]["market_breadth_state_by_period"][period]={state:summarize([e for e in period_events if e["breadth_state"]==state]) for state in states}
                    for year in ("2021","2022","2023","2024","2025","2026"):
                        year_events=[e for e in sample if e["signal_date"].startswith(year) and e["exit_date"].startswith(year)]
                        groups[label]["market_breadth_state_by_year"][year]={state:summarize([e for e in year_events if e["breadth_state"]==state]) for state in states}
            report["results"][signal]["horizons"][str(h)]=groups
    report["limitations"]=[
      "Event-level statistics are not a capital-constrained portfolio backtest and do not prove deployable profitability.",
      "Holding horizons count eligible stock sessions, not exchange calendar sessions; suspensions extend calendar time.",
      "Fixed 0.15% one-way cost is a proxy; historical fees, taxes, spread, market impact and capacity are not reconstructed.",
      "One-price entry bars with abs(pctChg)>=4.5% are excluded as a conservative limit-lock proxy; historical board/ST limits and queue depth are unavailable.",
      "Daily OHLC cannot model intraday execution, auction fills, order-book liquidity or exact stop execution.",
      "BaoStock universe and historical ST/delisting coverage are incomplete; survivorship and coverage bias remain possible.",
      "This screen uses price/amount only; news, policy, macro, fundamentals, valuation, ownership, flows and point-in-time sector membership are not joined.",
      "Any later parameter selection requires a fresh untouched holdout and walk-forward validation."]
    return report

def run(input_path,factor_path,output_path):
    import duckdb
    con=duckdb.connect()
    con.execute("SET threads=1"); con.execute("SET preserve_insertion_order=false")
    con.execute("SET memory_limit='5GB'"); con.execute("SET max_temp_directory_size='20GB'")
    con.execute("SET temp_directory='/tmp/duckdb-discovery-spill'")
    daily=str(input_path).replace("\\","/").replace("'","''")
    factors=str(factor_path).replace("\\","/").replace("'","''")
    con.execute(f"""CREATE VIEW raw_daily AS SELECT CAST(date AS DATE) d,code,
      TRY_CAST(open AS DOUBLE) ro,TRY_CAST(high AS DOUBLE) rh,TRY_CAST(low AS DOUBLE) rl,
      TRY_CAST(close AS DOUBLE) rc,TRY_CAST(amount AS DOUBLE) amount,
      TRY_CAST(pctChg AS DOUBLE) pct,CAST(isST AS VARCHAR) st,CAST(tradestatus AS VARCHAR) ts
      FROM read_csv('{daily}',header=true,all_varchar=true,ignore_errors=false)""")
    con.execute(f"""CREATE VIEW factors AS SELECT code,CAST(dividOperateDate AS DATE) fd,
      TRY_CAST(backAdjustFactor AS DOUBLE) factor FROM read_csv('{factors}',header=true,
      all_varchar=true,ignore_errors=false) WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0""")
    con.execute("""CREATE TABLE bars AS SELECT b.d,b.code,
      b.ro*COALESCE(f.factor,1.0) o,b.rh*COALESCE(f.factor,1.0) h,
      b.rl*COALESCE(f.factor,1.0) l,b.rc*COALESCE(f.factor,1.0) c,
      COALESCE(b.amount,0.0) activity,b.pct
      FROM raw_daily b ASOF LEFT JOIN factors f ON b.code=f.code AND b.d>=f.fd
      WHERE b.rc>0 AND b.ro>0 AND b.rh>0 AND b.rl>0 AND COALESCE(b.amount,0)>=0
        AND b.ts='1' AND COALESCE(b.st,'0') NOT IN ('1','true','True')""")
    con.execute("""CREATE TABLE feat AS SELECT *,
      ROW_NUMBER() OVER(PARTITION BY code ORDER BY d) rn,
      AVG(c) OVER w20 ma20,AVG(c) OVER w60 ma60,
      MAX(h) OVER prior20 prior_high20,MIN(l) OVER prior20 prior_low20,
      MAX(h) OVER prior10 high10,MIN(l) OVER prior10 low10,
      MAX(h) OVER prior55 prior_high55,
      MAX(h) OVER prior120 prior_high120,MIN(l) OVER prior120 prior_low120,
      AVG(activity) OVER prior20 avg_activity20,
      LAG(c,1) OVER stock_order prev_close,LAG(h,1) OVER stock_order prev_high1,
      LAG(c,5) OVER stock_order close_5ago,LAG(c,20) OVER stock_order close_20ago,
      LAG(c,60) OVER stock_order close_60ago,LAG(c,120) OVER stock_order close_120ago,
      LEAD(o,1) OVER stock_order entry_open,LEAD(h,1) OVER stock_order entry_high,
      LEAD(l,1) OVER stock_order entry_low,LEAD(pct,1) OVER stock_order entry_pct,
      LEAD(d,5) OVER stock_order exit_date5,LEAD(c,5) OVER stock_order exit_close5,
      LEAD(d,10) OVER stock_order exit_date10,LEAD(c,10) OVER stock_order exit_close10,
      LEAD(d,20) OVER stock_order exit_date20,LEAD(c,20) OVER stock_order exit_close20,
      MIN(l) OVER future5 min_low5,MAX(h) OVER future5 max_high5,
      MIN(l) OVER future10 min_low10,MAX(h) OVER future10 max_high10,
      MIN(l) OVER future20 min_low20,MAX(h) OVER future20 max_high20
      FROM bars
      WINDOW stock_order AS (PARTITION BY code ORDER BY d),
        w20 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),
        w60 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW),
        prior10 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING),
        prior20 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),
        prior55 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 55 PRECEDING AND 1 PRECEDING),
        prior120 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 120 PRECEDING AND 1 PRECEDING),
        future5 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 1 FOLLOWING AND 5 FOLLOWING),
        future10 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 1 FOLLOWING AND 10 FOLLOWING),
        future20 AS (PARTITION BY code ORDER BY d ROWS BETWEEN 1 FOLLOWING AND 20 FOLLOWING)""")
    con.execute("""CREATE TABLE breadth_raw AS SELECT d,AVG(CASE WHEN c>ma60 THEN 1.0 ELSE 0.0 END) breadth
      FROM feat WHERE rn>=60 GROUP BY d""")
    con.execute("""CREATE TABLE breadth AS WITH smoothed AS (
      SELECT d,AVG(breadth) OVER(ORDER BY d ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) breadth_5d
      FROM breadth_raw)
      SELECT d,breadth_5d breadth,
        breadth_5d-LAG(breadth_5d,5) OVER(ORDER BY d) breadth_change_5d
      FROM smoothed""")
    con.execute("""CREATE TABLE events AS WITH x AS (
      SELECT f.*,b.breadth,b.breadth_change_5d,(c/prev_close-1) ret1,(c/close_5ago-1) ret5,
        (c/close_20ago-1) ret20,(c/close_60ago-1) ret60,
        (c/close_120ago-1) ret120,
        (high10/low10-1) range10,(prior_high20/prior_low20-1) range20,
        (prior_high120/prior_low120-1) range120,
        activity/NULLIF(avg_activity20,0) amount_ratio
      FROM feat f LEFT JOIN breadth b USING(d))
      SELECT * FROM x WHERE rn>=61 AND entry_open>0 AND exit_close5>0 AND exit_close10>0 AND exit_close20>0
        AND exit_date5 IS NOT NULL AND exit_date10 IS NOT NULL AND exit_date20 IS NOT NULL
        AND NOT (ABS(entry_high-entry_low)<=GREATEST(1e-8,ABS(entry_open)*1e-7)
          AND ABS(COALESCE(entry_pct,0))>=4.5)""")
    query="""WITH signal_events AS (
      SELECT 'trend_pullback_reclaim' signal,code,d,rn FROM events
        WHERE ma20>ma60 AND c>ma20 AND ret5 BETWEEN -0.12 AND -0.02 AND c>prev_high1 AND amount_ratio>=1.2
      UNION ALL
      SELECT 'oversold_reversal',code,d,rn FROM events
        WHERE ret5<=-0.12 AND c>prev_high1 AND c>o AND amount_ratio>=1.0
      UNION ALL
      SELECT 'momentum_continuation',code,d,rn FROM events
        WHERE ret20>=0.15 AND c>ma20 AND ma20>ma60 AND amount_ratio BETWEEN 1.0 AND 2.5
      UNION ALL
      SELECT 'contraction_breakout',code,d,rn FROM events
        WHERE range20<=0.25 AND range10<=range20*0.65 AND c>prior_high20 AND amount_ratio>=1.5
      UNION ALL
      SELECT 'contraction_breakout_breadth_rising',code,d,rn FROM events
        WHERE range20<=0.25 AND range10<=range20*0.65 AND c>prior_high20 AND amount_ratio>=1.5
          AND breadth>=0.55 AND breadth_change_5d>0
      UNION ALL
      SELECT 'volume_climax_strength',code,d,rn FROM events
        WHERE ret1>=0.06 AND amount_ratio>=2.0 AND h>l AND c>=l+(h-l)*0.75
      UNION ALL
      SELECT '55_session_trend_breakout',code,d,rn FROM events
        WHERE c>prior_high55 AND ma20>ma60 AND ret60>0
      UNION ALL
      SELECT '120_session_base_breakout',code,d,rn FROM events
        WHERE rn>=121 AND range120<=0.45 AND c>prior_high120
          AND ma20>ma60 AND amount_ratio BETWEEN 1.3 AND 3.5
      UNION ALL
      SELECT '120_base_contraction_breakout',code,d,rn FROM events
        WHERE rn>=121 AND range120<=0.35 AND range20<=0.18
          AND range10<=range20*0.70 AND c>prior_high120
          AND ma20>ma60 AND amount_ratio BETWEEN 1.3 AND 3.5
      UNION ALL
      SELECT 'volatility_squeeze_breakout',code,d,rn FROM events
        WHERE range20<=0.30 AND range10<=range20*0.55 AND c>prior_high20
          AND ma20>ma60 AND amount_ratio BETWEEN 1.2 AND 3.5
      UNION ALL
      SELECT 'volatility_squeeze_breadth_confirmed',code,d,rn FROM events
        WHERE range20<=0.30 AND range10<=range20*0.55 AND c>prior_high20
          AND ma20>ma60 AND amount_ratio BETWEEN 1.2 AND 3.5 AND breadth>=0.55
      UNION ALL
      SELECT 'high_tight_flag_breakout',code,d,rn FROM events
        WHERE ret60>=0.30 AND range20<=0.25 AND c>prior_high20
          AND ma20>ma60 AND amount_ratio BETWEEN 1.2 AND 3.5
      UNION ALL
      SELECT 'breadth_confirmed_leader',code,d,rn FROM events
        WHERE breadth>=0.55 AND ret20>=0.10 AND c>prior_high20
          AND ma20>ma60 AND amount_ratio BETWEEN 1.2 AND 3.5
    ), horizons AS (SELECT * FROM (VALUES (5),(10),(20)) AS h(horizon))
    SELECT s.signal,e.code,CAST(e.d AS VARCHAR) signal_date,e.rn,
      CAST(CASE h.horizon WHEN 5 THEN e.exit_date5 WHEN 10 THEN e.exit_date10 ELSE e.exit_date20 END AS VARCHAR) exit_date,
      h.horizon,
      (CASE h.horizon WHEN 5 THEN e.exit_close5 WHEN 10 THEN e.exit_close10 ELSE e.exit_close20 END*(1-0.0015))/(e.entry_open*(1+0.0015))-1 net_return,
      (CASE h.horizon WHEN 5 THEN e.min_low5 WHEN 10 THEN e.min_low10 ELSE e.min_low20 END)/e.entry_open-1 mae,
      (CASE h.horizon WHEN 5 THEN e.max_high5 WHEN 10 THEN e.max_high10 ELSE e.max_high20 END)/e.entry_open-1 mfe,
      e.breadth,e.breadth_change_5d
    FROM signal_events s JOIN events e ON e.code=s.code AND e.d=s.d
    CROSS JOIN horizons h
    WHERE e.entry_open>0
      AND CASE h.horizon WHEN 5 THEN e.exit_date5 WHEN 10 THEN e.exit_date10 ELSE e.exit_date20 END IS NOT NULL"""
    rows=con.execute(query).fetchall(); events=[]
    for signal,code,sd,rn,ed,h,ret,mae,mfe,breadth,breadth_change in rows:
        if any(x is None or not math.isfinite(float(x)) for x in (ret,mae,mfe)): continue
        regime="missing" if breadth is None else ("below_40pct" if breadth<.4 else ("40_to_55pct" if breadth<.55 else "55pct_and_above"))
        if regime=="missing" or breadth_change is None: breadth_state="missing"
        else: breadth_state=("below_40" if breadth<.4 else ("40_to_55" if breadth<.55 else "above_55"))+("_rising" if breadth_change>0 else "_not_rising")
        e={"signal":signal,"code":code,"signal_date":sd,"exit_date":ed,"rn":rn,"horizon":h,
           "net_return":float(ret),"mae":float(mae),"mfe":float(mfe),"breadth_regime":regime,
           "breadth_state":breadth_state}
        e["period"]=period_for(e); events.append(e)
    ds=con.execute("SELECT COUNT(*),COUNT(DISTINCT code),MIN(d),MAX(d) FROM bars").fetchone()
    report=build_report(events,{"eligible_daily_rows":ds[0],"securities":ds[1],
      "first_date":str(ds[2]),"last_date":str(ds[3]),"event_rows":len(events),
      "factor_method":"ASOF latest backAdjustFactor event on or before each bar; 1.0 before first event"})
    out=Path(output_path); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    con.close()
    print(json.dumps({"dataset":report["dataset"],"non_overlapping_event_counts":{
      k:{h:report["results"][k]["horizons"][h]["non_overlapping_per_stock"]["all"]["events"]
      for h in report["results"][k]["horizons"]} for k in SIGNALS}},ensure_ascii=False,indent=2))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--factors",default="merged-dataset/adjust_factors_all.csv.gz")
    p.add_argument("--output",default="discovery-output/price-volume-discovery.json")
    a=p.parse_args()
    if not Path(a.input).exists() or not Path(a.factors).exists(): raise SystemExit("Missing daily history or adjustment-factor input")
    run(a.input,a.factors,a.output)

if __name__=="__main__": main()
