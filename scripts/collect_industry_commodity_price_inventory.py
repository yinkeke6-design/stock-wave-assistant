#!/usr/bin/env python3
"""Collect commodity spot/basis and SHFE warehouse receipt observations."""
from __future__ import annotations
import argparse,hashlib,importlib,json,sys
from datetime import datetime,timezone
from pathlib import Path

def rows_of(x):
    if x is None or (hasattr(x,'empty') and x.empty): return []
    if hasattr(x,'to_dict'): return x.to_dict(orient='records')
    if isinstance(x,list): return [dict(v) for v in x]
    raise TypeError('unsupported response: '+type(x).__name__)
def collect(trade_date,outdir,commodities=None,providers=None):
    if len(trade_date)!=8 or not trade_date.isdigit(): raise ValueError('trade_date must be YYYYMMDD')
    datetime.strptime(trade_date,'%Y%m%d'); commodities=commodities or ['铜','铝','螺纹钢']
    if providers is None:
        ak=importlib.import_module('akshare')
        providers={'daily_spot_basis':lambda:ak.futures_spot_price(trade_date),'shfe_warehouse_receipt':lambda:(getattr(ak,'futures_warehouse_receipt_shfe',None) or getattr(ak,'futures_shfe_warehouse_receipt'))(date=trade_date),'spot_history':lambda:{name:ak.futures_spot_sys(symbol=name,indicator='市场价格') for name in commodities}}
    out=Path(outdir); out.mkdir(parents=True,exist_ok=True); data=out/'industry_commodity_observations.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0}
    with data.open('w',encoding='utf-8') as f:
      for feed,fn in providers.items():
       try: result=fn()
       except Exception as e: tasks.append({'feed':feed,'status':'failed','error':f'{type(e).__name__}: {e}'}); counts['failed']+=1; continue
       rows=[]
       if isinstance(result,dict):
        for key,value in result.items():
         for row in rows_of(value): rows.append({'commodity_or_category':str(key),'source_record':row})
       else: rows=[{'source_record':row} for row in rows_of(result)]
       if not rows: tasks.append({'feed':feed,'status':'empty_unverified','row_count':0}); counts['empty_unverified']+=1; continue
       for item in rows:
        f.write(json.dumps({'dataset_id':'industry_supply_demand_profit_chain','feed':feed,'query_trade_date':trade_date,'period_raw':item.get('source_record',{}).get('日期') or item.get('source_record',{}).get('date') or item.get('source_record',{}).get('日期'),'commodity_or_category':item.get('commodity_or_category'),'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'source':'AkShare','source_record':item['source_record']},ensure_ascii=False,default=str)+'\n')
       f.flush(); tasks.append({'feed':feed,'status':'candidate_rows_acquired','row_count':len(rows)}); counts['rows']+=len(rows)
    manifest={'dataset_id':'industry_supply_demand_profit_chain','sources':['AkShare.futures_spot_price','AkShare.futures_warehouse_receipt_shfe (renamed from futures_shfe_warehouse_receipt)','AkShare.futures_spot_sys'],'query_trade_date':trade_date,'commodities':commodities,'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'strict_pit_ready':False,'limitations':['This is a partial commodity price/basis and SHFE warehouse-receipt subset, not complete industry supply-demand/profit-pool coverage.','SHFE warehouse receipt history requires day-by-day acquisition; DCE warehouse receipt endpoint is currently blocked by anti-scraping according to provider docs.','100ppi spot history coverage and exact historical publication timestamps require independent validation.','No company-level capacity, utilization, production cost or realized profit is inferred.','Empty responses are empty_unverified.']}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--trade-date',required=True); p.add_argument('--output-dir',default='artifacts/industry-commodity'); p.add_argument('--commodities',default='铜,铝,螺纹钢'); a=p.parse_args()
 try: r=collect(a.trade_date,a.output_dir,[x.strip() for x in a.commodities.split(',') if x.strip()])
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
 print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())