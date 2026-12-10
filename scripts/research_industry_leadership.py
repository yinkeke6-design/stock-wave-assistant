#!/usr/bin/env python3
"""Point-in-time industry leadership predictive research (not a live strategy)."""
import argparse,json
from pathlib import Path
import duckdb

def stats(rows,key):
    v=sorted(float(r[key]) for r in rows if r[key] is not None)
    if not v:return {"n":0,"mean_pct":None,"median_pct":None,"positive_pct":None}
    n=len(v)
    return {"n":n,"mean_pct":round(sum(v)/n*100,3),
            "median_pct":round((v[(n-1)//2]+v[n//2])/2*100,3),
            "positive_pct":round(sum(x>0 for x in v)/n*100,2)}

def run(daily,factors,industry_glob,out):
    q=lambda x:str(x).replace("'","''")
    db=duckdb.connect()
    db.execute("SET threads=2")
    db.execute("SET memory_limit='6GB'")
    db.execute("SET temp_directory='/tmp/duckdb-industry-spill'")
    db.execute(f"""CREATE VIEW raw AS SELECT CAST(date AS DATE) d,code,
      TRY_CAST(open AS DOUBLE) ro,TRY_CAST(high AS DOUBLE) rh,
      TRY_CAST(low AS DOUBLE) rl,TRY_CAST(close AS DOUBLE) rc,
      TRY_CAST(amount AS DOUBLE) amount,CAST(isST AS VARCHAR) st,
      CAST(tradestatus AS VARCHAR) ts
      FROM read_csv('{q(daily)}',header=true,all_varchar=true)""")
    db.execute(f"""CREATE VIEW factors AS SELECT code,CAST(dividOperateDate AS DATE) fd,
      TRY_CAST(backAdjustFactor AS DOUBLE) factor FROM read_csv('{q(factors)}',
      header=true,all_varchar=true) WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0""")
    db.execute("""CREATE VIEW bars AS SELECT r.d,r.code,r.ro*COALESCE(f.factor,1) o,
      r.rh*COALESCE(f.factor,1) h,r.rl*COALESCE(f.factor,1) l,
      r.rc*COALESCE(f.factor,1) c,r.amount
      FROM raw r ASOF LEFT JOIN factors f ON r.code=f.code AND r.d>=f.fd
      WHERE r.rc>0 AND r.ro>0 AND r.rh>0 AND r.rl>0 AND r.amount>0
      AND r.ts='1' AND LOWER(COALESCE(r.st,'')) NOT IN ('1','true')""")
    # Membership only becomes usable after the snapshot close. The prior
    # snapshot remains in force through the next snapshot date.
    db.execute(f"""CREATE VIEW mem0 AS SELECT CAST(snapshot_date AS DATE) snap,
      code,industry FROM read_csv('{q(industry_glob)}',header=true,
      all_varchar=true,union_by_name=true)
      WHERE industry IS NOT NULL AND trim(industry)<>''
      AND industryClassification='证监会行业分类'
      AND TRY_CAST(updateDate AS DATE)<=TRY_CAST(snapshot_date AS DATE)""")
    db.execute("""CREATE VIEW mem AS SELECT snap,code,industry,
      LEAD(snap) OVER(PARTITION BY code ORDER BY snap) next_snap FROM mem0""")
    db.execute("""CREATE VIEW stock AS SELECT d,code,c,amount,
      c/LAG(c) OVER(PARTITION BY code ORDER BY d)-1 ret,
      amount/NULLIF(AVG(amount) OVER(PARTITION BY code ORDER BY d
      ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),0) amount_ratio,
      AVG(c) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
      COUNT(*) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) n60
      FROM bars""")
    db.execute("""CREATE VIEW mapped AS SELECT s.*,m.industry FROM stock s
      JOIN mem m ON s.code=m.code AND s.d>m.snap
      AND (m.next_snap IS NULL OR s.d<=m.next_snap)
      WHERE s.ret IS NOT NULL AND s.ret>-.95 AND s.ret<5""")
    db.execute("""CREATE VIEW iday AS WITH a AS (
      SELECT d,industry,COUNT(*) n,AVG(ret) sr,
      AVG(CASE WHEN ret>0 THEN 1.0 ELSE 0.0 END) breadth,AVG(amount_ratio) ar
      FROM mapped GROUP BY d,industry HAVING COUNT(*)>=5),
      m AS (SELECT d,AVG(ret) mr,
      AVG(CASE WHEN c>ma60 THEN 1.0 ELSE 0.0 END) mb
      FROM stock WHERE ret IS NOT NULL AND ret>-.95 AND ret<5
      AND n60>=60 GROUP BY d)
      SELECT a.*,m.mr,m.mb FROM a JOIN m USING(d)""")
    db.execute("""CREATE VIEW roll AS SELECT *,
      EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 4 PRECEDING AND CURRENT ROW))-1 s5,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 4 PRECEDING AND CURRENT ROW))-1 m5,
      EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 9 PRECEDING AND CURRENT ROW))-1 s10,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 9 PRECEDING AND CURRENT ROW))-1 m10,
      EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))-1 s20,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))-1 m20,
      AVG(breadth) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) b5,
      AVG(mb) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) market_b5,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))-1 market_r20,
      COUNT(*) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) n20 FROM iday""")
    rows=db.execute("""WITH qualified AS (
      SELECT *,
        CASE WHEN n20>=20 AND s20-m20>=.03 AND s10-m10>0
          AND s5-m5>0 AND b5>=.55 THEN 'leader_continuation'
        WHEN n20>=20 AND s5-m5>=.02 AND s10-m10>0
          AND s20-m20<=0 AND b5>=.55 THEN 'early_turn'
        ELSE NULL END signal_type
      FROM roll),
      crossed AS (SELECT *,LAG(signal_type) OVER(PARTITION BY industry ORDER BY d) prior_type
        FROM qualified),
      sig AS (SELECT *,s5-m5 e5,s10-m10 e10,s20-m20 e20,
        ROW_NUMBER() OVER(PARTITION BY signal_type,d ORDER BY s5-m5 DESC,b5 DESC,n DESC) rk
        FROM crossed WHERE signal_type IS NOT NULL AND signal_type IS DISTINCT FROM prior_type),
      f AS (SELECT industry,d,
      EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 1 FOLLOWING AND 1 FOLLOWING))-1 r1,
      EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING))-1 r3,
      EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 1 FOLLOWING AND 5 FOLLOWING))-1 r5,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 1 FOLLOWING AND 1 FOLLOWING))-1 m1,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING))-1 m3,
      EXP(SUM(LN(GREATEST(.000001,1+mr))) OVER(PARTITION BY industry ORDER BY d
        ROWS BETWEEN 1 FOLLOWING AND 5 FOLLOWING))-1 m5,
      LEAD(d,5) OVER(PARTITION BY industry ORDER BY d) d5 FROM iday)
      SELECT s.signal_type,s.d,s.industry,s.n,s.e5,s.e10,s.e20,s.b5,s.ar,
        s.market_b5,s.market_r20,
        CASE WHEN s.market_b5>=.55 AND s.market_r20>0 THEN 'risk_on'
             WHEN s.market_b5<.45 OR s.market_r20<0 THEN 'risk_off'
             ELSE 'mixed' END market_regime,
        f.r1,f.r3,f.r5,f.m1,f.m3,f.m5,
        f.r1-f.m1 x1,f.r3-f.m3 x3,f.r5-f.m5 x5
      FROM sig s JOIN f USING(industry,d) WHERE s.rk<=3 AND f.d5 IS NOT NULL
      ORDER BY s.signal_type,s.d,s.rk""").fetchall()
    keys=["signal_type","signal_date","industry","stocks","excess_5d","excess_10d","excess_20d",
          "breadth_5d","amount_ratio","market_breadth_5d","market_20d_return",
          "market_regime","forward_1d","forward_3d","forward_5d",
          "market_forward_1d","market_forward_3d","market_forward_5d",
          "excess_forward_1d","excess_forward_3d","excess_forward_5d"]
    samples=[]
    for row in rows:
        x={}
        for k,v in zip(keys,row):
            if k in ("signal_type","signal_date","industry","market_regime"): x[k]=str(v)
            elif k=="stocks": x[k]=int(v) if v is not None else None
            else: x[k]=round(float(v),7) if v is not None else None
        samples.append(x)
    overall={f"forward_{n}d":stats(samples,f"forward_{n}d") for n in (1,3,5)}
    overall.update({f"excess_forward_{n}d":stats(samples,f"excess_forward_{n}d") for n in (1,3,5)})
    signal_types={}
    for signal_type in ("leader_continuation","early_turn"):
        sub=[x for x in samples if x["signal_type"]==signal_type]
        signal_types[signal_type]={"signals":len(sub),
          **{f"forward_{n}d":stats(sub,f"forward_{n}d") for n in (1,3,5)},
          **{f"excess_forward_{n}d":stats(sub,f"excess_forward_{n}d") for n in (1,3,5)}}
    regimes={}
    for regime in ("risk_on","mixed","risk_off"):
        sub=[x for x in samples if x["market_regime"]==regime]
        regimes[regime]={"signals":len(sub),
          **{f"forward_{n}d":stats(sub,f"forward_{n}d") for n in (1,3,5)},
          "excess_forward_5d":stats(sub,"excess_forward_5d")}
    periods={}
    for name,lo,hi in [("train_2007_2020","2007-01-01","2021-01-01"),
      ("validation_2021_2023","2021-01-01","2024-01-01"),
      ("oos_2024_plus","2024-01-01","9999-12-31")]:
        sub=[x for x in samples if lo<=x["signal_date"]<hi]
        periods[name]={"signals":len(sub),
          **{f"forward_{n}d":stats(sub,f"forward_{n}d") for n in (1,3,5)},
          "excess_forward_5d":stats(sub,"excess_forward_5d")}
    period_regimes={}
    for period,lo,hi in [("train_2007_2020","2007-01-01","2021-01-01"),
      ("validation_2021_2023","2021-01-01","2024-01-01"),
      ("oos_2024_plus","2024-01-01","9999-12-31")]:
        for regime in ("risk_on","mixed","risk_off"):
            sub=[x for x in samples if lo<=x["signal_date"]<hi and x["market_regime"]==regime]
            period_regimes[f"{period}_{regime}"]={"signals":len(sub),
              "forward_5d":stats(sub,"forward_5d"),
              "market_forward_5d":stats(sub,"market_forward_5d"),
              "excess_forward_5d":stats(sub,"excess_forward_5d")}
    period_signal_types={}
    for period,lo,hi in [("train_2007_2020","2007-01-01","2021-01-01"),
      ("validation_2021_2023","2021-01-01","2024-01-01"),
      ("oos_2024_plus","2024-01-01","9999-12-31")]:
        for signal_type in ("leader_continuation","early_turn"):
            sub=[x for x in samples if lo<=x["signal_date"]<hi and x["signal_type"]==signal_type]
            period_signal_types[f"{period}_{signal_type}"]={"signals":len(sub),
              "forward_5d":stats(sub,"forward_5d"),
              "excess_forward_5d":stats(sub,"excess_forward_5d")}
    years={}
    for y in sorted({x["signal_date"][:4] for x in samples}):
        sub=[x for x in samples if x["signal_date"].startswith(y)]
        years[y]={"signals":len(sub),"forward_5d":stats(sub,"forward_5d"),
          "excess_forward_5d":stats(sub,"excess_forward_5d")}
    ds=db.execute("SELECT COUNT(*),COUNT(DISTINCT code),MIN(d),MAX(d) FROM bars").fetchone()
    ms=db.execute("SELECT COUNT(*),COUNT(DISTINCT industry),MIN(snap),MAX(snap) FROM mem0").fetchone()
    db.close()
    report={"schema_version":1,"method":"Previous monthly industry snapshot; updateDate<=snapshot date; equal-weight sector daily returns; top-three sector leadership signals; forward 1/3/5-session sector returns.",
      "warning":"Predictive discovery only, NOT an executable trading strategy. No stock-level portfolio simulation, fees, slippage, or complete survivorship-free universe.",
      "data":{"daily_rows":ds[0],"daily_codes":ds[1],"first_date":str(ds[2]),"last_date":str(ds[3]),
      "membership_rows":ms[0],"industries":ms[1],"first_snapshot":str(ms[2]),"last_snapshot":str(ms[3])},
      "signal_rule":"20-session sector excess >=3%; 10-session and 5-session excess positive; 5-session constituent breadth >=55%; at least 20 observations; top 3 sectors per day.",
      "overall":{"signals":len(samples),**overall},"signal_types":signal_types,
      "market_regimes":regimes,"periods":periods,
      "period_signal_types":period_signal_types,
      "period_market_regimes":period_regimes,"by_year":years,"sample":samples[:1000]}
    Path(out).parent.mkdir(parents=True,exist_ok=True);Path(out).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--daily",required=True);p.add_argument("--factors",required=True)
    p.add_argument("--industry-glob",required=True);p.add_argument("--output",default="research-output/industry-leadership.json")
    a=p.parse_args();r=run(a.daily,a.factors,a.industry_glob,a.output)
    print(json.dumps({"data":r["data"],"overall":r["overall"],"periods":r["periods"]},ensure_ascii=False,indent=2))
