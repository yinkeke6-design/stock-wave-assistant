#!/usr/bin/env python3
"""Stock selection inside point-in-time industry turn/leadership signals."""
import argparse, json
from pathlib import Path
import duckdb

def stat(xs):
    xs=sorted(float(x) for x in xs if x is not None)
    if not xs:return {"n":0,"mean_net_pct":None,"median_net_pct":None,"win_pct":None}
    n=len(xs)
    lo,hi=xs[int((n-1)*0.05)],xs[int((n-1)*0.95)]
    wins=[min(hi,max(lo,x)) for x in xs]
    return {"n":n,"mean_net_pct":round(sum(xs)/n*100,3),
      "winsorized_mean_pct":round(sum(wins)/n*100,3),
      "median_net_pct":round((xs[(n-1)//2]+xs[n//2])/2*100,3),
      "win_pct":round(sum(x>0 for x in xs)/n*100,2)}

def main(a):
    q=lambda x:str(x).replace("'","''")
    db=duckdb.connect()
    db.execute("SET threads=2")
    db.execute("SET memory_limit='6GB'")
    db.execute("SET temp_directory='/tmp/duckdb-stock-picks'")
    db.execute(f"""CREATE VIEW raw AS SELECT CAST(date AS DATE) d,code,
      TRY_CAST(open AS DOUBLE) op,TRY_CAST(high AS DOUBLE) hi,
      TRY_CAST(low AS DOUBLE) lo,TRY_CAST(close AS DOUBLE) cl,
      TRY_CAST(amount AS DOUBLE) amount,CAST(isST AS VARCHAR) st,
      CAST(tradestatus AS VARCHAR) ts
      FROM read_csv('{q(a.daily)}',header=true,all_varchar=true)""")
    db.execute(f"""CREATE VIEW fac AS SELECT code,CAST(dividOperateDate AS DATE) fd,
      TRY_CAST(backAdjustFactor AS DOUBLE) f FROM read_csv('{q(a.factors)}',
      header=true,all_varchar=true) WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0""")
    db.execute("""CREATE VIEW b AS SELECT r.d,r.code,r.op*COALESCE(f.f,1) op,
      r.cl*COALESCE(f.f,1) cl,r.amount
      FROM raw r ASOF LEFT JOIN fac f ON r.code=f.code AND r.d>=f.fd
      WHERE r.cl>0 AND r.op>0 AND r.amount>0 AND r.ts='1'
      AND LOWER(COALESCE(r.st,'')) NOT IN ('1','true')""")
    db.execute(f"""CREATE VIEW m0 AS SELECT CAST(snapshot_date AS DATE) snap,code,industry
      FROM read_csv('{q(a.industry_glob)}',header=true,all_varchar=true,union_by_name=true)
      WHERE industryClassification='证监会行业分类' AND industry IS NOT NULL
      AND trim(industry)<>'' AND TRY_CAST(updateDate AS DATE)<=TRY_CAST(snapshot_date AS DATE)""")
    db.execute("""CREATE VIEW m AS SELECT *,LEAD(snap) OVER(PARTITION BY code ORDER BY snap) ns FROM m0""")
    db.execute("""CREATE VIEW s0 AS SELECT *,cl/LAG(cl,5) OVER(PARTITION BY code ORDER BY d)-1 r5,
      cl/LAG(cl,20) OVER(PARTITION BY code ORDER BY d)-1 r20,
      amount/NULLIF(AVG(amount) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),0) ar,
      LEAD(op,1) OVER(PARTITION BY code ORDER BY d) next_op,
      LEAD(cl,1) OVER(PARTITION BY code ORDER BY d) next_cl,
      LEAD(cl,3) OVER(PARTITION BY code ORDER BY d) next_cl3,
      LEAD(cl,5) OVER(PARTITION BY code ORDER BY d) next_cl5,
      LEAD(d,5) OVER(PARTITION BY code ORDER BY d) d5
      FROM b""")
    db.execute("""CREATE VIEW s AS SELECT x.*,m.industry FROM s0 x JOIN m
      ON x.code=m.code AND x.d>m.snap AND (m.ns IS NULL OR x.d<=m.ns)
      WHERE r5 IS NOT NULL AND r20 IS NOT NULL AND ar IS NOT NULL""")
    # Rebuild industry signals only from information available at the signal close.
    db.execute("""CREATE VIEW iday AS SELECT d,industry,COUNT(*) n,AVG(cl/LAG(cl) OVER(PARTITION BY code ORDER BY d)-1) dummy
      FROM s GROUP BY d,industry""".replace(",AVG(cl/LAG(cl) OVER(PARTITION BY code ORDER BY d)-1) dummy",""))
    db.execute("""CREATE VIEW ir AS SELECT d,industry,COUNT(*) n,
      AVG(r5) sr5,AVG(r20) sr20,
      AVG(CASE WHEN r5>0 THEN 1.0 ELSE 0.0 END) breadth
      FROM s GROUP BY d,industry HAVING COUNT(*)>=20""")
    db.execute("""CREATE VIEW market AS SELECT d,AVG(r5) mr5,AVG(r20) mr20,
      AVG(CASE WHEN r20>0 THEN 1.0 ELSE 0.0 END) mb FROM s GROUP BY d""")
    db.execute("""CREATE VIEW signals AS WITH z AS (SELECT i.*,m.mr5,m.mr20,m.mb,
      LAG(i.sr5-m.mr5) OVER(PARTITION BY i.industry ORDER BY i.d) p5
      FROM ir i JOIN market m USING(d)),
      t AS (SELECT *,CASE WHEN sr20-mr20>=.03 AND sr5-mr5>0 AND breadth>=.55 THEN 'leader'
      WHEN sr5-mr5>=.02 AND sr20-mr20<=0 AND breadth>=.55 THEN 'early_turn' END typ
      FROM z),
      c AS (SELECT *,LAG(typ) OVER(PARTITION BY industry ORDER BY d) prev FROM t)
      SELECT d,industry,typ,CASE WHEN mb>=.55 AND mr20>0 THEN 'risk_on'
      WHEN mb<.45 OR mr20<0 THEN 'risk_off' ELSE 'mixed' END regime
      FROM c WHERE typ IS NOT NULL AND typ IS DISTINCT FROM prev""")
    # Each signal's constituents are ranked cross-sectionally using only signal-day data.
    db.execute("""CREATE VIEW picks AS WITH x AS (SELECT s.*,g.typ,g.regime,
      PERCENT_RANK() OVER(PARTITION BY s.d,s.industry ORDER BY s.r20) p20,
      PERCENT_RANK() OVER(PARTITION BY s.d,s.industry ORDER BY s.r5) p5,
      PERCENT_RANK() OVER(PARTITION BY s.d,s.industry ORDER BY s.ar) pa,
      s.next_op entry,s.next_cl c1,s.next_cl3 c3,s.next_cl5 c5
      FROM s JOIN signals g ON s.d=g.d AND s.industry=g.industry)
      SELECT *,CASE WHEN p20>=.8 AND p5>=.6 THEN 'leader'
        WHEN p20>=.4 AND p20<.8 THEN 'follower'
        ELSE 'laggard' END bucket,
      CASE WHEN pa>=.8 THEN 'amount_high'
        WHEN pa<=.2 THEN 'amount_low'
        ELSE 'amount_mid' END amount_bucket,
      CASE WHEN entry>0 THEN c1/entry-1-.003 END net1,
      CASE WHEN entry>0 THEN c3/entry-1-.003 END net3,
      CASE WHEN entry>0 THEN c5/entry-1-.003 END net5
      FROM x WHERE entry>0""")
    rows=db.execute("SELECT typ,regime,bucket,amount_bucket,d,code,net1,net3,net5,ar,p20,p5,pa FROM picks").fetchall()
    cols=["signal_type","regime","bucket","amount_bucket","date","code","net1","net3","net5","amount_ratio","rank20","rank5","rank_amount"]
    data=[dict(zip(cols,r)) for r in rows]
    # Same-date equal-weight benchmark from the same eligible stock universe.
    # Benchmark must use the full eligible daily universe, not the industry-membership
    # subset in s. Keep it separate from signal constituents to avoid universe leakage.
    bench_rows=db.execute("""WITH f AS (SELECT d,
      LEAD(op,1) OVER(PARTITION BY code ORDER BY d) entry,
      LEAD(cl,5) OVER(PARTITION BY code ORDER BY d) exit5 FROM b)
      SELECT d,AVG(exit5/entry-1-.003) FROM f
      WHERE entry>0 AND exit5>0 GROUP BY d""").fetchall()
    benchmark={str(d):float(v) for d,v in bench_rows if v is not None}
    for x in data:
      x["net5_excess"] = (x["net5"]-benchmark[str(x["date"])]) if x["net5"] is not None and str(x["date"]) in benchmark else None
    unique={}
    for x in data:
      key=(x["signal_type"],str(x["date"]),x["code"])
      score=(float(x["rank20"] or -1),float(x["rank_amount"] or -1),float(x["rank5"] or -1))
      if key not in unique or score>unique[key][0]: unique[key]=(score,x)
    dedup_data=[v[1] for v in unique.values()]
    out={}
    for typ in ("leader","early_turn"):
      out[typ]={}
      for bucket in ("leader","follower","laggard"):
        sub=[x for x in data if x["signal_type"]==typ and x["bucket"]==bucket]
        out[typ][bucket]={"net_1d":stat([x["net1"] for x in sub]),
          "net_3d":stat([x["net3"] for x in sub]),"net_5d":stat([x["net5"] for x in sub]),
          "net_5d_excess_vs_same_day_market":stat([x["net5_excess"] for x in sub])}
    regimes={}
    for reg in ("risk_on","mixed","risk_off"):
      for bucket in ("leader","follower","laggard"):
        sub=[x for x in data if x["regime"]==reg and x["bucket"]==bucket]
        regimes[reg+"_"+bucket]={"net_5d":stat([x["net5"] for x in sub])}
    amount_slices={}
    for ab in ("amount_low","amount_mid","amount_high"):
      sub=[x for x in data if x["signal_type"]=="early_turn" and x["bucket"]=="follower" and x["amount_bucket"]==ab]
      amount_slices[ab]={"net_5d":stat([x["net5"] for x in sub]),
        "net_5d_excess_vs_same_day_market":stat([x["net5_excess"] for x in sub])}
    amount_periods={}
    for name,lo,hi in [("validation_2021_2023","2021-01-01","2024-01-01"),
      ("oos_2024_plus","2024-01-01","9999-12-31")]:
      for ab in ("amount_low","amount_mid","amount_high"):
        sub=[x for x in data if lo<=str(x["date"])<hi and x["signal_type"]=="early_turn" and x["bucket"]=="follower" and x["amount_bucket"]==ab]
        amount_periods[name+"_"+ab]={"net_5d":stat([x["net5"] for x in sub]),
          "net_5d_excess_vs_same_day_market":stat([x["net5_excess"] for x in sub])}
    dedup_amount_periods={}
    for name,lo,hi in [("validation_2021_2023","2021-01-01","2024-01-01"),("oos_2024_plus","2024-01-01","9999-12-31")]:
      for ab in ("amount_low","amount_mid","amount_high"):
        sub=[x for x in dedup_data if lo<=str(x["date"])<hi and x["signal_type"]=="early_turn" and x["bucket"]=="follower" and x["amount_bucket"]==ab]
        dedup_amount_periods[name+"_"+ab]={"net_5d":stat([x["net5"] for x in sub]),"net_5d_excess_vs_same_day_market":stat([x["net5_excess"] for x in sub])}
    dedup_amount_years={}
    for year in range(2021,2027):
      lo=str(year)+"-01-01"; hi=str(year+1)+"-01-01"
      for ab in ("amount_low","amount_mid","amount_high"):
        sub=[x for x in dedup_data if lo<=str(x["date"])<hi and x["signal_type"]=="early_turn" and x["bucket"]=="follower" and x["amount_bucket"]==ab]
        dedup_amount_years[str(year)+"_"+ab]={"net_5d":stat([x["net5"] for x in sub]),"net_5d_excess_vs_same_day_market":stat([x["net5_excess"] for x in sub])}
    periods={}
    for name,lo,hi in [("train_2007_2020","2007-01-01","2021-01-01"),
      ("validation_2021_2023","2021-01-01","2024-01-01"),("oos_2024_plus","2024-01-01","9999-12-31")]:
      for typ in ("leader","early_turn"):
       for bucket in ("leader","follower","laggard"):
        sub=[x for x in data if lo<=str(x["date"])<hi and x["signal_type"]==typ and x["bucket"]==bucket]
        periods[name+"_"+typ+"_"+bucket]={"net_5d":stat([x["net5"] for x in sub]),
          "net_5d_excess_vs_same_day_market":stat([x["net5_excess"] for x in sub])}
    report={"schema_version":1,"title":"行业信号内个股领涨/跟随/滞后分层测试",
      "method":"行业信号收盘后，按当日个股5/20日收益率与成交额相对过去20日均值排名；次日开盘入场，次日/3日/5日收盘退出；每笔往返成本统一扣0.30%。新增同日同样本市场基准超额收益及5%-95%缩尾均值，降低极端值对均值的误导。",
      "warning":"研究筛选而非实盘策略。开盘成交按可成交假设近似；未建模涨跌停无法成交、滑点分布、停牌退市完整性和组合重叠。",
      "universe":{"rows":len(data),"unique_security_date_type_rows":len(dedup_data),"duplicate_security_date_type_rows":len(data)-len(dedup_data),"signal_industry_pairs":db.execute("SELECT COUNT(*) FROM signals").fetchone()[0]},
      "selection":out,"market_regimes":regimes,"periods":periods,
      "early_turn_follower_amount_slices":amount_slices,
      "early_turn_follower_amount_periods":amount_periods,
      "deduplicated_early_turn_follower_amount_periods":dedup_amount_periods,
      "deduplicated_early_turn_follower_amount_by_year":dedup_amount_years,
      "deduplication_rule":"For repeated same-security, same-date, same-signal-type candidates across industry memberships, retain highest within-industry 20-session rank, tie-break by amount rank then 5-session rank. Raw results remain unchanged.",
      "benchmark":"基准从全市场有效日线表b计算，不再局限于行业快照成员；对符合当前数据筛选的股票等权，按每只股票有效行情序列取次日开盘至第5条有效行情收盘并扣除相同0.30%成本。仍未严格处理停牌跨日、涨跌停及无法成交，不能视为严格交易日可执行基准。"}
    Path(a.output).parent.mkdir(parents=True,exist_ok=True)
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"universe":report["universe"],"selection":out,"oos":{k:v for k,v in periods.items() if k.startswith("oos_")}},ensure_ascii=False))
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--daily",required=True);p.add_argument("--factors",required=True);p.add_argument("--industry-glob",required=True);p.add_argument("--output",default="research-output/stock-selection.json");main(p.parse_args())
