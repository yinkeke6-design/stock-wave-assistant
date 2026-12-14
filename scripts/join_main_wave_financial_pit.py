#!/usr/bin/env python3
"""Attach publication-date-safe financial features to event-company linkage edges."""
from __future__ import annotations
import argparse,csv,gzip,json
from collections import Counter,defaultdict
from datetime import date
from pathlib import Path

METRICS={
 "profit":["roeAvg","npMargin","gpMargin","netProfit","epsTTM"],
 "growth":["YOYNI","YOYPNI","YOYEPSBasic","YOYEquity","YOYAsset"],
 "operation":["NRTurnRatio","NRTurnDays","INVTurnRatio","AssetTurnRatio"],
 "balance":["currentRatio","quickRatio","cashRatio","YOYLiability","liabilityToAsset"],
 "cash_flow":["CFOToOR","CFOToNP","CFOToGr","CAToAsset","ebitToInterest"],
}

def read_linkage(path):
    with gzip.open(path,"rt",encoding="utf-8") as f: return json.load(f)

def read_financial(path):
    by_code=defaultdict(lambda:defaultdict(list))
    with gzip.open(path,"rt",newline="",encoding="utf-8") as f:
        for row in csv.DictReader(f):
            payload=json.loads(row["payload_json"])
            if not row.get("code") or not row.get("pubDate") or not row.get("statDate"): continue
            by_code[row["code"]][row["table"]].append({
                "pubDate":row["pubDate"],"statDate":row["statDate"],"values":payload})
    for code in by_code:
        for table in by_code[code]:
            by_code[code][table].sort(key=lambda x:(x["statDate"],x["pubDate"]))
    return by_code

def latest_asof(rows,event_date):
    eligible=[r for r in rows if r["pubDate"]<=event_date]
    if not eligible: return None
    # First choose the newest reporting period already published, then its latest
    # restatement that was public by the event date.
    newest_stat=max(r["statDate"] for r in eligible)
    return max((r for r in eligible if r["statDate"]==newest_stat),key=lambda r:r["pubDate"])

def enrich(linkage,financial):
    edges=[]; table_coverage=Counter(); ages=defaultdict(list)
    for edge0 in linkage.get("edges",[]):
        edge=dict(edge0); code=edge.get("linked_code"); event_date=edge.get("event_date")
        chosen={}
        if code and event_date:
            for table in METRICS:
                rec=latest_asof(financial.get(code,{}).get(table,[]),event_date)
                if rec:
                    # Defensive invariant: no data published after the event.
                    if rec["pubDate"]>event_date: raise AssertionError("future financial row leaked")
                    vals={k:rec["values"].get(k) for k in METRICS[table] if rec["values"].get(k) not in ("",None)}
                    chosen[table]={"pubDate":rec["pubDate"],"statDate":rec["statDate"],"values":vals}
                    table_coverage[table]+=1
                    ages[table].append((date.fromisoformat(event_date)-date.fromisoformat(rec["pubDate"])).days)
        edge["financial_pit"]={"status":"available" if chosen else "no_published_financials_asof_event",
            "tables":chosen,"table_count":len(chosen),
            "all_five_tables_available":len(chosen)==5}
        edges.append(edge)
    return edges,table_coverage,ages

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--linkage",required=True)
    p.add_argument("--financial",required=True)
    p.add_argument("--output",required=True)
    p.add_argument("--summary",required=True)
    a=p.parse_args()
    linkage=read_linkage(a.linkage); financial=read_financial(a.financial)
    edges,coverage,ages=enrich(linkage,financial)
    counts=Counter(e["financial_pit"]["table_count"] for e in edges)
    summary={"schema_version":1,"status":"EVENT_COMPANY_FINANCIAL_PIT_JOINED",
      "input_events":linkage.get("summary",{}).get("events"),
      "input_edges":len(linkage.get("edges",[])),"enriched_edges":len(edges),
      "unique_financial_issuers":len(financial),
      "edges_with_any_published_financials":sum(v>0 for v in counts.elements()) if False else sum(1 for e in edges if e["financial_pit"]["table_count"]>0),
      "edges_with_all_five_tables":sum(1 for e in edges if e["financial_pit"]["all_five_tables_available"]),
      "table_coverage":dict(coverage),
      "edges_by_available_table_count":{str(k):v for k,v in sorted(counts.items())},
      "median_publication_age_days":{k:sorted(v)[len(v)//2] for k,v in ages.items() if v},
      "no_lookahead_check":"PASS; every selected row has pubDate <= event_date",
      "limitations":["Financial history currently collected for 2025Q1-2026Q4 only.",
        "BaoStock financial statement fields are not company orders, product prices, sales volumes or analyst expectation revisions.",
        "Sector-proxy links remain candidate relationships, not proven beneficiaries.",
        "No reliable capital-flow source is connected.",
        "This is a feature-linkage dataset, not a buy/sell model or performance backtest."]}
    out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(out,"wt",encoding="utf-8") as f: json.dump({"summary":summary,"edges":edges},f,ensure_ascii=False,separators=(",",":"))
    sp=Path(a.summary);sp.parent.mkdir(parents=True,exist_ok=True)
    sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
