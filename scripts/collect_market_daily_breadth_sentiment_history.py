#!/usr/bin/env python3
"""Collect daily limit-pool sentiment proxies and SSE turnover snapshots."""
from __future__ import annotations
import argparse,hashlib,importlib,json,sys,time
from datetime import datetime,timezone
from pathlib import Path

FEEDS=('limit_up','limit_down','broken_board','previous_limit_up','sse_turnover')
def read_dates(path):
    xs=sorted(set(x.strip() for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.lstrip().startswith('#')))
    if not xs: raise ValueError('date file is empty')
    for x in xs:
        if len(x)!=8 or not x.isdigit(): raise ValueError('dates must be YYYYMMDD')
        datetime.strptime(x,'%Y%m%d')
    return xs
def rows_of(x):
    if x is None or (hasattr(x,'empty') and x.empty): return []
    if hasattr(x,'to_dict'): return x.to_dict(orient='records')
    if isinstance(x,list): return [dict(v) for v in x]
    raise TypeError('unsupported response: '+type(x).__name__)
def collect(dates,outdir,providers=None,retries=3,sleep_seconds=1.0):
    if not dates: raise ValueError('dates required')
    if retries<1: raise ValueError('retries must be >= 1')
    if providers is None:
        ak=importlib.import_module('akshare')
        sse_daily=getattr(ak,'stock_deal_daily_sse',None) or getattr(ak,'stock_sse_deal_daily')
        providers={'limit_up':lambda date:ak.stock_zt_pool_em(date=date),'limit_down':lambda date:ak.stock_zt_pool_dtgc_em(date=date),'broken_board':lambda date:ak.stock_zt_pool_zbgc_em(date=date),'previous_limit_up':lambda date:ak.stock_zt_pool_previous_em(date=date),'sse_turnover':lambda date:sse_daily(date=date)}
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True); data=outdir/'market_daily_breadth_sentiment.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0}
    with data.open('w',encoding='utf-8') as out:
        for date in sorted(set(dates)):
            for kind,fn in providers.items():
                result=None; error=None; attempts=0
                for attempts in range(1,retries+1):
                    try: result=rows_of(fn(date)); break
                    except Exception as exc:
                        error=f'{type(exc).__name__}: {exc}'
                        if attempts<retries: time.sleep(sleep_seconds*attempts)
                task={'date':date,'feed':kind,'attempts':attempts}
                if result is None: task.update(status='failed',error=error); counts['failed']+=1
                elif not result: task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
                else:
                    captured=datetime.now(timezone.utc).isoformat()
                    for row in result:
                        out.write(json.dumps({'dataset_id':'market_daily_breadth_turnover_sentiment_history','trade_date':date,'feed':kind,'first_public_at':None,'known_at':None,'captured_at':captured,'source_record':row},ensure_ascii=False,default=str)+'\n')
                    task.update(status='candidate_rows_acquired',row_count=len(result)); counts['rows']+=len(result)
                tasks.append(task); out.flush()
    manifest={'dataset_id':'market_daily_breadth_turnover_sentiment_history','sources':['AkShare.stock_zt_pool_em','AkShare.stock_zt_pool_dtgc_em','AkShare.stock_zt_pool_zbgc_em','AkShare.stock_zt_pool_previous_em','AkShare.stock_deal_daily_sse (renamed from stock_sse_deal_daily)'],'dates':sorted(set(dates)),'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'strict_pit_ready':False,'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'limitations':['Limit-up, limit-down, broken-board and previous-limit-up pools are sentiment proxies, not full-market advancing/declining breadth.','Eastmoney limit-pool interfaces document recent-data-only availability; do not infer full historical coverage.','SSE turnover is Shanghai-only and the documented interface supports dates from 2021-12-27; it is not total A-share turnover.','A complete market breadth series must be derived from complete all-A daily OHLCV with listing, suspension and limit-rule controls.','Empty responses are empty_unverified.']}
    (outdir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--dates-file',required=True); p.add_argument('--output-dir',default='artifacts/market-breadth'); p.add_argument('--retries',type=int,default=3); a=p.parse_args()
    try: r=collect(read_dates(a.dates_file),a.output_dir,retries=a.retries)
    except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())