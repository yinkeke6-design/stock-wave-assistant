#!/usr/bin/env python3
"""Collect historical China macroeconomic series from AkShare."""
from __future__ import annotations
import argparse,hashlib,importlib,json,sys
from datetime import datetime,timezone
from pathlib import Path

FEEDS=('cpi','ppi','gdp','money_supply')
def rows_of(x):
    if x is None or (hasattr(x,'empty') and x.empty): return []
    if hasattr(x,'to_dict'): return x.to_dict(orient='records')
    if isinstance(x,list): return [dict(v) for v in x]
    raise TypeError('unsupported provider response: '+type(x).__name__)
def collect(outdir,providers=None):
    if providers is None:
        ak=importlib.import_module('akshare')
        money_supply=getattr(ak,'macro_china_money_supply_em',None) or getattr(ak,'macro_china_money_supply')
        providers={'cpi':ak.macro_china_cpi,'ppi':ak.macro_china_ppi,'gdp':ak.macro_china_gdp,'money_supply':money_supply}
    out=Path(outdir); out.mkdir(parents=True,exist_ok=True); data=out/'macro_economic_series.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0};
    with data.open('w',encoding='utf-8') as f:
      for kind,fn in providers.items():
        try: rows=rows_of(fn())
        except Exception as e:
          tasks.append({'feed':kind,'status':'failed','error':f'{type(e).__name__}: {e}'}); counts['failed']+=1; continue
        if not rows:
          tasks.append({'feed':kind,'status':'empty_unverified','row_count':0}); counts['empty_unverified']+=1; continue
        for row in rows:
          period=row.get('月份') or row.get('季度') or row.get('日期') or row.get('时间')
          f.write(json.dumps({'dataset_id':'macro_industry_market_time_series','feed':kind,'period_raw':period,'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'source':'AkShare.'+fn.__name__,'source_record':row},ensure_ascii=False,default=str)+'\n')
        f.flush(); tasks.append({'feed':kind,'status':'candidate_rows_acquired','row_count':len(rows),'period_field_present':sum(1 for x in rows if any(x.get(k) is not None for k in ('月份','季度','日期','时间'))) }); counts['rows']+=len(rows)
    manifest={'dataset_id':'macro_industry_market_time_series','sources':['AkShare.macro_china_cpi','AkShare.macro_china_ppi','AkShare.macro_china_gdp','AkShare.macro_china_money_supply'],'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'strict_pit_ready':False,'limitations':['This collector covers four national macro series only; it does not yet cover industry prices, inventories, capacity, profit pools or broad market time series.','Provider period labels are retained raw; first-public and known-at timestamps are not inferred from period labels.','Historical source revisions and release calendars are not yet versioned; macro series may be revised.','Empty responses are empty_unverified.']}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output-dir',default='artifacts/macro-economic-series'); a=p.parse_args()
 try: r=collect(a.output_dir)
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
 print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())