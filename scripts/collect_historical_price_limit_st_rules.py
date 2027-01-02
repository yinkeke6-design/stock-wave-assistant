#!/usr/bin/env python3
"""Collect historical price-limit prices (Tushare) and daily ST flags (BaoStock)."""
from __future__ import annotations
import argparse,hashlib,importlib,json,os,sys,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen

API='https://api.tushare.pro'; ST_FIELDS='date,code,tradestatus,isST'; TUSHARE_STK_LIMIT_PAGE_SIZE=5000
def read_lines(path):
    xs=sorted(set(x.strip() for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.lstrip().startswith('#')))
    if not xs: raise ValueError('input file is empty')
    return xs
def read_dates(path):
    xs=read_lines(path)
    for x in xs:
        if len(x)!=8 or not x.isdigit(): raise ValueError('dates must be YYYYMMDD')
        datetime.strptime(x,'%Y%m%d')
    return xs
def atomic_json(path,obj):
    tmp=path.with_suffix(path.suffix+'.tmp')
    payload=(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    with tmp.open('wb') as stream:
        stream.write(payload); stream.flush(); os.fsync(stream.fileno())
    os.replace(tmp,path)
    try:
        fd=os.open(path.parent,os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    except OSError: pass

def post(token,api_name,params,fields,timeout=45):
    body=json.dumps({'api_name':api_name,'token':token,'params':params,'fields':fields}).encode()
    req=Request(API,data=body,headers={'Content-Type':'application/json','User-Agent':'LongXingResearch/1.0'})
    with urlopen(req,timeout=timeout) as r: payload=json.loads(r.read().decode('utf-8-sig'))
    if not isinstance(payload,dict) or payload.get('code') not in (0,'0'): raise RuntimeError(str(payload.get('msg') if isinstance(payload,dict) else payload))
    data=payload.get('data')
    if not isinstance(data,dict) or not isinstance(data.get('fields'),list) or not isinstance(data.get('items'),list): raise RuntimeError('invalid Tushare data envelope')
    return [dict(zip(data['fields'],item)) for item in data['items'] if isinstance(item,list) and len(item)==len(data['fields'])]
def price_limit_task_id(trade_date,page_size=TUSHARE_STK_LIMIT_PAGE_SIZE):
    return f'tushare:stk_limit:{trade_date}:page_size={page_size}:fields=trade_date,ts_code,up_limit,down_limit'

def post_all(token,api_name,params,fields,page_size=TUSHARE_STK_LIMIT_PAGE_SIZE):
    rows=[]; offset=0
    while True:
        batch=post(token,api_name,{**params,'limit':page_size,'offset':offset},fields)
        rows.extend(batch)
        if len(batch)<page_size: break
        offset+=page_size
    return rows
def fetch_baostock_st(symbols,start,end,trade_dates,session=None):
    if session is None:
        bs=importlib.import_module('baostock'); login=bs.login()
        if getattr(login,'error_code','0')!='0': raise RuntimeError('BaoStock login failed: '+str(getattr(login,'error_msg','unknown')))
        session=bs
    out=[]; tasks=[]; target=set(trade_dates)
    for symbol in symbols:
        try:
            rs=session.query_history_k_data_plus(symbol,ST_FIELDS,start_date=start,end_date=end,frequency='d',adjustflag='3')
            if getattr(rs,'error_code','0')!='0': raise RuntimeError(str(getattr(rs,'error_msg','BaoStock query failed')))
            n=0
            while rs.next():
                row=rs.get_row_data()
                if len(row)!=4: raise RuntimeError('malformed BaoStock ST row')
                day,code,tradestatus,is_st=row
                if day.replace('-','') not in target: continue
                if tradestatus not in ('0','1') or is_st not in ('0','1'): raise RuntimeError('unknown BaoStock tradestatus/isST value')
                out.append({'dataset_id':'historical_st_board_rules','trade_date':day,'symbol':code,'risk_warning':is_st=='1','is_trading':tradestatus=='1','status':'suspended' if tradestatus=='0' else ('st' if is_st=='1' else 'normal'),'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'source':'BaoStock.isST','source_record':{'date':day,'code':code,'tradestatus':tradestatus,'isST':is_st}}); n+=1
            tasks.append({'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'candidate_rows_acquired' if n else 'empty_unverified','row_count':n})
        except Exception as e: tasks.append({'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'failed','error':f'{type(e).__name__}: {e}'})
    return out,tasks
def _row_key(row):
    return (row.get('dataset_id'), row.get('trade_date'), row.get('symbol'))

def _load_existing(path):
    rows=[]; keys=set()
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip(): continue
            row=json.loads(line); rows.append(row); keys.add(_row_key(row))
    return rows,keys

def _append_new(path,rows,keys):
    added=0
    if not rows: return added
    with path.open('a',encoding='utf-8') as f:
        for row in rows:
            key=_row_key(row)
            if key in keys: continue
            f.write(json.dumps(row,ensure_ascii=False)+'\n')
            keys.add(key); added+=1
        f.flush(); os.fsync(f.fileno())
    return added

def collect(dates,securities,outdir,token=None,baostock_session=None):
    if not dates or not securities: raise ValueError('dates and securities required')
    root=Path(outdir); root.mkdir(parents=True,exist_ok=True); data=root/'price_limit_st_status.jsonl'
    state_path=root/'collector_state.json'
    existing_rows,existing_keys=_load_existing(data)
    try: state=json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {'completed_tasks':[]}
    except Exception: state={'completed_tasks':[]}
    completed=set(state.get('completed_tasks',[]))
    token=token if token is not None else os.environ.get('TUSHARE_TOKEN','')
    tasks=[]; counts={'price_limit_rows':0,'st_status_rows':0,'empty_unverified':0,'failed':0,'blocked_credentials':0,'skipped_completed_tasks':0,'new_rows':0}
    st_start=datetime.strptime(min(dates),'%Y%m%d').date().isoformat(); st_end=datetime.strptime(max(dates),'%Y%m%d').date().isoformat()
    for symbol in securities:
        task_id=f'baostock:isST:{symbol}:{st_start}:{st_end}:fields={ST_FIELDS}'
        if task_id in completed:
            counts['skipped_completed_tasks']+=1; continue
        st_rows,st_tasks=fetch_baostock_st([symbol],st_start,st_end,dates,session=baostock_session)
        task=st_tasks[0] if st_tasks else {'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'failed','error':'missing task result'}
        tasks.append(task)
        if st_rows:
            added=_append_new(data,st_rows,existing_keys); counts['st_status_rows']+=len(st_rows); counts['new_rows']+=added
            completed.add(task_id)
        elif task['status']=='empty_unverified': counts['empty_unverified']+=1
        else: counts['failed']+=1
        atomic_json(state_path,{'schema_version':1,'completed_tasks':sorted(completed),'updated_at':datetime.now(timezone.utc).isoformat()})
    for d in dates:
        task_id=price_limit_task_id(d)
        if task_id in completed:
            counts['skipped_completed_tasks']+=1; continue
        if not token:
            tasks.append({'date':d,'dataset_id':'historical_price_limit_rules','status':'blocked_credentials','reason':'TUSHARE_TOKEN is not configured'}); counts['blocked_credentials']+=1; continue
        try:
            rows=post_all(token,'stk_limit',{'trade_date':d},'trade_date,ts_code,up_limit,down_limit',page_size=TUSHARE_STK_LIMIT_PAGE_SIZE)
            if not rows:
                tasks.append({'date':d,'dataset_id':'historical_price_limit_rules','status':'empty_unverified','row_count':0}); counts['empty_unverified']+=1
            else:
                normalized=[{'dataset_id':'historical_price_limit_rules','trade_date':d,'symbol':row.get('ts_code'),'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'source':'Tushare Pro.stk_limit','source_record':row} for row in rows]
                added=_append_new(data,normalized,existing_keys)
                counts['price_limit_rows']+=len(normalized); counts['new_rows']+=added
                tasks.append({'date':d,'dataset_id':'historical_price_limit_rules','status':'candidate_rows_acquired','row_count':len(normalized),'new_rows':added})
                completed.add(task_id)
            atomic_json(state_path,{'schema_version':1,'completed_tasks':sorted(completed),'updated_at':datetime.now(timezone.utc).isoformat()})
        except Exception as e:
            tasks.append({'date':d,'dataset_id':'historical_price_limit_rules','status':'failed','error':f'{type(e).__name__}: {e}'}); counts['failed']+=1
    all_rows,_=_load_existing(data)
    manifest={'datasets':['historical_price_limit_rules','historical_st_board_rules'],'sources':['Tushare Pro.stk_limit','BaoStock.isST'],'date_count':len(dates),'date_range':[min(dates),max(dates)],'security_count':len(securities),'tasks':tasks,'counts':counts,'cumulative_rows':len(all_rows),'completed_task_count':len(completed),'pending_or_retryable_tasks':counts['empty_unverified']+counts['failed']+counts['blocked_credentials'],'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest() if data.exists() else hashlib.sha256(b'').hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'strict_pit_ready':False,'pagination':{'tushare_endpoint':'stk_limit','page_size':TUSHARE_STK_LIMIT_PAGE_SIZE,'offset_pagination':True},'limitations':['Rows are appended and deduplicated by dataset_id/trade_date/symbol; completed tasks are checkpointed for reruns.','BaoStock ST status is collected per supplied security; full-market coverage requires the complete historical securities universe, including delisted securities and historical code aliases.','A missing BaoStock row is not interpreted as normal status.','Tushare stk_limit requires TUSHARE_TOKEN; missing credentials are blocked_credentials, not empty data.','The workflow probe is not a full-history acceptance; all trading dates and full historical securities universe are required.','Daily price-limit observations do not replace official rulebook versions, IPO no-limit windows or board-rule effective-date evidence.','Provider dates are not verified first-public timestamps.']}
    (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--trade-dates-file',required=True); p.add_argument('--securities-file',required=True); p.add_argument('--output-dir',default='artifacts/price-limit-st-rules'); a=p.parse_args()
 try: r=collect(read_dates(a.trade_dates_file),read_lines(a.securities_file),a.output_dir)
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
 print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())