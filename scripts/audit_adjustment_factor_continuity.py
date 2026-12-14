#!/usr/bin/env python3
"""Audit BaoStock adjustment-factor direction/timing against ex-date preclose continuity.

This is diagnostic only: it does not modify prices or backtest results.
"""
from __future__ import annotations
import argparse, json, math
from datetime import datetime, timezone
from pathlib import Path

def quantile(values, q):
    if not values:
        return None
    xs=sorted(values)
    i=(len(xs)-1)*q
    lo=int(i); hi=min(lo+1,len(xs)-1); w=i-lo
    return xs[lo]*(1-w)+xs[hi]*w

def stats(values):
    if not values:
        return {"n":0,"median_abs_pct":None,"p90_abs_pct":None,"p95_abs_pct":None,
                "within_1pct":0,"within_3pct":0}
    a=[abs(x)*100 for x in values]
    return {"n":len(a),"median_abs_pct":round(quantile(a,.5),5),
            "p90_abs_pct":round(quantile(a,.9),5),"p95_abs_pct":round(quantile(a,.95),5),
            "within_1pct":round(sum(x<=1 for x in a)/len(a)*100,2),
            "within_3pct":round(sum(x<=3 for x in a)/len(a)*100,2)}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--daily",default="merged-dataset/daily_all.csv.gz")
    p.add_argument("--factors",default="merged-dataset/adjust_factors_all.csv.gz")
    p.add_argument("--output",default="backtest-output/adjust-factor-continuity.json")
    p.add_argument("--sample-size",type=int,default=12)
    a=p.parse_args()
    for f in (a.daily,a.factors):
        if not Path(f).is_file(): raise SystemExit(f"Missing input: {f}")
    import duckdb
    con=duckdb.connect()
    con.execute("SET threads=1")
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET memory_limit='5GB'")
    con.execute("SET max_temp_directory_size='20GB'")
    con.execute("SET temp_directory='/tmp/duckdb-factor-audit-spill'")
    daily=a.daily.replace("\\","/").replace("'","''")
    factors=a.factors.replace("\\","/").replace("'","''")
    sql=f"""
    WITH d0 AS (
      SELECT CAST(date AS DATE) AS d, code,
        TRY_CAST(close AS DOUBLE) AS c,
        TRY_CAST(preclose AS DOUBLE) AS pc,
        CAST(tradestatus AS VARCHAR) AS ts
      FROM read_csv('{daily}', header=true, all_varchar=true, ignore_errors=false)
    ), d AS (
      SELECT *, LAG(c) OVER(PARTITION BY code ORDER BY d) AS prev_close,
        LAG(d) OVER(PARTITION BY code ORDER BY d) AS prev_date
      FROM d0
      WHERE ts='1' AND c>0
    ), f_raw AS (
      SELECT code, CAST(dividOperateDate AS DATE) AS event_date,
        TRY_CAST(foreAdjustFactor AS DOUBLE) AS fore,
        TRY_CAST(backAdjustFactor AS DOUBLE) AS back,
        TRY_CAST(adjustFactor AS DOUBLE) AS adj
      FROM read_csv('{factors}', header=true, all_varchar=true, ignore_errors=false)
      WHERE TRY_CAST(foreAdjustFactor AS DOUBLE)>0
        AND TRY_CAST(backAdjustFactor AS DOUBLE)>0
        AND TRY_CAST(adjustFactor AS DOUBLE)>0
    ), f_groups AS (
      SELECT code,event_date,COUNT(*) AS source_rows,
        MIN(fore) AS fore_min,MAX(fore) AS fore_max,
        MIN(back) AS back_min,MAX(back) AS back_max,
        MIN(adj) AS adj_min,MAX(adj) AS adj_max
      FROM f_raw GROUP BY code,event_date
    ), f0 AS (
      SELECT code,event_date,fore_min AS fore,back_min AS back,adj_min AS adj,source_rows
      FROM f_groups
      WHERE fore_min=fore_max AND back_min=back_max AND adj_min=adj_max
    ), f AS (
      SELECT *, LAG(fore) OVER(PARTITION BY code ORDER BY event_date) AS prev_fore,
        LAG(back) OVER(PARTITION BY code ORDER BY event_date) AS prev_back,
        LAG(adj) OVER(PARTITION BY code ORDER BY event_date) AS prev_adj
      FROM f0    ), matched AS (
      -- Map each corporate-action date to the first eligible trading session
      -- on or after the event date (weekends and exchange holidays included).
      SELECT f.*, d.d AS matched_trade_date, d.prev_date, d.prev_close, d.pc AS ex_preclose
      FROM f JOIN d ON d.code=f.code AND d.d>=f.event_date
      WHERE d.prev_close>0 AND d.pc>0
      QUALIFY ROW_NUMBER() OVER (
        PARTITION BY f.code,f.event_date ORDER BY d.d
      )=1
    )
    SELECT code, CAST(event_date AS VARCHAR), CAST(matched_trade_date AS VARCHAR),
      CAST(prev_date AS VARCHAR), prev_close, ex_preclose,
      fore,prev_fore,back,prev_back,adj,prev_adj
    FROM matched
    ORDER BY code,event_date
    """
    duplicate_audit=con.execute(f"""
      WITH x AS (
        SELECT code,CAST(dividOperateDate AS DATE) AS event_date,
          TRY_CAST(foreAdjustFactor AS DOUBLE) AS fore,
          TRY_CAST(backAdjustFactor AS DOUBLE) AS back,
          TRY_CAST(adjustFactor AS DOUBLE) AS adj
        FROM read_csv('{factors}',header=true,all_varchar=true,ignore_errors=false)
        WHERE TRY_CAST(foreAdjustFactor AS DOUBLE)>0
          AND TRY_CAST(backAdjustFactor AS DOUBLE)>0
          AND TRY_CAST(adjustFactor AS DOUBLE)>0
      ), g AS (
        SELECT code,event_date,COUNT(*) n,
          (MIN(fore)<>MAX(fore) OR MIN(back)<>MAX(back) OR MIN(adj)<>MAX(adj)) conflict
        FROM x GROUP BY code,event_date
      )
      SELECT COUNT(*) FILTER(WHERE n>1),
        COUNT(*) FILTER(WHERE n>1 AND conflict),
        COALESCE(SUM(n-1) FILTER(WHERE n>1),0) FROM g
    """).fetchone()
    rows=con.execute(sql).fetchall()
    con.close()
    pair_values={"fore_over_back":{},"adjust_over_fore":{},"adjust_over_back":{}}
    for r in rows:
        code,_,_,_,_,_,fore,_,back,_,adj,_=r
        for key,num,den in (("fore_over_back",fore,back),("adjust_over_fore",adj,fore),("adjust_over_back",adj,back)):
            if num is not None and den is not None and den>0:
                pair_values[key].setdefault(code,[]).append(num/den)
    pair_summary={}
    for key,by_code in pair_values.items():
        spans=[]; unstable=[]
        for code,vals in by_code.items():
            if len(vals)<2: continue
            lo,hi=min(vals),max(vals)
            span=(hi/lo) if lo>0 else float("inf")
            spans.append(span)
            if span>1.01 and len(unstable)<30:
                unstable.append({"code":code,"n":len(vals),"min_ratio":lo,"max_ratio":hi,"span_multiple":round(span,6)})
        pair_summary[key]={"codes_with_2plus_events":len(spans),"stable_within_1pct_codes":sum(x<=1.01 for x in spans),"unstable_codes_over_1pct":sum(x>1.01 for x in spans),"median_max_min_multiple":round(quantile(spans,.5),8) if spans else None,"p95_max_min_multiple":round(quantile(spans,.95),8) if spans else None,"unstable_examples":sorted(unstable,key=lambda x:x["span_multiple"],reverse=True)[:20]}

    variants={"fore_factor":[], "back_factor":[], "adjust_factor":[]}
    samples=[]
    outliers={"fore_factor":[], "back_factor":[], "adjust_factor":[]}
    year_diagnostics={k:{} for k in variants}
    scale_diagnostics={k:{} for k in variants}
    mapped_later=0
    for r in rows:
        code,event_date,trade_date,prev_date,prev_close,preclose,fore,prev_fore,back,prev_back,adj,prev_adj=r
        if trade_date!=event_date: mapped_later+=1
        for key,cur,prev in (("fore_factor",fore,prev_fore),("back_factor",back,prev_back),("adjust_factor",adj,prev_adj)):
            if prev is None or prev<=0 or cur is None or cur<=0:
                continue
            expected=prev_close/preclose
            observed=cur/prev
            # log relative error is symmetric for over/under-adjustment.
            err=math.log(observed/expected)
            variants[key].append(err)
            year=str(event_date)[:4]
            yd=year_diagnostics[key].setdefault(year,{"n":0,"within_1pct":0,"within_3pct":0,"max_abs_error_pct":0.0})
            abs_pct=abs(math.expm1(err))*100
            yd["n"]+=1; yd["within_1pct"]+=int(abs_pct<=1); yd["within_3pct"]+=int(abs_pct<=3)
            yd["max_abs_error_pct"]=max(yd["max_abs_error_pct"],abs_pct)
            scale=int(round(math.log10(observed/expected))) if observed>0 and expected>0 else 0
            sd=scale_diagnostics[key].setdefault(str(scale),{"n":0,"examples":[]})
            sd["n"]+=1
            if len(sd["examples"])<5: sd["examples"].append({"code":code,"date":str(event_date),"expected_ratio":round(expected,8),"observed_ratio":round(observed,8),"error_pct":round(abs_pct,4)})
            outliers[key].append({"code":code,"factor_event_date":event_date,
              "matched_trading_date":trade_date,"previous_trading_date":prev_date,
              "previous_close":prev_close,"ex_date_preclose":preclose,
              "factor_current":cur,"factor_previous":prev,"expected_factor_ratio":round(expected,10),"observed_factor_ratio":round(observed,10),
              "abs_error_pct":round(abs_pct,5)})
        if len(samples)<a.sample_size:
            samples.append({"code":code,"factor_event_date":event_date,"matched_trading_date":trade_date,
              "previous_trading_date":prev_date,"previous_close":prev_close,"ex_date_preclose":preclose,
              "fore_factor":fore,"previous_fore_factor":prev_fore,
              "back_factor":back,"previous_back_factor":prev_back,
              "adjust_factor":adj,"previous_adjust_factor":prev_adj,
              "raw_gap_ratio":round(prev_close/preclose,8)})
    result={
      "generated_at_utc":datetime.now(timezone.utc).isoformat(),
      "purpose":"Determine whether factor changes reproduce the raw previous-close/ex-date-preclose ratio. Diagnostic only; no adjusted prices applied.",
      "input":{"daily":a.daily,"factors":a.factors},
      "matched_factor_events_with_prior_trading_bar":len(rows),
      "factor_source_duplicate_audit":{"duplicate_code_dates":duplicate_audit[0],"conflicting_duplicate_code_dates":duplicate_audit[1],"extra_duplicate_rows":duplicate_audit[2],"policy":"identical duplicate dates collapsed; conflicting duplicate dates excluded from continuity statistics"},
      "events_mapped_to_later_trading_day":mapped_later,
      "note":"Each factor event is mapped to the first eligible trading session on or after its event date; the count above is measured from matched dates, not hardcoded.",
      "factor_change_vs_raw_gap_error":{k:stats(v) for k,v in variants.items()},
      "within_issuer_field_ratio_stability":pair_summary,
      "error_by_event_year":{k:{y:{"n":v["n"],"within_1pct_pct":round(v["within_1pct"]/v["n"]*100,2),"within_3pct_pct":round(v["within_3pct"]/v["n"]*100,2),"max_abs_error_pct":round(v["max_abs_error_pct"],4)} for y,v in sorted(years.items())} for k,years in year_diagnostics.items()},
      "nearest_power_of_ten_error_buckets":scale_diagnostics,
      "largest_20_abs_errors":{k:sorted(v,key=lambda x:x["abs_error_pct"],reverse=True)[:20] for k,v in outliers.items()},
      "interpretation":"A low median and p95 error, with high within-1% coverage, supports the factor ratio and event timing for bridging ex-date gaps. This alone does not authorize look-ahead use or prove all corporate-action semantics; inspect samples and outliers.",
      "samples":samples
    }
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
