#!/usr/bin/env python3
"""Collect historical institutional research visits using AkShare."""
from __future__ import annotations
import argparse, hashlib, importlib, json, sys, time
from datetime import datetime, timezone
from pathlib import Path

def rows_of(frame):
    if frame is None or (hasattr(frame, 'empty') and frame.empty): return []
    if hasattr(frame, 'to_dict'): return frame.to_dict(orient='records')
    if isinstance(frame, list): return [dict(x) for x in frame]
    raise TypeError('unsupported provider response: '+type(frame).__name__)

def collect(start_date, output_dir, provider=None, retries=3, sleep_seconds=1.0):
    if len(start_date)!=8 or not start_date.isdigit(): raise ValueError('start_date must be YYYYMMDD')
    datetime.strptime(start_date,'%Y%m%d')
    if retries<1: raise ValueError('retries must be >= 1')
    if provider is None: provider=getattr(importlib.import_module('akshare'),'stock_jgdy_tj_em')
    output_dir=Path(output_dir); output_dir.mkdir(parents=True,exist_ok=True)
    data=output_dir/'research_visits.jsonl'; result=None; error=None; attempts=0
    for attempts in range(1,retries+1):
        try: result=rows_of(provider(date=start_date)); break
        except Exception as exc:
            error=f'{type(exc).__name__}: {exc}'
            if attempts<retries: time.sleep(sleep_seconds*attempts)
    captured=datetime.now(timezone.utc).isoformat()
    status='failed' if result is None else ('empty_unverified' if not result else 'candidate_rows_acquired')
    with data.open('w',encoding='utf-8') as out:
        for row in result or []:
            out.write(json.dumps({'dataset_id':'research_visits_history','source':'AkShare.stock_jgdy_tj_em','query_start_date':start_date,'visit_date':row.get('接待日期'),'announcement_date':row.get('公告日期'),'first_public_at':None,'known_at':None,'captured_at':captured,'source_record':row},ensure_ascii=False,default=str)+'\n')
    digest=hashlib.sha256(data.read_bytes()).hexdigest()
    manifest={'dataset_id':'research_visits_history','source':'AkShare.stock_jgdy_tj_em','source_documentation':'https://akshare.akfamily.xyz/data/stock/stock_holder.html','query_start_date':start_date,'status':status,'attempts':attempts,'row_count':len(result or []),'error':error,'data_file':data.name,'data_sha256':digest,'first_public_at':None,'known_at':None,'captured_at':captured,'strict_pit_ready':False,'limitations':['Provider start-date parameter and returned historical coverage require empirical verification.','Visit date and announcement date are separate; neither is independently verified first-publication time.','Empty responses are empty_unverified, not proof of no visits.','This feed may omit filings, private visits and historical revisions.']}
    (output_dir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',default='19900101'); p.add_argument('--output-dir',type=Path,default=Path('artifacts/research-visits')); p.add_argument('--retries',type=int,default=3); p.add_argument('--sleep-seconds',type=float,default=1.0); a=p.parse_args()
    try: r=collect(a.start_date,a.output_dir,retries=a.retries,sleep_seconds=a.sleep_seconds)
    except Exception as exc: print(f'collector failed: {type(exc).__name__}: {exc}',file=sys.stderr); return 1
    print(json.dumps({k:r[k] for k in ('status','row_count','attempts','strict_pit_ready')},ensure_ascii=False)); return 1 if r['status']=='failed' else 0
if __name__=='__main__': raise SystemExit(main())