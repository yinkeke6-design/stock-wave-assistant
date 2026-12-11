#!/usr/bin/env python3
"""Exploratory, point-in-time A-share prelaunch event study.

Samples one observation per N tradable, non-ST bars per security. Labels whether
an adjusted close reaches 2x within H future eligible bars; for winners it
measures maximum close-to-close drawdown before first 2x. This is not a strategy.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import duckdb


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--input",required=True)
    ap.add_argument("--factors",required=True)
    ap.add_argument("--output",required=True)
    ap.add_argument("--horizon",type=int,default=60)
    ap.add_argument("--sample-step",type=int,default=10)
    args=ap.parse_args()
    if args.horizon<10 or args.sample_step<1:
        raise SystemExit("horizon must be >=10 and sample-step >=1")
    con=duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='5GB'")
    con.execute("SET max_temp_directory_size='25GB'")
    con.execute("SET temp_directory='/tmp/duckdb-prelaunch-spill'")
    p=str(Path(args.input).resolve()).replace("'","''")
    fp=str(Path(args.factors).resolve()).replace("'","''")
    con.execute(f"""
      CREATE TEMP TABLE factors AS
      SELECT code,CAST(dividOperateDate AS DATE) fd,
        TRY_CAST(backAdjustFactor AS DOUBLE) factor
      FROM read_csv_auto('{fp}',header=true,compression='gzip',all_varchar=true)
      WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0
    """)
    # Match the main backtest's ASOF adjustment rule and eligible-bar universe.
    con.execute(f"""
      CREATE TEMP TABLE raw AS
      SELECT CAST(b.date AS DATE) d,b.code,
        TRY_CAST(b.open AS DOUBLE)*coalesce(f.factor,1.0) o,
        TRY_CAST(b.high AS DOUBLE)*coalesce(f.factor,1.0) h,
        TRY_CAST(b.low AS DOUBLE)*coalesce(f.factor,1.0) l,
        TRY_CAST(b.close AS DOUBLE)*coalesce(f.factor,1.0) c,
        TRY_CAST(b.amount AS DOUBLE) amount,TRY_CAST(b.pctChg AS DOUBLE) pct,
        upper(trim(CAST(b.isST AS VARCHAR))) st,
        trim(CAST(b.tradestatus AS VARCHAR)) ts
      FROM read_csv_auto('{p}',header=true,compression='gzip',all_varchar=true) b
      ASOF LEFT JOIN factors f ON b.code=f.code AND CAST(b.date AS DATE)>=f.fd
      WHERE TRY_CAST(b.close AS DOUBLE)>0 AND TRY_CAST(b.high AS DOUBLE)>0
        AND TRY_CAST(b.low AS DOUBLE)>0 AND TRY_CAST(b.amount AS DOUBLE)>=0
        AND trim(CAST(b.tradestatus AS VARCHAR))='1'
        AND coalesce(upper(trim(CAST(b.isST AS VARCHAR))),'') NOT IN ('1','TRUE','T','Y','YES')
    """)
    con.execute("""
      CREATE TEMP TABLE indexed AS
      SELECT *,row_number() OVER(PARTITION BY code ORDER BY d) rn FROM raw
    """)
    con.execute(f"""
      CREATE TEMP TABLE features AS
      WITH b AS (
        SELECT *,
          avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) ma5,
          avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) ma10,
          avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) ma20,
          avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
          max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) hi20,
          min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) lo20,
          max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) hi60,
          min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) lo60,
          max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 119 PRECEDING AND CURRENT ROW) hi120,
          min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 119 PRECEDING AND CURRENT ROW) lo120,
          avg(amount) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) amt5,
          avg(amount) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) amt20,
          stddev_samp(pct) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) vol20,
          stddev_samp(pct) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) vol60,
          max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND {args.horizon} FOLLOWING) future_max,
          count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND {args.horizon} FOLLOWING) future_n
        FROM indexed
      )
      SELECT *,
        (hi20-lo20)/NULLIF(c,0)*100 box20_pct,
        (hi60-lo60)/NULLIF(c,0)*100 box60_pct,
        (hi120-lo120)/NULLIF(c,0)*100 box120_pct,
        vol20/NULLIF(vol60,0) vol_ratio_20_60,
        amt5/NULLIF(amt20,0) amount_ratio_5_20,
        (hi120-c)/NULLIF(c,0)*100 distance_120d_high_pct,
        (greatest(ma5,ma10,ma20,ma60)-least(ma5,ma10,ma20,ma60))/NULLIF(c,0)*100 ma_spread_pct
      FROM b
      WHERE rn>120 AND rn % {args.sample_step}=0 AND future_n={args.horizon}
    """)
    con.execute("""
      CREATE TEMP TABLE potential AS
      SELECT code,d,rn,c,future_max,box20_pct,box60_pct,box120_pct,
        vol20,vol60,vol_ratio_20_60,amount_ratio_5_20,
        distance_120d_high_pct,ma_spread_pct
      FROM features WHERE future_max>=2*c
    """)
    con.execute(f"""
      CREATE TEMP TABLE first_hits AS
      SELECT s.code,s.d,s.rn,s.c,min(f.rn) first_hit_rn
      FROM potential s JOIN indexed f ON f.code=s.code
        AND f.rn>s.rn AND f.rn<=s.rn+{args.horizon} AND f.c>=2*s.c
      GROUP BY s.code,s.d,s.rn,s.c
    """)
    con.execute("""
      CREATE TEMP TABLE winner_dd AS
      WITH path AS (
        SELECT s.code,s.d,s.rn,s.c signal_close,f.rn,f.c,
          greatest(s.c,max(f.c) OVER(PARTITION BY s.code,s.rn ORDER BY f.rn
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)) peak
        FROM first_hits s JOIN indexed f ON f.code=s.code
          AND f.rn>s.rn AND f.rn<=s.first_hit_rn
      )
      SELECT code,d,rn,max((peak-c)/NULLIF(peak,0))*100 max_drawdown_to_2x_pct
      FROM path GROUP BY code,d,rn
    """)
    con.execute("""
      CREATE TEMP TABLE labeled AS
      SELECT f.*,(f.future_max>=2*f.c) hit_2x,w.max_drawdown_to_2x_pct,
        coalesce(w.max_drawdown_to_2x_pct<=25,FALSE) clean_2x
      FROM features f LEFT JOIN winner_dd w USING(code,d,rn)
    """)
    feature_names=["box20_pct","box60_pct","box120_pct","vol_ratio_20_60",
                   "amount_ratio_5_20","distance_120d_high_pct","ma_spread_pct"]
    summaries={}
    for col in feature_names:
        rows=con.execute(f"""
          WITH q AS (
            SELECT *,ntile(10) OVER(ORDER BY {col}) bin
            FROM labeled WHERE {col} IS NOT NULL AND isfinite({col})
          )
          SELECT bin,count(*) n,round(avg(hit_2x::INT)*100,3) hit_2x_rate_pct,
            round(avg(clean_2x::INT)*100,3) clean_2x_rate_pct,
            round(avg(CASE WHEN hit_2x THEN max_drawdown_to_2x_pct END),3) avg_dd_among_2x_pct,
            round(avg({col}),4) feature_mean
          FROM q GROUP BY bin ORDER BY bin
        """).fetchall()
        summaries[col]=[dict(zip(["bin","n","hit_2x_rate_pct","clean_2x_rate_pct",
                                  "avg_dd_among_2x_pct","feature_mean"],row)) for row in rows]
    overall=con.execute("""
      SELECT count(*) sampled_signals,sum(hit_2x::INT) hit_2x_count,
        round(avg(hit_2x::INT)*100,3) hit_2x_rate_pct,
        sum(clean_2x::INT) clean_2x_count,
        round(avg(clean_2x::INT)*100,3) clean_2x_rate_pct,
        round(avg(CASE WHEN hit_2x THEN max_drawdown_to_2x_pct END),3) avg_dd_among_2x_pct
      FROM labeled
    """).fetchone()
    yearly=con.execute("""
      SELECT year(d) year,count(*) n,round(avg(hit_2x::INT)*100,3) hit_2x_rate_pct,
        round(avg(clean_2x::INT)*100,3) clean_2x_rate_pct
      FROM labeled GROUP BY year(d) ORDER BY year
    """).fetchall()
    out={
      "status":"exploratory_event_study_not_a_trading_strategy",
      "definition":{
        "signal":"sample every Nth eligible security bar after 120 bars; signal close only",
        "target":"future adjusted close >= 2x signal close within next H eligible security bars",
        "drawdown":"maximum close-to-close drawdown from signal close through first 2x close",
        "clean_winner":"2x target reached and maximum drawdown <=25%",
        "features":"signal-date and earlier bars only; OHLC uses main backtest ASOF backAdjustFactor rule",
        "sampling_note":"systematic per-security sampling reduces overlap but is not exhaustive",
        "universe_note":"BaoStock historical coverage and security-master survivorship limitations remain"
      },
      "parameters":{"horizon_eligible_bars":args.horizon,"sample_step_eligible_bars":args.sample_step},
      "overall":dict(zip(["sampled_signals","hit_2x_count","hit_2x_rate_pct","clean_2x_count",
                          "clean_2x_rate_pct","avg_dd_among_2x_pct"],overall)),
      "by_signal_year":[dict(zip(["year","n","hit_2x_rate_pct","clean_2x_rate_pct"],row)) for row in yearly],
      "feature_deciles":summaries
    }
    Path(args.output).parent.mkdir(parents=True,exist_ok=True)
    Path(args.output).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(out["overall"],ensure_ascii=False))


if __name__=="__main__":
    main()
