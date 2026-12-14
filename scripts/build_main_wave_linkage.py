#!/usr/bin/env python3
"""Build an auditable point-in-time policy/news -> industry -> issuer -> price linkage.

This is a linkage dataset builder, not a trading strategy. It never creates a buy signal.
"""
from __future__ import annotations
import argparse, csv, gzip, json, re, glob, hashlib
from collections import defaultdict
from datetime import date
from pathlib import Path

SECTORS = {
 "semiconductor": {"event":["半导体","芯片","集成电路","晶圆","封装测试"],"industry":["半导体","集成电路","电子元件","电子器件"]},
 "ai_compute": {"event":["人工智能","大模型","生成式AI","算力","数据中心","云计算"],"industry":["数据中心","互联网数据服务","通信设备制造","计算机设备制造"]},
 "robot": {"event":["机器人","具身智能","工业机器人","人形机器人"],"industry":["工业机器人","机器人","自动化设备"]},
 "new_energy": {"event":["储能","光伏","风电","氢能","动力电池"],"industry":["电池制造","光伏设备","风电设备","储能设备"]},
 "low_altitude": {"event":["低空经济","低空飞行","无人机","eVTOL"],"industry":["航空航天器","航空装备制造","无人机制造","通用航空","低空经济","空管设备"]},
 "commercial_space": {"event":["商业航天","卫星互联网","卫星","火箭"],"industry":["航空航天器","航天器","卫星通信","航空装备"]},
 "auto": {"event":["新能源汽车","智能网联汽车","自动驾驶"],"industry":["汽车零部件","汽车整车"]},
 "medicine": {"event":["创新药","生物医药","医疗器械","生物制药"],"industry":["医疗仪器","医疗器械","生物药品"]},
 "consumer": {"event":["家电"],"industry":["家用电器"]},
 "power_grid": {"event":["电网","核电","电力设备"],"industry":["电力供应","电网设备","输配电及控制设备","电力设备制造"]},
 "water_resources": {"event":["水利","节水","水库大坝","水资源","灌溉"],"industry":["水利工程","节水设备","灌溉设备","水务","水处理","供水","水利管理"]},
}

def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()

def day_of(value):
    m=re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})",str(value or ""))
    if not m: return ""
    try: return date(int(m.group(1)),int(m.group(2)),int(m.group(3))).isoformat()
    except ValueError: return ""

def event_sector_evidence(text):
    t=clean(text)
    return {key:[w for w in rule["event"] if w in t]
            for key,rule in SECTORS.items() if any(w in t for w in rule["event"])}

def event_sectors(text):
    return list(event_sector_evidence(text))

def load_events(archive_dir):
    events={}
    for path in sorted(Path(archive_dir).glob("*.json.gz")):
        try:
            with gzip.open(path,"rt",encoding="utf-8") as f: snap=json.load(f)
        except Exception: continue
        snap_id=str(snap.get("snapshot_id") or path.stem)
        sources=snap.get("sources") or {}
        for source_name in ("policy","news","announcements"):
            payload=(sources.get(source_name) or {}).get("payload") or {}
            items=payload.get("items") or []
            for item in items:
                title=clean(item.get("title") or "")
                summary=clean(item.get("summary") or item.get("answer") or "")
                published=day_of(item.get("publishedAt") or item.get("date") or item.get("pubtime") or "")
                if not published or len(title)<4: continue
                code=clean(item.get("code") or "")
                if code and code.isdigit() and len(code)==6:
                    code=("sh." if code[0]=="6" else "sz.")+code
                sector_evidence=event_sector_evidence(title)
                sectors=list(sector_evidence)
                if not code and not sectors: continue
                key=(source_name,published,code,title)
                events[key]={"event_id":f"{source_name}:{published}:{code}:{hashlib.sha1(title.encode('utf-8')).hexdigest()[:12]}",
                    "event_type":source_name,"event_date":published,"title":title,
                    "summary":summary[:240],"source":clean(item.get("source") or source_name),
                    "source_url":clean(item.get("url") or ""),"code":code,
                    "sectors":sectors,"sector_evidence":sector_evidence,"snapshot_id":snap_id}
    return list(events.values())

def load_industries(paths):
    snapshots=defaultdict(dict)
    for name in paths:
        with gzip.open(name,"rt",newline="",encoding="utf-8") as f:
            for row in csv.DictReader(f):
                snap=day_of(row.get("snapshot_date"))
                code=clean(row.get("code"))
                if snap and code:
                    snapshots[snap][code]={"name":clean(row.get("code_name")),
                        "industry":clean(row.get("industry")),
                        "classification":clean(row.get("industryClassification"))}
    return snapshots

def asof_industry(snapshots, code, event_date):
    for snap in sorted((x for x in snapshots if x<=event_date),reverse=True):
        if code in snapshots[snap]: return snap,snapshots[snap][code]
    return "",None

def prior_price_status(feature_date, event_date, history_n):
    return "available_prior_session" if feature_date and feature_date < event_date and (history_n or 0) >= 20 else "stale_or_incomplete"

def run(archive_dir, industry_glob, daily_path, output):
    import duckdb
    events=load_events(archive_dir)
    industry_files=sorted(glob.glob(industry_glob,recursive=True))
    if not industry_files: raise RuntimeError("No point-in-time industry CSV shards found")
    snapshots=load_industries(industry_files)
    edges=[]
    for event in events:
        code=event["code"]
        if code:
            snap,issuer=asof_industry(snapshots,code,event["event_date"])
            edges.append({**event,"linked_code":code,"linked_name":(issuer or {}).get("name",""),
                "industry_snapshot_date":snap,"industry":(issuer or {}).get("industry",""),
                "link_method":"issuer_code_exact","link_confidence":"identity_exact" if issuer else "issuer_code_only",\n                "beneficiary_status":"unverified_requires_business_evidence"})
            continue
        snap_date=max((x for x in snapshots if x<=event["event_date"]),default="")
        if not snap_date: continue
        for member_code,issuer in snapshots[snap_date].items():
            industry=issuer["industry"]
            matched={sector:[alias for alias in SECTORS[sector]["industry"] if alias in industry]
                for sector in event["sectors"]}
            matched={sector:aliases for sector,aliases in matched.items() if aliases}
            if matched:
                evidence={sector:event.get("sector_evidence",{}).get(sector,[]) for sector in matched}
                edges.append({**event,"linked_code":member_code,"linked_name":issuer["name"],
                    "industry_snapshot_date":snap_date,"industry":industry,
                    "link_method":"event_sector_to_pit_industry","link_confidence":"sector_proxy_unverified",
                    "matched_sectors":list(matched),"matched_industry_aliases":matched,
                    "matched_event_terms":evidence,
                    "link_warning":"Industry proxy only; issuer-level product/order/revenue exposure is not verified."})
    if not edges: raise RuntimeError("No event-to-issuer edges; inspect archive and industry schemas")
    con=duckdb.connect()
    con.execute("SET threads=2")
    d=str(Path(daily_path).resolve()).replace("'","''")
    con.execute(f"""
      CREATE TEMP TABLE bars AS
      SELECT trim(code) code, CAST(date AS DATE) d,
        TRY_CAST(pctChg AS DOUBLE) pct,
        TRY_CAST(amount AS DOUBLE) amount,
        TRY_CAST(turn AS DOUBLE) turn,
        TRY_CAST(high AS DOUBLE) high,
        TRY_CAST(low AS DOUBLE) low,
        TRY_CAST(close AS DOUBLE) close_px,
        trim(CAST(tradestatus AS VARCHAR)) ts
      FROM read_csv_auto('{d}',header=true,compression='gzip',all_varchar=true)
      WHERE TRY_CAST(pctChg AS DOUBLE) IS NOT NULL
        AND TRY_CAST(amount AS DOUBLE)>=0
        AND trim(CAST(tradestatus AS VARCHAR))='1'
    """)
    con.execute("""CREATE TEMP TABLE features_base AS
      SELECT code,d,pct,amount,turn,high,low,close_px,
        avg(pct) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) avg_pct_20,
        avg(amount) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) amount_5,
        avg(amount) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) amount_20,
        count(*) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) n20,
        sum(amount * CASE WHEN high>low THEN (close_px-low)/(high-low) ELSE 0.5 END)
          OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW)
          / NULLIF(sum(amount) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),0)
          AS money_flow_proxy_20,
        stddev_samp(pct) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) vol20,
        stddev_samp(pct) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) vol60,
        max(high) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 119 PRECEDING AND CURRENT ROW) high120,
        min(low) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 119 PRECEDING AND CURRENT ROW) low120,
        min(low) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) prior_low20
      FROM bars""")
    con.execute("""CREATE TEMP TABLE features AS
      SELECT *, money_flow_proxy_20 - lag(money_flow_proxy_20,5)
        OVER(PARTITION BY code ORDER BY d) AS money_flow_proxy_delta5,
        vol20/NULLIF(vol60,0) AS volatility_ratio_20_60,
        (high120/NULLIF(low120,0)-1) AS base_width_120,
        (close_px/NULLIF(prior_low20,0)-1) AS distance_from_prior_low20
      FROM features_base""")
    con.execute("CREATE TEMP TABLE edge_keys(event_id VARCHAR, code VARCHAR, event_date DATE)")
    con.executemany("INSERT INTO edge_keys VALUES (?,?,?)",
        [(e["event_id"],e["linked_code"],e["event_date"]) for e in edges])
    rows=con.execute("""SELECT e.event_id,e.code,
      CAST(f.d AS VARCHAR) feature_date,f.avg_pct_20,
      f.amount_5/NULLIF(f.amount_20,0) amount_ratio_5_20,f.turn,f.n20,
      f.money_flow_proxy_20,f.money_flow_proxy_delta5,
      f.volatility_ratio_20_60,f.base_width_120,f.distance_from_prior_low20
      FROM edge_keys e ASOF LEFT JOIN features f
      ON e.code=f.code AND CAST(e.event_date AS DATE)>f.d""").fetchall()
    price={(r[0],r[1]):{"price_feature_date":r[2],"avg_pct_20":r[3],
        "amount_ratio_5_20":r[4],"turnover":r[5],"price_history_n20":r[6],
        "money_flow_proxy_20":r[7],"money_flow_proxy_delta5":r[8],
        "volatility_ratio_20_60":r[9],"base_width_120":r[10],
        "distance_from_prior_low20":r[11]} for r in rows}
    for e in edges:
        e.update(price.get((e["event_id"],e["linked_code"]),{}))
        e["price_link_status"]=prior_price_status(e.get("price_feature_date"),e["event_date"],e.get("price_history_n20"))
        e["fundamental_status"]="not_connected_no_historical_pit_financial_dataset"
        e["capital_flow_status"]="not_connected_unreliable_source"
        e["trade_signal"]="NONE_LINKAGE_RESEARCH_ONLY"
    output=Path(output); output.parent.mkdir(parents=True,exist_ok=True)
    sector_edge_counts=defaultdict(int)
    event_type_counts=defaultdict(int)
    for event in events: event_type_counts[event["event_type"]]+=1
    for edge in edges:
        for sector in edge.get("matched_sectors",edge.get("sectors",[])):
            sector_edge_counts[sector]+=1
    summary={"schema_version":1,"status":"LINKAGE_DATASET_BUILT_NOT_A_VALIDATED_MODEL",
      "events":len(events),"event_type_counts":dict(event_type_counts),"issuer_edges":len(edges),
      "unique_linked_issuers":len({e["linked_code"] for e in edges}),
      "exact_issuer_edges":sum(e["link_method"]=="issuer_code_exact" for e in edges),
      "sector_proxy_edges":sum(e["link_method"]=="event_sector_to_pit_industry" for e in edges),
      "sector_proxy_edge_counts":dict(sector_edge_counts),
      "price_prior_session_edges":sum(e["price_link_status"]=="available_prior_session" for e in edges),
      "price_missing_or_stale_edges":sum(e["price_link_status"]!="available_prior_session" for e in edges),
      "fundamental_connected":False,"capital_flow_connected":False,
      "price_volume_features_connected":True,
      "money_flow_proxy_connected":True,
      "money_flow_proxy_definition":"20-session amount-weighted close-location value in daily high-low range; price/amount proxy only, NOT actual institutional or account capital flow",
      "volatility_and_base_features_connected":True,
      "industry_snapshots":len(snapshots),"industry_first_date":min(snapshots),
      "industry_last_date":max(snapshots),
      "limitations":["News archive only covers dates actually captured by the scheduled archive; it is not a complete 2006+ historical news database.",
        "Sector-proxy links are candidate universes, not proof that a policy benefits each issuer.",
        "Monthly industry membership is as-of the previous snapshot and may be stale within the month.",
        "Historical point-in-time financial statements, orders, product prices, sales and profit expectations are not connected.",
        "No reliable account-level or institutional capital-flow endpoint is connected; money_flow_proxy_20 is a daily OHLCV close-location proxy only, not actual capital flow.",
        "The 20-session amount-weighted close-location proxy, its 5-session change, 20/60-session volatility ratio and 120-session base width are computed strictly from bars before the event date.",
        "Price features use BaoStock pctChg/amount/turn only; adjusted-price continuity audit remains a separate blocker.",
        "This output is linkage research only; it creates no buy/sell signal and is not a backtest."]}
    output.write_text(json.dumps({"summary":summary,"edges":edges},ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive-dir",default="data/market-news-archive")
    p.add_argument("--industry-glob",default="/tmp/industry/**/*.csv.gz")
    p.add_argument("--daily",default="/tmp/baostock/daily_all.csv.gz")
    p.add_argument("--output",default="data/research/MAIN-WAVE-LINKAGE-001.json")
    a=p.parse_args()
    run(a.archive_dir,a.industry_glob,a.daily,a.output)

if __name__=="__main__": main()
