#!/usr/bin/env python3
"""Audit coverage, distributions and linkage concentration in the PIT-enriched event dataset."""
from __future__ import annotations
import argparse,gzip,json,math
from collections import Counter,defaultdict
from datetime import date
from pathlib import Path

METRICS={
 'roeAvg':'profit','npMargin':'profit','gpMargin':'profit','netProfit':'profit','epsTTM':'profit',
 'YOYNI':'growth','YOYPNI':'growth','YOYEPSBasic':'growth','YOYEquity':'growth','YOYAsset':'growth',
 'NRTurnRatio':'operation','NRTurnDays':'operation','INVTurnRatio':'operation','AssetTurnRatio':'operation',
 'currentRatio':'balance','quickRatio':'balance','cashRatio':'balance','YOYLiability':'balance','liabilityToAsset':'balance',
 'CFOToOR':'cash_flow','CFOToNP':'cash_flow','CFOToGr':'cash_flow','CAToAsset':'cash_flow','ebitToInterest':'cash_flow'}

def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError):
        return None

def qtile(xs,q):
    if not xs:return None
    ys=sorted(xs); p=(len(ys)-1)*q; lo=int(p); hi=min(lo+1,len(ys)-1)
    return round(ys[lo]*(hi-p)+ys[hi]*(p-lo),6)

def audit(data):
    edges=data.get('edges',[]); values=defaultdict(list); missing=Counter(); future=[]; future_period=[]; ages=[]; event_dates=[]; exact_cfo_pair=0; cfo_pair_n=0; issuer_cfo_pairs={}
    for e in edges:
        event_date=e.get('event_date'); pit=e.get('financial_pit',{})
        if event_date: event_dates.append(event_date)
        for metric,table in METRICS.items():
            rec=pit.get('tables',{}).get(table,{})
            v=num(rec.get('values',{}).get(metric))
            if v is None: missing[metric]+=1
            else: values[metric].append(v)
        for table,rec in pit.get('tables',{}).items():
            pd=rec.get('pubDate')
            sd=rec.get('statDate')
            if event_date and pd and pd>event_date:
                future.append({'code':e.get('linked_code'),'event_date':event_date,'table':table,'pubDate':pd})
            if event_date and sd and sd>event_date:
                future_period.append({'code':e.get('linked_code'),'event_date':event_date,'table':table,'statDate':sd})
            if event_date and pd:
                ages.append((date.fromisoformat(event_date)-date.fromisoformat(pd)).days)
        cf=pit.get('tables',{}).get('cash_flow',{}).get('values',{})
        x=num(cf.get('CFOToOR')); y=num(cf.get('CFOToGr'))
        if x is not None and y is not None:
            cfo_pair_n+=1; exact_cfo_pair+=int(x==y)
            issuer_cfo_pairs[e.get('linked_code')]=(x,y)
    industries=Counter(e.get('industry') or 'UNKNOWN' for e in edges)
    top=industries.most_common(1)[0] if industries else ('NONE',0)
    metrics={m:{'n':len(values[m]),'missing':len(edges)-len(values[m]),
                'median':qtile(values[m],.5),'p05':qtile(values[m],.05),'p95':qtile(values[m],.95)}
             for m in METRICS}
    prices={}
    for key in ('avg_pct_20','amount_ratio_5_20','turnover'):
        xs=[v for e in edges if (v:=num(e.get(key))) is not None]
        prices[key]={'n':len(xs),'median':qtile(xs,.5),'p05':qtile(xs,.05),'p95':qtile(xs,.95)}
    n=len(edges)
    return {'schema_version':1,'status':'FINANCIAL_FEATURE_QUALITY_AUDITED','edges':n,
      'events_in_source_summary':data.get('summary',{}).get('events'),
      'events_represented_in_edges':len({e.get('event_id') for e in edges}),
      'event_date_range':{'first':min(event_dates) if event_dates else None,'last':max(event_dates) if event_dates else None},
      'unique_companies':len({e.get('linked_code') for e in edges}),
      'link_confidence':dict(Counter(e.get('link_confidence') or 'UNKNOWN' for e in edges)),
      'link_method':dict(Counter(e.get('link_method') or 'UNKNOWN' for e in edges)),
      'event_types':dict(Counter(e.get('event_type') or 'UNKNOWN' for e in edges)),
      'industry_count':len(industries),
      'top_industry':{'name':top[0],'edges':top[1],'share_pct':round(top[1]/n*100,2) if n else None},
      'financial_metric_coverage':metrics,'price_feature_distributions':prices,
      'publication_age_days':{'n':len(ages),'median':qtile(ages,.5),'p95':qtile(ages,.95)},
      'metric_redundancy':{'CFOToOR_vs_CFOToGr':{'comparable_rows':cfo_pair_n,'exact_equal_rows':exact_cfo_pair,'exact_equal_pct':round(exact_cfo_pair/cfo_pair_n*100,2) if cfo_pair_n else None,
        'unique_issuers_compared':len(issuer_cfo_pairs),
        'unique_issuers_exact_equal':sum(1 for x,y in issuer_cfo_pairs.values() if x==y),
        'unique_issuers_exact_equal_pct':round(sum(1 for x,y in issuer_cfo_pairs.values() if x==y)/len(issuer_cfo_pairs)*100,2) if issuer_cfo_pairs else None}},
      'no_lookahead_check':'PASS' if not future and not future_period else 'FAIL','future_publication_rows':future[:20],'future_period_rows':future_period[:20],
      'interpretation':['Five-table presence is not equivalent to every metric being populated.',
        'Sector-proxy edges are candidates, not verified beneficiaries.',
        'A concentrated industry mapping can dominate apparent relationships.',
        'This audit is not a strategy backtest; collected event and financial history is limited.']}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--input',required=True); p.add_argument('--output',required=True); a=p.parse_args()
    with gzip.open(a.input,'rt',encoding='utf-8') as f:data=json.load(f)
    result=audit(data); Path(a.output).parent.mkdir(parents=True,exist_ok=True)
    Path(a.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
