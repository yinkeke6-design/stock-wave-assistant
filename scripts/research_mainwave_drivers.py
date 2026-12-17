#!/usr/bin/env python3
"""A-share pre-launch driver screening with date/liquidity-stratified controls.

This is an observational discovery study, not causal proof or a trading strategy.
All predictors use data available through signal close; future bars are labels only.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import duckdb

FEATURES = (
    "ret20_pct", "ret60_pct", "ret120_pct",
    "range20_pct", "range60_pct", "range120_pct",
    "range_compression_20_120",
    "vol_ratio_20_60", "amount_ratio_5_20", "turn",
    "distance_high120_pct", "ma_spread_pct",
    "market_breadth60", "market_ret20_pct",
)
ERAS = ((1991, 2009, "1991-2009"), (2010, 2018, "2010-2018"), (2019, 2026, "2019-2026"))

def _summarize(con, where, horizon, feature, extra_where='TRUE'):
    label = f"hit_{horizon}"
    sql = f"""
      WITH base AS (
        SELECT *, ntile(10) OVER(ORDER BY {feature}) feature_decile,
          avg({label}::INT) OVER(PARTITION BY signal_date, liquidity_decile) stratum_hit_rate
        FROM sample
        WHERE {where} AND ({extra_where}) AND {feature} IS NOT NULL AND isfinite({feature})
          AND {label} IS NOT NULL
      )
      SELECT feature_decile, count(*) n,
        round(avg({label}::INT)*100,2) hit_rate_pct,
        round(avg(({label}::INT-stratum_hit_rate))*100,2) date_liquidity_adjusted_lift_pp,
        round(avg({feature}),4) feature_mean,
        count(DISTINCT signal_date) dates
      FROM base GROUP BY feature_decile ORDER BY feature_decile
    """
    rows=con.execute(sql).fetchall()
    return [dict(zip(("decile","n","hit_rate_pct","matched_lift_pp","feature_mean","dates"),r)) for r in rows]

def run(daily, factors, output, sample_step=10):
    if sample_step < 1:
        raise ValueError("sample_step must be positive")
    q=lambda x:str(Path(x).resolve()).replace("'","''")
    db=duckdb.connect()
    db.execute("SET threads=2")
    db.execute("SET memory_limit='6GB'")
    db.execute("SET max_temp_directory_size='30GB'")
    db.execute("SET temp_directory='/tmp/duckdb-driver-screen-spill'")
    db.execute(f"""
      CREATE TEMP TABLE factors AS
      SELECT code, CAST(dividOperateDate AS DATE) fd,
        TRY_CAST(backAdjustFactor AS DOUBLE) factor
      FROM read_csv_auto('{q(factors)}',header=true,compression='gzip',all_varchar=true)
      WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0
    """)
    db.execute(f"""
      CREATE TEMP TABLE bars AS
      SELECT CAST(b.date AS DATE) d,b.code,
        TRY_CAST(b.open AS DOUBLE)*coalesce(f.factor,1.0) o,
        TRY_CAST(b.high AS DOUBLE)*coalesce(f.factor,1.0) h,
        TRY_CAST(b.low AS DOUBLE)*coalesce(f.factor,1.0) l,
        TRY_CAST(b.close AS DOUBLE)*coalesce(f.factor,1.0) c,
        TRY_CAST(b.amount AS DOUBLE) amount,
        TRY_CAST(b.pctChg AS DOUBLE) pct,
        TRY_CAST(b.turn AS DOUBLE) turn,
        upper(trim(CAST(b.isST AS VARCHAR))) is_st
      FROM read_csv_auto('{q(daily)}',header=true,compression='gzip',all_varchar=true) b
      ASOF LEFT JOIN factors f ON b.code=f.code AND CAST(b.date AS DATE)>=f.fd
      WHERE TRY_CAST(b.close AS DOUBLE)>0 AND TRY_CAST(b.high AS DOUBLE)>0
        AND TRY_CAST(b.low AS DOUBLE)>0 AND TRY_CAST(b.amount AS DOUBLE)>0
        AND trim(CAST(b.tradestatus AS VARCHAR))='1'
    """)
    db.execute("""
      CREATE TEMP TABLE indexed AS
      SELECT *,
        row_number() OVER(PARTITION BY code ORDER BY d) rn,
        (c/NULLIF(lag(c) OVER(PARTITION BY code ORDER BY d),0)-1)*100 pct_adj
      FROM bars
    """)
    db.execute("""
      CREATE TEMP TABLE market_daily AS
      WITH x AS (
        SELECT *, avg(c) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
          count(*) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) n60
        FROM indexed
      )
      SELECT d, avg(pct_adj)/100 market_ret1,
        avg(CASE WHEN n60=60 THEN CASE WHEN c>ma60 THEN 1.0 ELSE 0.0 END END) market_breadth60
      FROM x WHERE coalesce(is_st,'') NOT IN ('1','TRUE','T','Y','YES') GROUP BY d
    """)
    db.execute("""
      CREATE TEMP TABLE market_roll AS
      SELECT d, market_breadth60,
        (exp(sum(ln(greatest(0.000001,1+market_ret1))) OVER(ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))-1)*100 market_ret20_pct
      FROM market_daily
    """)
    db.execute(f"""
      CREATE TEMP TABLE feat AS
      SELECT i.*,
        (c/NULLIF(lag(c,20) OVER(PARTITION BY code ORDER BY rn),0)-1)*100 ret20_pct,
        (c/NULLIF(lag(c,60) OVER(PARTITION BY code ORDER BY rn),0)-1)*100 ret60_pct,
        (c/NULLIF(lag(c,120) OVER(PARTITION BY code ORDER BY rn),0)-1)*100 ret120_pct,
        (max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW)
          -min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))/NULLIF(c,0)*100 range20_pct,
        (max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW)
          -min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW))/NULLIF(c,0)*100 range60_pct,
        (max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 119 PRECEDING AND CURRENT ROW)
          -min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 119 PRECEDING AND CURRENT ROW))/NULLIF(c,0)*100 range120_pct,
        stddev_samp(pct_adj) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) vol20,
        stddev_samp(pct_adj) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) vol60,
        avg(amount) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) amt5,
        avg(amount) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) amt20,
        max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 119 PRECEDING AND CURRENT ROW) hi120,
        avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) ma20,
        avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 60 FOLLOWING) fmax60,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 120 FOLLOWING) fmax120,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 250 FOLLOWING) fmax250,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 60 FOLLOWING) fn60,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 120 FOLLOWING) fn120,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 250 FOLLOWING) fn250
      FROM indexed i
    """)
    db.execute(f"""
      CREATE TEMP TABLE sample AS
      WITH joined AS (
        SELECT f.*,
          (range20_pct/NULLIF(range120_pct,0)) range_compression_20_120,
          vol20/NULLIF(vol60,0) vol_ratio_20_60,
          amt5/NULLIF(amt20,0) amount_ratio_5_20,
          (hi120-c)/NULLIF(c,0)*100 distance_high120_pct,
          (ma20-ma60)/NULLIF(c,0)*100 ma_spread_pct,
          m.market_breadth60,m.market_ret20_pct,
          ntile(10) OVER(PARTITION BY f.d ORDER BY f.amount) liquidity_decile
        FROM feat f JOIN market_roll m USING(d)
        WHERE rn>120 AND rn % {sample_step}=0
          AND coalesce(is_st,'') NOT IN ('1','TRUE','T','Y','YES')
      )
      SELECT code,CAST(d AS VARCHAR) signal_date,rn,c,amount,liquidity_decile,
        ret20_pct,ret60_pct,ret120_pct,range20_pct,range60_pct,range120_pct,
        range_compression_20_120,vol_ratio_20_60,amount_ratio_5_20,
        turn,distance_high120_pct,ma_spread_pct,market_breadth60,market_ret20_pct,
        CASE WHEN fn60=60 THEN fmax60>=1.5*c END hit_60,
        CASE WHEN fn120=120 THEN fmax120>=1.5*c END hit_120,
        CASE WHEN fn250=250 THEN fmax250>=2.0*c END hit_250,
        fn60,fn120,fn250
      FROM joined
    """)
    overall={}
    for h in (60,120,250):
        label=f"hit_{h}"
        overall[f"{h}bar"] = db.execute(f"""
          SELECT count(*) total,count({label}) complete,
            round(avg({label}::INT)*100,2) hit_rate_pct,
            round(avg(CASE WHEN {label} THEN 1.0 ELSE 0.0 END)*100,2) hit_pct_all_rows
          FROM sample
        """).fetchone()
    report={
      "status":"exploratory_driver_screen_not_causal_or_strategy",
      "source":{"daily":Path(daily).name,"factors":Path(factors).name},
      "design":{
        "sampling":f"Every {sample_step}th eligible stock-traded bar after 120 bars, with ST excluded only on signal dates; one observation per sampled date/security",
        "outcomes":"Future maximum adjusted close >= +50% within 60 or 120 eligible stock-traded bars; >= +100% within 250 eligible stock-traded bars. Incomplete horizons are null.",
        "matching":"For each feature decile, date/liquidity-stratified lift is the mean difference from the same signal-date and same-day amount-decile stratum hit rate. This is stratification, not a one-to-one matched control sample. Amount is only a liquidity proxy, not market capitalization.",
        "market_context":"Equal-weight daily mean return calculated from adjusted closes and share of eligible stocks above own 60-bar average; market breadth and 20-bar market return are predictors available at signal close.",
        "PIT":"Features use signal date and earlier bars only. Future bars are used only for outcome labels. Adjusted OHLC uses existing ASOF factor rule.",
        "limitations":"Observational association, not causality; overlapping forward windows mean observations are not independent. Date/liquidity strata are not one-to-one matched controls. BaoStock universe/survivorship and corporate-action limitations remain. Market-state feature lift is mechanically near zero under same-date controls and must be read from a separate date-level regime analysis, not as evidence of no market effect. No industry, announcement-time policy, financial PIT or actual institutional ownership is joined in this first batch. A future maximum is not executable return."
      },
      "overall":{},
      "feature_results":{},
      "early_stage_feature_results":{}
    }
    for h in (60,120,250):
        label=f"hit_{h}"
        row=db.execute(f"SELECT count(*) total,count({label}) complete,round(avg({label}::INT)*100,2) rate FROM sample").fetchone()
        report["overall"][f"{h}bar"]={"sampled_rows":row[0],"complete_labels":row[1],"hit_rate_pct":row[2]}
    # Restrict to stocks without a large recent run-up: test structural
    # features before obvious momentum expansion.
    early_features = ("range20_pct", "range60_pct", "range120_pct",
        "range_compression_20_120", "vol_ratio_20_60", "amount_ratio_5_20",
        "turn", "distance_high120_pct", "ma_spread_pct")
    early_filter = "ret20_pct BETWEEN -10 AND 10 AND ret60_pct BETWEEN -20 AND 20"
    for feature in early_features:
        report["early_stage_feature_results"][feature] = {}
        for h in (60, 120, 250):
            by_era = {}
            for y0, y1, name in ERAS:
                by_era[name] = _summarize(db,
                    f"year(try_cast(signal_date AS DATE)) BETWEEN {y0} AND {y1}",
                    h, feature, early_filter)
            report["early_stage_feature_results"][feature][f"{h}bar"] = by_era
    for feature in FEATURES:
        report["feature_results"][feature]={}
        for h in (60,120,250):
            by_era={}
            for y0,y1,name in ERAS:
                by_era[name]=_summarize(db,f"year(try_cast(signal_date AS DATE)) BETWEEN {y0} AND {y1}",h,feature)
            report["feature_results"][feature][f"{h}bar"]=by_era
    out=Path(output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(report["overall"],ensure_ascii=False))
    db.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--daily",required=True);p.add_argument("--factors",required=True)
    p.add_argument("--output",required=True);p.add_argument("--sample-step",type=int,default=10)
    a=p.parse_args();run(a.daily,a.factors,a.output,a.sample_step)
if __name__=="__main__":main()
