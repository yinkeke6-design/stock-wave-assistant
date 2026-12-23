#!/usr/bin/env python3
"""Collect Tushare daily price-limit prices and ST designation snapshots."""
from __future__ import annotations
import argparse,hashlib,json,os,sys,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen

API='https://api.tushare.pro'
def read_dates(path):
    xs=sorted(set(x.strip() for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.lstrip().startswith('#')))
    if not xs: raise ValueError('trade date file is empty')
    for x in xs:
        if len(x)!=8 or not x.isdigit(): raise ValueError('dates must be YYYYMMDD')
        datetime.strptime(x,'%Y%m%d')
    return xs
def post(token,api_name,params,fields,timeout=45):
    body=json.dumps({'api_name':api_name,'token':token,'params':params,'fields':fields}).encode()
    req=Request(API,data=body,headers={'Content-Type':'application/json','User-Agent':'LongXingResearch/1.0'})
    with urlopen(req,timeout=timeout) as r: payload=json.loads(r.read().decode('utf-8-sig'))
    if not isinstance(payload,dict) or payload.get('code') not in (0,'0'): raise RuntimeError(str(payload.get('msg') if isinstance(payload,dict) else payload))
    data=payload.get('data')
    if not isinstance(data,dict) or not isinstance(data.get('fields'),list) or not isinstance(data.get('items'),list): raise RuntimeError('invalid Tushare data envelope')
    names=data['fields']; rows=[]
    for item in data['items']:
        if not isinstance(item,list) or len(item)!=len(names): raise RuntimeError('malformed Tushare row')
        rows.append(dict(zip(names,item)))
    return rows
def post_all(token,api_name,params,fields,page_size=5000):
    rows=[]; offset=0
    while True:
        batch=post(token,api_name,{**params,'limit':page_size,'offset':offset},fields)
        rows.extend(batch)
        if len(batch)<page_size: break
        offset+=page_size
    return rows
def collect(dates,outdir,token=None,sleep_seconds=.25):
    root=Path(outdir); root.mkdir(parents=True,exist_ok=True); data=root/'price_limit_st_status.jsonl'
    token=token if token is not None else os.environ.get('TUSHARE_TOKEN','')
    tasks=[]; counts={'price_limit_rows':0,'st_status_rows':0,'empty_unverified':0,'failed':0}
    if not token:
        manifest={'datasets':['historical_price_limit_rules','historical_st_board_rules'],'status':'blocked_credentials','reason':'TUSHARE_TOKEN is not configured','tasks':[],'counts':counts,'strict_pit_ready':False,'captured_at':datetime.now(timezone.utc).isoformat()}
        (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
    with data.open('w',encoding='utf-8') as f:
      for d in dates:
        for dataset,api_name,fields in [('historical_price_limit_rules','stk_limit','trade_date,ts_code,up_limit,down_limit'),('historical_st_board_rules','stock_st','ts_code,name,trade_date,type,type_name')]:
          try:
            rows=post_all(token,api_name,{'trade_date':d},fields)
            if not rows:
              tasks.append({'date':d,'dataset_id':dataset,'status':'empty_unverified','row_count':0}); counts['empty_unverified']+=1
            else:
              captured=datetime.now(timezone.utc).isoformat()
              for row in rows:
                f.write(json.dumps({'dataset_id':dataset,'trade_date':d,'first_public_at':None,'known_at':None,'captured_at':captured,'source':'Tushare Pro.'+api_name,'source_record':row},ensure_ascii=False,default=str)+'\n')
              f.flush(); tasks.append({'date':d,'dataset_id':dataset,'status':'candidate_rows_acquired','row_count':len(rows)})
              counts['price_limit_rows' if dataset=='historical_price_limit_rules' else 'st_status_rows']+=len(rows)
          except Exception as e:
            tasks.append({'date':d,'dataset_id':dataset,'status':'failed','error':f'{type(e).__name__}: {e}'}); counts['failed']+=1
          time.sleep(sleep_seconds)
    manifest={'datasets':['historical_price_limit_rules','historical_st_board_rules'],'source':'Tushare Pro','date_count':len(dates),'date_range':[min(dates),max(dates)],'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'strict_pit_ready':False,'limitations':['Tushare token and endpoint permissions are required; missing token is blocked_credentials, not an empty dataset.','The first probe uses supplied trading dates only; full coverage requires all exchange trading dates and pagination across every returned page.','The stk_limit endpoint supplies actual daily upper/lower prices, not a complete narrative rulebook or IPO no-limit window explanation.','stock_st provides positive ST designation snapshots; negative/normal status requires complete source coverage and must not be inferred from a missing row.','Official exchange rule-change documents, board membership effective dates and first-public timestamps still require separate reconciliation.']}
    (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--trade-dates-file',required=True); p.add_argument('--output-dir',default='artifacts/price-limit-st-rules'); a=p.parse_args()
 try: r=collect(read_dates(a.trade_dates_file),a.output_dir)
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
 print(json.dumps({'status':r.get('status','collected'),'counts':r['counts']},ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())