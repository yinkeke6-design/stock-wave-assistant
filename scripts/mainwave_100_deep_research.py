#!/usr/bin/env python3
"""Overnight deepening pass for the 100-security main-wave discovery sample.

Exploratory only: rebuilds PIT technical features, trigger families, forward path
risk labels, independent candidate clusters and same-security matched controls.
It does NOT infer news/fundamental causality or claim tradable performance.
"""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
import duckdb

FEATURES = ("ret20","ret60","vol20","dd60","dist120","amount_ratio","turn20")

def select_cooldown_rows(rows, code_index, rn_index, cooldown=120):
    """Select first event per ticker, then the next only after N stock-traded bars."""
    chosen=[]
    last_code=None
    last_rn=-10**12
    for row in sorted(rows,key=lambda r:(r[code_index],int(r[rn_index]))):
        code=row[code_index]
        rn=int(row[rn_index])
        if code!=last_code or rn-last_rn>=cooldown:
            chosen.append(row)
            last_code=code
            last_rn=rn
    return chosen


def _mean(values):
    vals=[float(v) for v in values if v is not None]
    return sum(vals)/len(vals) if vals else None


def _median(values):
    vals=sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    n=len(vals)
    return vals[n//2] if n%2 else (vals[n//2-1]+vals[n//2])/2


def _quantile(values, q):
    vals=sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    pos=(len(vals)-1)*q
    low=int(pos); high=min(low+1,len(vals)-1)
    return vals[low]+(vals[high]-vals[low])*(pos-low)


def _bootstrap_mean_ci(values, *, seed=20261218, reps=10000):
    """Percentile CI resampling securities (clusters), never individual events."""
    vals=[float(v) for v in values if v is not None]
    if not vals:
        return {"lower_95":None,"median":None,"upper_95":None,"replicates":0}
    import random
    rng=random.Random(seed)
    n=len(vals)
    means=[]
    for _ in range(reps):
        means.append(sum(vals[rng.randrange(n)] for _ in range(n))/n)
    means.sort()
    return {
        "lower_95":means[int(0.025*reps)],
        "median":means[int(0.5*reps)],
        "upper_95":means[min(reps-1,int(0.975*reps))],
        "replicates":reps,
        "resampling_unit":"security/ticker",
        "seed":seed,
    }


def security_cluster_diagnostics(events, *, seed=20261218, bootstrap_reps=10000):
    """Equal-security and first-event sensitivity; future extrema remain non-tradable labels."""
    by_code={}
    for event in events:
        by_code.setdefault(event["code"],[]).append(event)
    per_security=[]
    for code, rows in sorted(by_code.items()):
        rows=sorted(rows,key=lambda x:(x["signal_date"],int(x.get("rn") or 0)))
        valid=[x for x in rows if x.get("future_bars120")==120
               and x.get("future_max_up120_pct") is not None]
        if not valid:
            per_security.append({
                "code":code,"candidate_event_count":len(rows),"complete_120bar_event_count":0,
                "median_future_max_up120_pct":None,"mean_future_max_up120_pct":None,
                "hit_ge_50_pct":None,"hit_ge_100_pct":None,"first_complete_event_date":None,
                "first_complete_event_future_max_up120_pct":None,
            })
            continue
        outcomes=[float(x["future_max_up120_pct"]) for x in valid]
        first=valid[0]
        per_security.append({
            "code":code,
            "candidate_event_count":len(rows),
            "complete_120bar_event_count":len(valid),
            "median_future_max_up120_pct":_median(outcomes),
            "mean_future_max_up120_pct":_mean(outcomes),
            "hit_ge_50_pct":sum(x>=50 for x in outcomes)/len(outcomes)*100.0,
            "hit_ge_100_pct":sum(x>=100 for x in outcomes)/len(outcomes)*100.0,
            "first_complete_event_date":first["signal_date"],
            "first_complete_event_future_max_up120_pct":float(first["future_max_up120_pct"]),
        })

    complete=[x for x in per_security if x["complete_120bar_event_count"]>0]
    stock_medians=[x["median_future_max_up120_pct"] for x in complete]
    stock_means=[x["mean_future_max_up120_pct"] for x in complete]
    stock_hit50=[x["hit_ge_50_pct"] for x in complete]
    stock_hit100=[x["hit_ge_100_pct"] for x in complete]
    first_values=[x["first_complete_event_future_max_up120_pct"] for x in complete]
    first_hit50=[100.0 if x>=50 else 0.0 for x in first_values]
    first_hit100=[100.0 if x>=100 else 0.0 for x in first_values]

    counts=sorted((len(rows) for rows in by_code.values()),reverse=True)
    total=len(events)
    concentration={}
    for n in (1,5,10,20):
        concentration[f"top_{n}_security_event_share_pct"]=(
            sum(counts[:n])/total*100.0 if total else None
        )
        concentration[f"top_{n}_security_event_count"]=sum(counts[:n])

    by_year={}
    for event in events:
        year=str(event["signal_date"])[:4]
        item=by_year.setdefault(year,{"candidate_events":0,"securities":set(),"complete_120bar_events":0})
        item["candidate_events"]+=1
        item["securities"].add(event["code"])
        if event.get("future_bars120")==120:
            item["complete_120bar_events"]+=1
    by_year={year:{
        "candidate_events":v["candidate_events"],
        "securities":len(v["securities"]),
        "complete_120bar_events":v["complete_120bar_events"],
    } for year,v in sorted(by_year.items())}

    return {
        "sampling_unit":"security/ticker",
        "candidate_events":total,
        "securities_with_candidates":len(by_code),
        "complete_120bar_events":sum(x["complete_120bar_event_count"] for x in per_security),
        "securities_with_complete_120bar_events":len(complete),
        "events_per_security":{
            "median":_median(counts),
            "p25":_quantile(counts,0.25),
            "p75":_quantile(counts,0.75),
            "max":max(counts) if counts else 0,
        },
        "event_concentration":concentration,
        "security_equal_weighted":{
            "mean_of_security_event_medians_pct":_mean(stock_medians),
            "median_of_security_event_medians_pct":_median(stock_medians),
            "mean_of_security_event_means_pct":_mean(stock_means),
            "mean_security_hit_ge_50_pct":_mean(stock_hit50),
            "median_security_hit_ge_50_pct":_median(stock_hit50),
            "mean_security_hit_ge_100_pct":_mean(stock_hit100),
            "median_security_hit_ge_100_pct":_median(stock_hit100),
            "cluster_bootstrap_95_ci":{
                "mean_security_event_median_pct":_bootstrap_mean_ci(stock_medians,seed=seed,reps=bootstrap_reps),
                "mean_security_hit_ge_50_pct":_bootstrap_mean_ci(stock_hit50,seed=seed+1,reps=bootstrap_reps),
                "mean_security_hit_ge_100_pct":_bootstrap_mean_ci(stock_hit100,seed=seed+2,reps=bootstrap_reps),
            },
        },
        "first_complete_event_per_security":{
            "n":len(first_values),
            "median_future_max_up120_pct":_median(first_values),
            "mean_future_max_up120_pct":_mean(first_values),
            "hit_ge_50_pct":_mean(first_hit50),
            "hit_ge_100_pct":_mean(first_hit100),
            "cluster_bootstrap_95_ci":{
                "hit_ge_50_pct":_bootstrap_mean_ci(first_hit50,seed=seed+3,reps=bootstrap_reps),
                "hit_ge_100_pct":_bootstrap_mean_ci(first_hit100,seed=seed+4,reps=bootstrap_reps),
            },
        },
        "by_signal_year":by_year,
        "per_security":per_security,
        "limitations":[
            "The source sample remains the deterministic hash-selected 100-security exploration sample, not an industry/era/market-regime stratified sample.",
            "Equal-security summaries and ticker-cluster bootstrap reduce repeated-event dominance but do not remove sample-selection bias or establish causality.",
            "Future maximum adjusted close is an exploratory path label, not an executable return, win rate, or trading outcome.",
            "First-event sensitivity selects the earliest event with a complete 120-trading-bar future window; it is not a prospective live-trading test.",
        ],
    }


def match_quality_diagnostics(events, controls):
    """Describe overlap, balance, match distance and paired outcomes; never certify causality."""
    by_event={(e["code"],e["signal_date"]):e for e in events}
    matched=[(c,by_event[(c["code"],c["event_date"])]) for c in controls
             if (c["code"],c["event_date"]) in by_event]
    features=("ret20","ret60","vol20","dd60","dist120","amount_ratio","turn20")
    balance={}
    for feature in features:
        ev=[float(c["event_"+feature]) for c,_ in matched if c.get("event_"+feature) is not None]
        co=[float(c["control_"+feature]) for c,_ in matched if c.get("control_"+feature) is not None]
        em,cm=_mean(ev),_mean(co)
        if len(ev)>1 and len(co)>1:
            import statistics
            pooled=((statistics.variance(ev)+statistics.variance(co))/2)**0.5
        else:
            pooled=0.0
        smd=(em-cm)/pooled if pooled else None
        lo=max(min(ev),min(co)) if ev and co else None
        hi=min(max(ev),max(co)) if ev and co else None
        balance[feature]={
            "event_mean":em,"control_mean":cm,"standardized_mean_difference":smd,
            "absolute_smd":abs(smd) if smd is not None else None,
            "common_support_lower":lo,"common_support_upper":hi,
            "common_support_overlap":bool(lo is not None and hi is not None and lo<=hi),
            "event_n":len(ev),"control_n":len(co)
        }
    distances=[float(c["scaled_feature_distance"]) for c,_ in matched]
    distance_summary={}
    for q,name in ((0.5,"p50"),(0.75,"p75"),(0.9,"p90"),(0.95,"p95"),(0.99,"p99")):
        if distances:
            vals=sorted(distances); pos=(len(vals)-1)*q; low=int(pos); high=min(low+1,len(vals)-1)
            distance_summary[name]=vals[low]+(vals[high]-vals[low])*(pos-low)
        else:
            distance_summary[name]=None
    distance_summary["min"]=min(distances) if distances else None
    distance_summary["max"]=max(distances) if distances else None
    distance_summary["mean"]=_mean(distances)
    distance_summary["coverage_by_distance_threshold"]={
        str(t):sum(x<=t for x in distances) for t in (1,2,3,4,5,6,8,10)
    }
    event_up=[e.get("future_max_up120_pct") for _,e in matched
              if e.get("future_bars120")==120 and e.get("future_max_up120_pct") is not None]
    control_up=[c.get("control_future_max_up120_pct") for c,e in matched
                if c.get("control_future_bars120")==120 and c.get("control_future_max_up120_pct") is not None
                and e.get("future_bars120")==120 and e.get("future_max_up120_pct") is not None]
    paired_delta=[float(e["future_max_up120_pct"])-float(c["control_future_max_up120_pct"])
                  for c,e in matched if e.get("future_bars120")==120
                  and e.get("future_max_up120_pct") is not None
                  and c.get("control_future_bars120")==120
                  and c.get("control_future_max_up120_pct") is not None]
    return {
        "matched_event_count":len(matched),
        "match_rate_pct":round(len(matched)/len(events)*100,2) if events else None,
        "feature_balance":balance,
        "features_with_abs_smd_gt_0_1":sum(v["absolute_smd"] is not None and v["absolute_smd"]>0.1 for v in balance.values()),
        "features_with_abs_smd_gt_0_25":sum(v["absolute_smd"] is not None and v["absolute_smd"]>0.25 for v in balance.values()),
        "distance":distance_summary,
        "paired_120bar_future_max_up":{
            "n":len(paired_delta),
            "matched_event_median_pct":_median(event_up),
            "matched_control_median_pct":_median(control_up),
            "paired_delta_median_percentage_points":_median(paired_delta),
            "paired_delta_mean_percentage_points":_mean(paired_delta)
        },
        "interpretation":"Descriptive diagnostics only. Poor SMD/common support or low match coverage means event-control contrast is not reliable evidence of causal effect."
    }


def main(daily, factors, output):
    d=str(Path(daily).resolve()).replace("'","''")
    f=str(Path(factors).resolve()).replace("'","''")
    con=duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='6GB'")
    con.execute("SET max_temp_directory_size='30GB'")
    con.execute("SET temp_directory='/tmp/duckdb-mainwave-deep-spill'")
    con.execute(f"""
      CREATE TEMP TABLE universe AS
      SELECT code, min(try_cast(date AS DATE)) first_date,
             max(try_cast(date AS DATE)) last_date, count(*) n
      FROM read_csv_auto('{d}',header=true,compression='gzip',all_varchar=true)
      WHERE code IS NOT NULL AND try_cast(date AS DATE) IS NOT NULL
      GROUP BY code ORDER BY hash(code),code LIMIT 100
    """)
    if con.execute("select count(*) from universe").fetchone()[0] != 100:
        raise RuntimeError("Historical source did not contain 100 securities")
    con.execute(f"""
      CREATE TEMP TABLE factor AS
      SELECT code,cast(dividOperateDate as date) fd,
             try_cast(backAdjustFactor as double) factor
      FROM read_csv_auto('{f}',header=true,compression='gzip',all_varchar=true)
      WHERE try_cast(backAdjustFactor as double)>0
    """)
    con.execute(f"""
      CREATE TEMP TABLE raw_sample AS
      SELECT * FROM read_csv_auto('{d}',header=true,compression='gzip',all_varchar=true) b
      JOIN universe u ON b.code=u.code
    """)
    raw_ohlc_invalid_count=con.execute("""
      SELECT count(*) FROM raw_sample
      WHERE try_cast(open AS double) IS NOT NULL
        AND try_cast(high AS double) IS NOT NULL
        AND try_cast(low AS double) IS NOT NULL
        AND try_cast(close AS double) IS NOT NULL
        AND (try_cast(high AS double)<greatest(try_cast(open AS double),try_cast(low AS double),try_cast(close AS double))
          OR try_cast(low AS double)>least(try_cast(open AS double),try_cast(high AS double),try_cast(close AS double)))
    """).fetchone()[0]
    con.execute(f"""
      CREATE TEMP TABLE bars AS
      SELECT cast(b.date as date) d,b.code,
        try_cast(b.open as double)*coalesce(f.factor,1) o,
        try_cast(b.high as double)*coalesce(f.factor,1) h,
        try_cast(b.low as double)*coalesce(f.factor,1) l,
        try_cast(b.close as double)*coalesce(f.factor,1) c,
        f.factor factor_used,(f.factor IS NULL) factor_missing,
        try_cast(b.amount as double) amount,
        try_cast(b.pctChg as double) pct,
        try_cast(b.turn as double) turn,
        upper(trim(cast(b.isST as varchar))) st,
        trim(cast(b.tradestatus as varchar)) ts
      FROM raw_sample b
      ASOF LEFT JOIN factor f ON b.code=f.code AND cast(b.date as date)>=f.fd
      WHERE try_cast(b.close as double)>0 AND try_cast(b.high as double)>0
        AND try_cast(b.low as double)>0 AND try_cast(b.amount as double)>=0
        AND trim(cast(b.tradestatus as varchar))='1'
        AND (try_cast(b.open as double) IS NULL OR
          (try_cast(b.high as double)>=greatest(try_cast(b.open as double),try_cast(b.low as double),try_cast(b.close as double))
           AND try_cast(b.low as double)<=least(try_cast(b.open as double),try_cast(b.high as double),try_cast(b.close as double))))
    """)
    factor_missing_bar_count=con.execute("SELECT count(*) FROM bars WHERE factor_missing").fetchone()[0]
    factor_total_bar_count=con.execute("SELECT count(*) FROM bars").fetchone()[0]
    con.execute("""
      CREATE TEMP TABLE bar_returns AS
      SELECT *,lag(c,1) over(partition by code order by d) prev_c
      FROM bars
    """)
    con.execute("""
      CREATE TEMP TABLE feat AS
      SELECT *,row_number() over(partition by code order by d) rn,
        lag(c,20) over(partition by code order by d) c20,
        lag(c,60) over(partition by code order by d) c60,
        max(h) over(partition by code order by d rows between 120 preceding and 1 preceding) hi120,
        max(h) over(partition by code order by d rows between 60 preceding and 1 preceding) hi60,
        min(l) over(partition by code order by d rows between 60 preceding and 1 preceding) lo60,
        avg(amount) over(partition by code order by d rows between 4 preceding and current row) amt5,
        avg(amount) over(partition by code order by d rows between 19 preceding and current row) amt20,
        avg(c) over(partition by code order by d rows between 19 preceding and current row) ma20,
        avg(c) over(partition by code order by d rows between 59 preceding and current row) ma60,
        avg(turn) over(partition by code order by d rows between 19 preceding and current row) turn20,
        stddev_samp((c/nullif(prev_c,0)-1)*100) over(partition by code order by d rows between 19 preceding and current row) vol20,
        max(c) over(partition by code order by d rows between 1 following and 60 following) fhi60,
        min(c) over(partition by code order by d rows between 1 following and 60 following) flo60,
        max(c) over(partition by code order by d rows between 1 following and 120 following) fhi120,
        min(c) over(partition by code order by d rows between 1 following and 120 following) flo120,
        count(c) over(partition by code order by d rows between 1 following and 60 following) fn60,
        count(c) over(partition by code order by d rows between 1 following and 120 following) fn120
      FROM bar_returns
    """)
    con.execute("""
      CREATE TEMP TABLE x AS
      SELECT *,
        (c/c20-1)*100 ret20,(c/c60-1)*100 ret60,
        (c/nullif(hi60,0)-1)*100 dd60,
        (hi120/c-1)*100 dist120,
        amt5/nullif(amt20,0) amount_ratio,
        (hi120/c-1)*100 distance_to_120d_high_pct,
        CASE WHEN c>hi120 THEN 'BREAK_120_HIGH'
             WHEN c>hi60 AND ma20>ma60 AND amt5>=amt20*1.2
               THEN 'BREAK_60_HIGH_MA_AMOUNT' END trigger_type
      FROM feat
    """)
    con.execute("""
      CREATE TEMP TABLE candidates AS
      SELECT *, (fhi60/c-1)*100 max_up60,(flo60/c-1)*100 min_down60,
        (fhi120/c-1)*100 max_up120,(flo120/c-1)*100 min_down120
      FROM x
      WHERE rn>120 AND coalesce(st,'') NOT IN ('1','TRUE','T','Y','YES')
        AND trigger_type IS NOT NULL
    """)
    raw_candidate_count=con.execute("SELECT count(*) FROM candidates").fetchone()[0]
    # Select the first eligible trigger, then allow another trigger after 120 stock-traded bars.
    # This avoids both the old one-event-per-stock bug and counting every consecutive breakout day.
    candidate_rows=con.execute("SELECT * FROM candidates ORDER BY code,rn").fetchall()
    candidate_cols=[z[0] for z in con.description]
    con.execute("CREATE TEMP TABLE ev AS SELECT * FROM candidates WHERE false")
    insert_sql="INSERT INTO ev VALUES ("+",".join(["?"]*len(candidate_cols))+")"
    code_i=candidate_cols.index("code"); rn_i=candidate_cols.index("rn")
    chosen=select_cooldown_rows(candidate_rows,code_i,rn_i,cooldown=120)
    if chosen:
      con.executemany(insert_sql,chosen)
    # Same-security controls: nearby non-trigger sessions, excluding a 120-bar event neighborhood.
    con.execute("""
      CREATE TEMP TABLE controls AS
      SELECT e.code,e.d event_date,e.rn event_rn,b.d control_date,b.rn control_rn,
        e.rn-b.rn bar_distance,
        e.max_up120 event_future_max_up120,e.min_down120 event_future_min_down120,
        e.fn120 event_future_bars120,
        (b.fhi120/b.c-1)*100 control_max_up120,
        (b.flo120/b.c-1)*100 control_min_down120,
        b.fn120 control_future_bars120,
        ep.ret20 event_ret20,bp.ret20 control_ret20,
        ep.ret60 event_ret60,bp.ret60 control_ret60,
        ep.vol20 event_vol20,bp.vol20 control_vol20,
        ep.dd60 event_dd60,bp.dd60 control_dd60,
        ep.dist120 event_dist120,bp.dist120 control_dist120,
        ep.amount_ratio event_amount_ratio,bp.amount_ratio control_amount_ratio,
        ep.turn20 event_turn20,bp.turn20 control_turn20,
        abs(bp.ret20-ep.ret20)/20.0
        +abs(bp.ret60-ep.ret60)/40.0
        +abs(bp.vol20-ep.vol20)/2.0
        +abs(bp.dd60-ep.dd60)/25.0
        +abs(bp.amount_ratio-ep.amount_ratio)/1.0
        +abs(bp.turn20-ep.turn20)/5.0
        +abs(bp.dist120-ep.dist120)/35.0 distance
      FROM ev e
      JOIN x ep ON ep.code=e.code AND ep.rn=e.rn-1
      JOIN x b ON b.code=e.code AND b.rn BETWEEN e.rn-252 AND e.rn-121
      JOIN x bp ON bp.code=b.code AND bp.rn=b.rn-1
      WHERE b.rn>120 AND coalesce(b.st,'') NOT IN ('1','TRUE','T','Y','YES')
        AND NOT EXISTS (SELECT 1 FROM ev z WHERE z.code=b.code AND abs(z.rn-b.rn)<=120)
        AND bp.ret20 IS NOT NULL AND bp.ret60 IS NOT NULL AND bp.vol20 IS NOT NULL
    """)
    evrows=con.execute("""
      SELECT code,cast(d as varchar) signal_date,rn,trigger_type,c signal_close,
        ret20,ret60,vol20,dd60,dist120,amount_ratio,turn20,distance_to_120d_high_pct,
        fn60,fn120,max_up60,min_down60,max_up120,min_down120
      FROM ev ORDER BY code,rn
    """).fetchall()
    cols=["code","signal_date","rn","trigger_type","signal_close","ret20","ret60","vol20","dd60","dist120","amount_ratio","turn20","distance_to_120d_high_pct","future_bars60","future_bars120","future_max_up60_pct","future_min_down60_pct","future_max_up120_pct","future_min_down120_pct"]
    events=[dict(zip(cols,r)) for r in evrows]
    # Require all seven pre-signal features on both sides. Missing values are
    # not imputed to zero: incomplete pairs are excluded and counted.
    control_candidate_count=con.execute("SELECT count(*) FROM controls").fetchone()[0]
    con.execute("""
      CREATE TEMP TABLE eligible_controls AS
      SELECT * FROM controls
      WHERE event_ret20 IS NOT NULL AND control_ret20 IS NOT NULL
        AND event_ret60 IS NOT NULL AND control_ret60 IS NOT NULL
        AND event_vol20 IS NOT NULL AND control_vol20 IS NOT NULL
        AND event_dd60 IS NOT NULL AND control_dd60 IS NOT NULL
        AND event_dist120 IS NOT NULL AND control_dist120 IS NOT NULL
        AND event_amount_ratio IS NOT NULL AND control_amount_ratio IS NOT NULL
        AND event_turn20 IS NOT NULL AND control_turn20 IS NOT NULL
    """)
    eligible_control_count=con.execute("SELECT count(*) FROM eligible_controls").fetchone()[0]
    con.execute("""
      CREATE TEMP TABLE best_control AS
      SELECT * EXCLUDE(match_rank) FROM (
        SELECT *,row_number() OVER(
          PARTITION BY code,event_rn ORDER BY distance,control_rn DESC
        ) match_rank
        FROM eligible_controls
      ) WHERE match_rank=1
    """)
    crows=con.execute("""
      SELECT code,cast(event_date as varchar),cast(control_date as varchar),
        bar_distance,distance,event_future_max_up120,event_future_min_down120,event_future_bars120,
        control_max_up120,control_min_down120,control_future_bars120,
        event_ret20,control_ret20,event_ret60,control_ret60,event_vol20,control_vol20,
        event_dd60,control_dd60,event_dist120,control_dist120,
        event_amount_ratio,control_amount_ratio,event_turn20,control_turn20
      FROM best_control ORDER BY code,event_rn
    """).fetchall()
    control_cols=["code","event_date","control_date","trading_bar_distance","scaled_feature_distance","event_future_max_up120_pct","event_future_min_down120_pct","event_future_bars120","control_future_max_up120_pct","control_future_min_down120_pct","control_future_bars120","event_ret20","control_ret20","event_ret60","control_ret60","event_vol20","control_vol20","event_dd60","control_dd60","event_dist120","control_dist120","event_amount_ratio","control_amount_ratio","event_turn20","control_turn20"]
    controls_out=[dict(zip(control_cols,r)) for r in crows]

    # Sensitivity control window: 253-504 stock-traded bars before the event.
    # This is deliberately reported separately because the longer time gap can
    # introduce market-regime drift; it must not be pooled silently with nearer controls.
    con.execute("""
      CREATE TEMP TABLE controls_long AS
      SELECT e.code,e.d event_date,e.rn event_rn,b.d control_date,b.rn control_rn,
        e.rn-b.rn bar_distance,
        e.max_up120 event_future_max_up120,e.min_down120 event_future_min_down120,
        e.fn120 event_future_bars120,
        (b.fhi120/b.c-1)*100 control_max_up120,
        (b.flo120/b.c-1)*100 control_min_down120,
        b.fn120 control_future_bars120,
        ep.ret20 event_ret20,bp.ret20 control_ret20,
        ep.ret60 event_ret60,bp.ret60 control_ret60,
        ep.vol20 event_vol20,bp.vol20 control_vol20,
        ep.dd60 event_dd60,bp.dd60 control_dd60,
        ep.dist120 event_dist120,bp.dist120 control_dist120,
        ep.amount_ratio event_amount_ratio,bp.amount_ratio control_amount_ratio,
        ep.turn20 event_turn20,bp.turn20 control_turn20,
        abs(bp.ret20-ep.ret20)/20.0
        +abs(bp.ret60-ep.ret60)/40.0
        +abs(bp.vol20-ep.vol20)/2.0
        +abs(bp.dd60-ep.dd60)/25.0
        +abs(bp.amount_ratio-ep.amount_ratio)/1.0
        +abs(bp.turn20-ep.turn20)/5.0
        +abs(bp.dist120-ep.dist120)/35.0 distance
      FROM ev e
      JOIN x ep ON ep.code=e.code AND ep.rn=e.rn-1
      JOIN x b ON b.code=e.code AND b.rn BETWEEN e.rn-504 AND e.rn-253
      JOIN x bp ON bp.code=b.code AND bp.rn=b.rn-1
      WHERE b.rn>120 AND coalesce(b.st,'') NOT IN ('1','TRUE','T','Y','YES')
        AND NOT EXISTS (SELECT 1 FROM ev z WHERE z.code=b.code AND abs(z.rn-b.rn)<=120)
        AND bp.ret20 IS NOT NULL AND bp.ret60 IS NOT NULL AND bp.vol20 IS NOT NULL
    """)
    con.execute("""
      CREATE TEMP TABLE eligible_controls_long AS
      SELECT * FROM controls_long
      WHERE event_ret20 IS NOT NULL AND control_ret20 IS NOT NULL
        AND event_ret60 IS NOT NULL AND control_ret60 IS NOT NULL
        AND event_vol20 IS NOT NULL AND control_vol20 IS NOT NULL
        AND event_dd60 IS NOT NULL AND control_dd60 IS NOT NULL
        AND event_dist120 IS NOT NULL AND control_dist120 IS NOT NULL
        AND event_amount_ratio IS NOT NULL AND control_amount_ratio IS NOT NULL
        AND event_turn20 IS NOT NULL AND control_turn20 IS NOT NULL
    """)
    con.execute("""
      CREATE TEMP TABLE best_control_long AS
      SELECT * EXCLUDE(match_rank) FROM (
        SELECT *,row_number() OVER(
          PARTITION BY code,event_rn ORDER BY distance,control_rn DESC
        ) match_rank
        FROM eligible_controls_long
      ) WHERE match_rank=1
    """)
    long_candidate_count=con.execute("SELECT count(*) FROM controls_long").fetchone()[0]
    long_eligible_count=con.execute("SELECT count(*) FROM eligible_controls_long").fetchone()[0]
    long_candidate_event_count=con.execute(
      "SELECT count(DISTINCT code || '|' || cast(event_rn AS varchar)) FROM controls_long"
    ).fetchone()[0]
    long_eligible_event_count=con.execute(
      "SELECT count(DISTINCT code || '|' || cast(event_rn AS varchar)) FROM eligible_controls_long"
    ).fetchone()[0]
    long_rows=con.execute("""
      SELECT code,cast(event_date as varchar),cast(control_date as varchar),
        bar_distance,distance,event_future_max_up120,event_future_min_down120,event_future_bars120,
        control_max_up120,control_min_down120,control_future_bars120,
        event_ret20,control_ret20,event_ret60,control_ret60,event_vol20,control_vol20,
        event_dd60,control_dd60,event_dist120,control_dist120,
        event_amount_ratio,control_amount_ratio,event_turn20,control_turn20
      FROM best_control_long ORDER BY code,event_rn
    """).fetchall()
    long_controls_out=[dict(zip(control_cols,r)) for r in long_rows]
    long_match_diagnostics=match_quality_diagnostics(events,long_controls_out)
    # Merge overlapping forward candidate intervals into exploratory wave episodes.
    bycode={}
    for e in events: bycode.setdefault(e["code"],[]).append(e)
    episodes=[]
    for code,es in bycode.items():
      es.sort(key=lambda z:z["rn"])
      cur=None
      for e in es:
        end=e["rn"]+(120 if e["future_bars120"]==120 else int(e["future_bars120"] or 0))
        if cur is None or e["rn"]>cur["last_bar"]:
          if cur: episodes.append(cur)
          cur={"code":code,"start_date":e["signal_date"],"start_bar":e["rn"],"last_bar":end,"candidate_events":1,"trigger_types":[e["trigger_type"]]}
        else:
          cur["last_bar"]=max(cur["last_bar"],end);cur["candidate_events"]+=1
          if e["trigger_type"] not in cur["trigger_types"]:cur["trigger_types"].append(e["trigger_type"])
      if cur:episodes.append(cur)
    matched_event_keys={(c["code"],c["event_date"]) for c in controls_out}
    matched_events=[e for e in events if (e["code"],e["signal_date"]) in matched_event_keys]
    match_diagnostics=match_quality_diagnostics(events,controls_out)
    event_candidate_count=con.execute("SELECT count(DISTINCT code || '|' || cast(event_rn AS varchar)) FROM controls").fetchone()[0]
    eligible_event_count=con.execute("SELECT count(DISTINCT code || '|' || cast(event_rn AS varchar)) FROM eligible_controls").fetchone()[0]
    summary={
      "sampled_securities":100,"securities_with_candidates":len(bycode),
      "raw_trigger_sessions":raw_candidate_count,"candidate_events_after_120_bar_cooldown":len(events),
      "independent_forward_clusters":len(episodes),
      "matched_controls":len(controls_out),
      "control_candidate_rows":control_candidate_count,
      "eligible_complete_feature_pairs":eligible_control_count,
      "events_with_any_control_candidate":event_candidate_count,
      "events_with_any_eligible_control":eligible_event_count,
      "events_without_any_eligible_control":len(events)-eligible_event_count,
      "long_lookback_253_504_control_candidate_rows":long_candidate_count,
      "long_lookback_253_504_eligible_feature_pairs":long_eligible_count,
      "long_lookback_253_504_events_with_any_candidate":long_candidate_event_count,
      "long_lookback_253_504_events_with_any_eligible_control":long_eligible_event_count,
      "long_lookback_253_504_matched_controls":len(long_controls_out),
      "long_lookback_253_504_events_without_candidate":len(events)-long_candidate_event_count,
      "events_with_complete_60_bar_path":sum(e["future_bars60"]==60 for e in events),
      "events_with_complete_120_bar_path":sum(e["future_bars120"]==120 for e in events),
      "events_future_max_up_120_ge_50pct":sum((e["future_max_up120_pct"] or -1e9)>=50 for e in events if e["future_bars120"]==120),
      "events_future_max_up_120_ge_100pct":sum((e["future_max_up120_pct"] or -1e9)>=100 for e in events if e["future_bars120"]==120),
      "median_all_events_future_max_up120_pct":_median([e["future_max_up120_pct"] for e in events if e["future_bars120"]==120]),
      "median_matched_event_future_max_up120_pct":_median([e["future_max_up120_pct"] for e in matched_events if e["future_bars120"]==120]),
      "median_matched_control_future_max_up120_pct":_median([c["control_future_max_up120_pct"] for c in controls_out if c["control_future_bars120"]==120])
    }
    cluster_diagnostics=security_cluster_diagnostics(events,seed=20261218,bootstrap_reps=10000)
    report={
      "status":"exploratory_deepened_100_security_study_not_strategy_not_causal",
      "security_cluster_diagnostics":cluster_diagnostics,
      "method":{
        "sample":"same deterministic hash-selected 100 codes from pinned BaoStock daily dataset",
        "price_adjustment":"ASOF LEFT JOIN same-code back-adjust factor by dividendOperateDate <= bar date; fallback factor 1.0 retained and must be audited",
        "predictors":"all technical features use data through candidate/control session close only",
        "trigger_types":"BREAK_120_HIGH or BREAK_60_HIGH_MA_AMOUNT; the 60-day family requires MA20>MA60 and 5-session average amount >=1.2x 20-session average",
        "forward_path":"future maximum/minimum adjusted close over next 60/120 stock-traded bars; path drawdown proxy is future minimum vs entry, not peak-to-trough max drawdown",
        "controls":"one nearest earlier same-security non-trigger date 121-252 stock-traded bars before each event; both event and control matching features are frozen at the session BEFORE their respective signal dates; control outcomes start after the control date; fixed transparent scaling, not causal matching and no sector/market-state matching",
        "episodes":"raw trigger sessions retained in count; selected events use a 120-stock-traded-bar cooldown; overlapping 120-bar forward windows merged into exploratory clusters, not definitive start/end labels",
        "news_fundamentals":"not available in this batch; no policy/order/earnings attribution is inferred"
      },
      "limitations":[
        "hash sample is not stratified by industry, era, delisting status or market regime",
        "BaoStock historical universe may have survivorship and coverage gaps",
        "back-adjust factor semantics follow the existing market_engine causal rule (latest dividOperateDate <= session); missing factors fall back to 1.0 and are counted",
        "adjusted-close max/min path labels are not executable returns",
        "future minimum from entry is not peak-to-trough maximum drawdown",
        "control dates are earlier same-security proximity controls, not fully propensity-matched causal controls; primary controls use 121-252 stock-traded bars of lookback, with a separately reported 253-504-bar sensitivity; matching features use the prior session and outcomes start after the pseudo-signal date",
        "120-session high breakout and 60-session high + MA20>MA60 + amount confirmation are distinct; selected event dates use a transparent 120-stock-traded-bar cooldown",
        "no PIT news, filings, industry supply-demand, earnings expectation baseline or institutional-flow evidence included",
        "no trading costs, fill rules, T+1, limit-up/down, suspensions beyond stock-traded bars, delisting liquidation or portfolio simulation"
      ],
      "data_quality":{"valid_tradable_bars":factor_total_bar_count,"bars_missing_back_adjust_factor":factor_missing_bar_count,"raw_sample_ohlc_inconsistent_rows":raw_ohlc_invalid_count,"back_adjust_factor_missing_rate_pct":round(factor_missing_bar_count/factor_total_bar_count*100,4) if factor_total_bar_count else None},
      "summary":summary,"match_diagnostics":match_diagnostics,
      "long_lookback_253_504_match_diagnostics":long_match_diagnostics,
      "events":events,"matched_controls":controls_out,
      "long_lookback_253_504_matched_controls":long_controls_out,
      "candidate_clusters":episodes
    }
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    Path(output).write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False))
    con.close()

if __name__=="__main__":
 p=argparse.ArgumentParser()
 p.add_argument("--daily",required=True);p.add_argument("--factors",required=True);p.add_argument("--output",required=True)
 a=p.parse_args();main(a.daily,a.factors,a.output)
