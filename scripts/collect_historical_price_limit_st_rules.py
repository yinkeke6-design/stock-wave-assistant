#!/usr/bin/env python3
"""Collect historical price-limit prices (Tushare) and daily ST flags (BaoStock)."""
from __future__ import annotations
import argparse,hashlib,importlib,json,os,sys,time,shutil
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen

API='https://api.tushare.pro'; ST_FIELDS='date,code,tradestatus,isST'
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
def is_equity_security_code(code):
    """Exclude BaoStock index series from the equity universe."""
    if not isinstance(code,str) or '.' not in code:
        return False
    market,symbol=code.lower().split('.',1)
    if len(symbol)!=6 or not symbol.isdigit():
        return False
    if market=='sh':
        return symbol.startswith(('600','601','603','605','688','689'))
    if market=='sz':
        return symbol.startswith(('000','001','002','003','300','301'))
    if market=='bj':
        return symbol.startswith(('4','8','9'))
    return False

def fetch_baostock_inputs(start,end,session=None):
    """Build trading dates and the provider's available end-date universe.

    The returned universe is explicitly not a delisted-security-complete universe.
    """
    if session is None:
        bs=importlib.import_module('baostock'); login=bs.login()
        if getattr(login,'error_code','0')!='0': raise RuntimeError('BaoStock login failed: '+str(getattr(login,'error_msg','unknown')))
        session=bs
    calendar=session.query_trade_dates(start_date=start,end_date=end)
    if getattr(calendar,'error_code','0')!='0': raise RuntimeError('BaoStock trading calendar failed: '+str(getattr(calendar,'error_msg','unknown')))
    dates=[]
    while calendar.next():
        row=calendar.get_row_data()
        if len(row)<2: raise RuntimeError('malformed BaoStock trading-calendar row')
        day,is_trading=row[0],row[1]
        if is_trading=='1': dates.append(day.replace('-',''))
        elif is_trading not in ('0',''): raise RuntimeError('unknown BaoStock is_trading value: '+str(is_trading))
    universe=session.query_all_stock(day=end)
    if getattr(universe,'error_code','0')!='0': raise RuntimeError('BaoStock security universe failed: '+str(getattr(universe,'error_msg','unknown')))
    securities=[]
    while universe.next():
        row=universe.get_row_data()
        if len(row)<1 or not row[0]: raise RuntimeError('malformed BaoStock security-universe row')
        securities.append(row[0])
    dates=sorted(set(dates)); securities=sorted(code for code in set(securities) if is_equity_security_code(code))
    if not dates: raise RuntimeError('BaoStock returned no trading dates for requested range')
    if not securities: raise RuntimeError('BaoStock returned no securities for requested end date')
    return dates,securities
def _frame_rows(value):
    if value is None or (hasattr(value,'empty') and value.empty): return []
    if hasattr(value,'to_dict'): return value.to_dict(orient='records')
    if isinstance(value,list): return [dict(row) for row in value]
    raise TypeError('unsupported Eastmoney pool response: '+type(value).__name__)

def fetch_eastmoney_limit_pool_prices(day,securities,akshare_module=None):
    """Return only observed limit-hit prices; never infer prices for non-hit stocks."""
    ak=akshare_module or importlib.import_module('akshare')
    wanted={str(value).strip().split('.')[-1].zfill(6) for value in securities}
    observed=[]
    for side,method_name in (('up','stock_zt_pool_em'),('down','stock_zt_pool_dtgc_em')):
        method=getattr(ak,method_name,None)
        if method is None: continue
        rows=_frame_rows(method(date=day))
        for source_row in rows:
            raw_code=source_row.get('代码') or source_row.get('股票代码') or source_row.get('code')
            if raw_code in (None,''): continue
            code=str(raw_code).strip().split('.')[-1].zfill(6)
            if code not in wanted: continue
            price=source_row.get('最新价')
            if price in (None,''): price=source_row.get('现价') or source_row.get('price')
            if price in (None,''): continue
            try: price=float(price)
            except (TypeError,ValueError): continue
            source_row=json.loads(json.dumps(source_row,ensure_ascii=False,default=str))
            market='sh' if code.startswith(('6','68')) else ('bj' if code.startswith(('4','8','9')) else 'sz')
            observed.append({
                'trade_date':day,'ts_code':f'{market}.{code}',
                'up_limit':price if side=='up' else None,
                'down_limit':price if side=='down' else None,
                'observed_limit_price':price,'limit_side':side,
                'observation_scope':'limit_hit_only',
                'source_provider':'AkShare/Eastmoney '+method_name,
                'source_record':source_row,
            })
    return observed

def post(token,api_name,params,fields,timeout=45):
    body=json.dumps({'api_name':api_name,'token':token,'params':params,'fields':fields}).encode()
    req=Request(API,data=body,headers={'Content-Type':'application/json','User-Agent':'LongXingResearch/1.0'})
    with urlopen(req,timeout=timeout) as r: payload=json.loads(r.read().decode('utf-8-sig'))
    if not isinstance(payload,dict) or payload.get('code') not in (0,'0'): raise RuntimeError(str(payload.get('msg') if isinstance(payload,dict) else payload))
    data=payload.get('data')
    if not isinstance(data,dict) or not isinstance(data.get('fields'),list) or not isinstance(data.get('items'),list): raise RuntimeError('invalid Tushare data envelope')
    return [dict(zip(data['fields'],item)) for item in data['items'] if isinstance(item,list) and len(item)==len(data['fields'])]
def post_all(token,api_name,params,fields,page_size=5000):
    rows=[]; offset=0
    while True:
        batch=post(token,api_name,{**params,'limit':page_size,'offset':offset},fields)
        rows.extend(batch)
        if len(batch)<page_size: break
        offset+=page_size
    return rows
def _atomic_json(path, payload):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    with temp.open('w',encoding='utf-8') as handle:
        json.dump(payload,handle,ensure_ascii=False,indent=2); handle.write('\n')
        handle.flush(); os.fsync(handle.fileno())
    os.replace(temp,path)
    try:
        fd=os.open(str(path.parent),os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    except OSError: pass

def _read_jsonl(path):
    path=Path(path)
    if not path.is_file(): return []
    rows=[]
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip(): rows.append(json.loads(line))
    return rows

def _append_jsonl(path, row):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a',encoding='utf-8') as handle:
        handle.write(json.dumps(row,ensure_ascii=False)+'\n')
        handle.flush(); os.fsync(handle.fileno())

def fetch_baostock_st(symbols,start,end,trade_dates,session=None,checkpoint_path=None,data_path=None,completed_symbols=None):
    out=[]; tasks=[]; target={str(value).replace('-','').strip() for value in trade_dates}
    completed_symbols = completed_symbols if completed_symbols is not None else set()
    existing_ids={str(row.get('source_record_id')) for row in _read_jsonl(data_path)} if data_path else set()
    checkpoint={}
    if checkpoint_path and Path(checkpoint_path).is_file():
        try: checkpoint=json.loads(Path(checkpoint_path).read_text(encoding='utf-8'))
        except (OSError,json.JSONDecodeError): checkpoint={}
    remaining_symbols=[symbol for symbol in symbols if symbol not in completed_symbols]
    if session is None and remaining_symbols:
        first_symbol=remaining_symbols[0]
        checkpoint.update({'schema_version':1,'in_progress_task':{'dataset_id':'historical_st_board_rules','symbol':first_symbol},
                           'completed_st_symbols':sorted(completed_symbols),
                           'updated_at':datetime.now(timezone.utc).isoformat()})
        if checkpoint_path: _atomic_json(checkpoint_path,checkpoint)
        pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0') or 0)
        if pause>0: time.sleep(min(pause,30))
        try:
            bs=importlib.import_module('baostock')
            login=bs.login()
            if getattr(login,'error_code','0')!='0':
                raise RuntimeError(str(getattr(login,'error_msg','BaoStock login failed')))
            session=bs
        except Exception as exc:
            error=f'{type(exc).__name__}: {exc}'
            for symbol in remaining_symbols:
                task={'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'blocked_provider','reason':error}
                tasks.append(task)
            checkpoint.update({'in_progress_task':None,'last_attempt':{'dataset_id':'historical_st_board_rules',
                               'symbol':first_symbol,'status':'blocked_provider','reason':error},
                               'completed_st_symbols':sorted(completed_symbols),
                               'updated_at':datetime.now(timezone.utc).isoformat()})
            if checkpoint_path: _atomic_json(checkpoint_path,checkpoint)
            return out,tasks
    for symbol in symbols:
        if symbol in completed_symbols:
            tasks.append({'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'skipped_completed','row_count':0})
            continue
        checkpoint.update({'schema_version':1,'in_progress_task':{'dataset_id':'historical_st_board_rules','symbol':symbol},
                           'completed_st_symbols':sorted(completed_symbols),
                           'updated_at':datetime.now(timezone.utc).isoformat()})
        if checkpoint_path: _atomic_json(checkpoint_path,checkpoint)
        pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0') or 0)
        if pause>0: time.sleep(min(pause,30))
        try:
            rs=session.query_history_k_data_plus(symbol,ST_FIELDS,start_date=start,end_date=end,frequency='d',adjustflag='3')
            if getattr(rs,'error_code','0')!='0': raise RuntimeError(str(getattr(rs,'error_msg','BaoStock query failed')))
            n=0
            while rs.next():
                row=rs.get_row_data()
                if len(row)!=4: raise RuntimeError('malformed BaoStock ST row')
                day,code,tradestatus,is_st=row
                day=str(day).strip()
                if day.replace('-','') not in target: continue
                if tradestatus not in ('0','1') or is_st not in ('0','1'): raise RuntimeError('unknown BaoStock tradestatus/isST value')
                record={'dataset_id':'historical_st_board_rules','source_record_id':f'historical_st_board_rules:{code}:{day}','report_period':'UNKNOWN','source_public_at':'UNKNOWN','trade_date':day,'symbol':code,'risk_warning':is_st=='1','is_trading':tradestatus=='1','status':'suspended' if tradestatus=='0' else ('st' if is_st=='1' else 'normal'),'first_public_at':None,'known_at':datetime.now(timezone.utc).isoformat(),'captured_at':datetime.now(timezone.utc).isoformat(),'source':'BaoStock.isST','source_record':{'date':day,'code':code,'tradestatus':tradestatus,'isST':is_st}}
                if record['source_record_id'] not in existing_ids:
                    if data_path: _append_jsonl(data_path,record)
                    out.append(record); existing_ids.add(record['source_record_id'])
                n+=1
            task={'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'candidate_rows_acquired' if n else 'empty_unverified','row_count':n}
            tasks.append(task)
            if n: completed_symbols.add(symbol)
            checkpoint.update({'in_progress_task':None,'completed_st_symbols':sorted(completed_symbols),
                               'last_attempt':task,'updated_at':datetime.now(timezone.utc).isoformat()})
            if checkpoint_path: _atomic_json(checkpoint_path,checkpoint)
        except Exception as e:
            task={'symbol':symbol,'dataset_id':'historical_st_board_rules','status':'failed','error':f'{type(e).__name__}: {e}'}
            tasks.append(task)
            checkpoint.update({'in_progress_task':None,'last_attempt':task,
                               'completed_st_symbols':sorted(completed_symbols),
                               'updated_at':datetime.now(timezone.utc).isoformat()})
            if checkpoint_path: _atomic_json(checkpoint_path,checkpoint)
    return out,tasks

def collect(dates,securities,outdir,token=None,baostock_session=None,contract_artifact_root=None,limit_pool_provider=None):
    if not dates or not securities: raise ValueError('dates and securities required')
    root=Path(outdir); root.mkdir(parents=True,exist_ok=True)
    data=root/'price_limit_st_status.jsonl'; checkpoint_path=root/'checkpoint.json'
    token=token if token is not None else os.environ.get('TUSHARE_TOKEN','')
    checkpoint_existed=checkpoint_path.is_file()
    if checkpoint_existed:
        try: checkpoint=json.loads(checkpoint_path.read_text(encoding='utf-8'))
        except (OSError,json.JSONDecodeError) as exc: raise ValueError(f'invalid collector checkpoint: {exc}')
        if checkpoint.get('schema_version')!=1: raise ValueError('unsupported collector checkpoint schema')
    else:
        checkpoint={'schema_version':1,'completed_st_symbols':[],'completed_price_limit_dates':[],
                    'in_progress_task':None,'created_at':datetime.now(timezone.utc).isoformat()}
    checkpoint.setdefault('completed_st_symbols',[])
    checkpoint.setdefault('completed_price_limit_dates',[])
    completed_st=set(checkpoint['completed_st_symbols'])
    completed_price=set(checkpoint['completed_price_limit_dates'])
    checkpoint['resume_count']=int(checkpoint.get('resume_count',0))+(1 if checkpoint_existed else 0)
    checkpoint['updated_at']=datetime.now(timezone.utc).isoformat()
    _atomic_json(checkpoint_path,checkpoint)
    st_start=datetime.strptime(min(dates),'%Y%m%d').date().isoformat()
    st_end=datetime.strptime(max(dates),'%Y%m%d').date().isoformat()
    try:
        st_rows,st_tasks=fetch_baostock_st(
            securities,st_start,st_end,dates,session=baostock_session,
            checkpoint_path=checkpoint_path,data_path=data,completed_symbols=completed_st
        )
    except Exception as exc:
        # Preserve a machine-readable blocked task and still emit both domain
        # packages; provider login/network failures must never erase the domain.
        st_rows=[]
        st_tasks=[{'dataset_id':'historical_st_board_rules','status':'failed',
                   'symbol':'*','row_count':0,
                   'error':f'{type(exc).__name__}: {exc}'}]
        blocked_symbol=(checkpoint.get('in_progress_task') or {}).get('symbol') or (securities[0] if securities else '*')
        checkpoint.update({'in_progress_task':None,
                           'last_attempt':{'symbol':blocked_symbol,'status':'blocked_provider',
                                           'error':f'{type(exc).__name__}: {exc}'},
                           'updated_at':datetime.now(timezone.utc).isoformat()})
        _atomic_json(checkpoint_path,checkpoint)
    persisted_ids={str(row.get('source_record_id')) for row in _read_jsonl(data)}
    for row in st_rows:
        if str(row.get('source_record_id')) not in persisted_ids:
            _append_jsonl(data,row); persisted_ids.add(str(row.get('source_record_id')))
    checkpoint=json.loads(checkpoint_path.read_text(encoding='utf-8'))
    # Reconcile the in-memory task outcomes with the durable checkpoint. Only
    # acquired rows are complete; empty_unverified remains retryable.
    completed_st=set(checkpoint.get('completed_st_symbols',[]))
    completed_st.update(
        str(task.get('symbol')) for task in st_tasks
        if task.get('status') == 'candidate_rows_acquired' and int(task.get('row_count',0)) > 0
    )
    checkpoint['completed_st_symbols']=sorted(completed_st)
    checkpoint['in_progress_task']=None
    checkpoint['updated_at']=datetime.now(timezone.utc).isoformat()
    _atomic_json(checkpoint_path,checkpoint)
    completed_price=set(checkpoint.get('completed_price_limit_dates',[]))
    tasks=list(st_tasks)
    for day in dates:
        if day in completed_price:
            tasks.append({'date':day,'dataset_id':'historical_price_limit_rules','status':'skipped_completed'})
            continue
        if not token:
            fallback_error=None
            try:
                fallback_rows=(limit_pool_provider(day,securities) if limit_pool_provider is not None
                               else fetch_eastmoney_limit_pool_prices(day,securities))
            except Exception as exc:
                fallback_rows=[]
                fallback_error=f'{type(exc).__name__}: {exc}'
            if fallback_rows:
                for row in fallback_rows:
                    symbol=str(row.get('ts_code') or row.get('symbol') or '')
                    side=str(row.get('limit_side') or '')
                    record={'dataset_id':'historical_price_limit_rules',
                            'source_record_id':f'historical_price_limit_rules:{symbol}:{day}:{side}',
                            'report_period':'UNKNOWN','source_public_at':'UNKNOWN','trade_date':day,
                            'symbol':symbol,'up_limit':row.get('up_limit'),'down_limit':row.get('down_limit'),
                            'observed_limit_price':row.get('observed_limit_price'),
                            'observation_scope':'limit_hit_only','first_public_at':None,
                            'known_at':datetime.now(timezone.utc).isoformat(),
                            'captured_at':datetime.now(timezone.utc).isoformat(),
                            'source':row.get('source_provider') or 'AkShare/Eastmoney limit-hit pools',
                            'source_record':row.get('source_record') or row}
                    if record['source_record_id'] not in {str(x.get('source_record_id')) for x in _read_jsonl(data)}:
                        _append_jsonl(data,record)
                task={'date':day,'dataset_id':'historical_price_limit_rules',
                      'status':'candidate_rows_acquired','row_count':len(fallback_rows),
                      'source':'AkShare/Eastmoney limit-hit pools','scope':'limit_hit_only',
                      'full_security_coverage':False,'tushare_token_configured':False}
            else:
                task={'date':day,'dataset_id':'historical_price_limit_rules','status':'blocked_credentials',
                      'reason':'TUSHARE_TOKEN is not configured and no matching Eastmoney limit-hit rows were available',
                      'fallback_error':fallback_error}
            tasks.append(task)
            checkpoint.update({'in_progress_task':None,'last_attempt':task,'updated_at':datetime.now(timezone.utc).isoformat()})
            _atomic_json(checkpoint_path,checkpoint)
            continue
        task_id=f'historical_price_limit_rules:{day}'
        checkpoint.update({'in_progress_task':{'dataset_id':'historical_price_limit_rules','date':day},
                           'completed_price_limit_dates':sorted(completed_price),
                           'updated_at':datetime.now(timezone.utc).isoformat()})
        _atomic_json(checkpoint_path,checkpoint)
        pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0') or 0)
        if pause>0: time.sleep(min(pause,30))
        try:
            rows=post_all(token,'stk_limit',{'trade_date':day},'trade_date,ts_code,up_limit,down_limit')
            for row in rows:
                record={'dataset_id':'historical_price_limit_rules','source_record_id':f'historical_price_limit_rules:{row.get("ts_code")}:{day}',
                        'report_period':'UNKNOWN','source_public_at':'UNKNOWN','trade_date':day,'symbol':row.get('ts_code'),
                        'first_public_at':None,'known_at':datetime.now(timezone.utc).isoformat(),'captured_at':datetime.now(timezone.utc).isoformat(),
                        'source':'Tushare Pro.stk_limit','source_record':row}
                if record['source_record_id'] not in {str(x.get('source_record_id')) for x in _read_jsonl(data)}:
                    _append_jsonl(data,record)
            task={'date':day,'dataset_id':'historical_price_limit_rules',
                  'status':'candidate_rows_acquired' if rows else 'empty_unverified','row_count':len(rows)}
            tasks.append(task)
            if rows: completed_price.add(day)
            checkpoint.update({'in_progress_task':None,'completed_price_limit_dates':sorted(completed_price),
                               'last_attempt':task,'updated_at':datetime.now(timezone.utc).isoformat()})
            _atomic_json(checkpoint_path,checkpoint)
        except Exception as e:
            task={'date':day,'dataset_id':'historical_price_limit_rules','status':'failed','error':f'{type(e).__name__}: {e}'}
            tasks.append(task)
            checkpoint.update({'in_progress_task':None,'last_attempt':task,'updated_at':datetime.now(timezone.utc).isoformat()})
            _atomic_json(checkpoint_path,checkpoint)
    all_rows=_read_jsonl(data)
    counts={'price_limit_rows':sum(x.get('dataset_id')=='historical_price_limit_rules' for x in all_rows),
            'st_status_rows':sum(x.get('dataset_id')=='historical_st_board_rules' for x in all_rows),
            'empty_unverified':sum(t.get('status')=='empty_unverified' for t in tasks),
            'failed':sum(t.get('status')=='failed' for t in tasks),
            'blocked_credentials':sum(t.get('status')=='blocked_credentials' for t in tasks),
            'blocked_provider':sum(t.get('status')=='blocked_provider' for t in tasks)}
    manifest={'datasets':['historical_price_limit_rules','historical_st_board_rules'],
              'sources':['Tushare Pro.stk_limit or AkShare/Eastmoney limit-hit pools','BaoStock.isST'],'date_count':len(dates),
              'date_range':[min(dates),max(dates)],'security_count':len(securities),
              'tasks':tasks,'counts':counts,'data_file':data.name,
              'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest() if data.exists() else hashlib.sha256(b'').hexdigest(),
              'checkpoint_file':checkpoint_path.name,'checkpoint_sha256':hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
              'captured_at':datetime.now(timezone.utc).isoformat(),'strict_pit_ready':False,
              'limitations':['BaoStock ST status is collected per supplied security; full-market coverage requires the complete historical securities universe, including delisted securities and historical code aliases.',
                             'A missing BaoStock row is not interpreted as normal status.',
                             'Tushare Pro stk_limit is the complete daily source; without its token, Eastmoney fallback records only stocks observed hitting upper/lower limits and leaves all other securities uncovered.',
                             'The first workflow probes one date and a small security sample; full history requires all trading dates and full-universe pagination.',
                             'Daily price-limit observations do not replace official rulebook versions, IPO no-limit windows or board-rule effective-date evidence.',
                             'Provider dates are not verified first-public timestamps.']}
    _atomic_json(root/'manifest.json',manifest)
    if contract_artifact_root is not None:
        contract_root=Path(contract_artifact_root); contract_root.mkdir(parents=True,exist_ok=True)
        for domain in ('historical_price_limit_rules','historical_st_board_rules'):
            domain_root=contract_root/domain
            (domain_root/'task-evidence').mkdir(parents=True,exist_ok=True)
            row_evidence_dir=domain_root/'row-evidence'
            row_evidence_dir.mkdir(parents=True,exist_ok=True)
            domain_rows=[row for row in all_rows if row.get('dataset_id')==domain]
            domain_tasks=[task for task in tasks if task.get('dataset_id')==domain]
            raw_path=domain_root/'raw.jsonl'; normalized_path=domain_root/'normalized.jsonl'
            domain_checkpoint=domain_root/'checkpoint.json'
            raw_lines=[]; normalized_lines=[]
            for row in domain_rows:
                raw_line=json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n'
                raw_lines.append(raw_line)
                raw_record_hash=hashlib.sha256(raw_line.encode('utf-8')).hexdigest()
                normalized=dict(row)
                evidence_name='known-at-'+hashlib.sha256(str(row.get('source_record_id')).encode('utf-8')).hexdigest()[:20]+'.json'
                evidence_path=row_evidence_dir/evidence_name
                _atomic_json(evidence_path,{'source_url':('https://www.baostock.com/baostock/index.php/DocIndex' if domain=='historical_st_board_rules' else ('https://www.eastmoney.com/' if 'Eastmoney' in str(row.get('source')) else API)),
                    'source_record_id':row.get('source_record_id'),'known_at':row.get('known_at'),
                    'raw_record_sha256':raw_record_hash})
                normalized['known_at_evidence']={'path':f'row-evidence/{evidence_name}',
                    'sha256':hashlib.sha256(evidence_path.read_bytes()).hexdigest()}
                normalized['source_record_hash']=raw_record_hash
                normalized_lines.append(json.dumps(normalized,ensure_ascii=False,separators=(',',':'))+'\n')
            raw_text=''.join(raw_lines); normalized_text=''.join(normalized_lines)
            for path,value in ((raw_path,raw_text),(normalized_path,normalized_text)):
                with path.open('w',encoding='utf-8') as handle:
                    handle.write(value); handle.flush(); os.fsync(handle.fileno())
            checkpoint_payload={'dataset_id':domain,'state':checkpoint,'tasks':domain_tasks}
            _atomic_json(domain_checkpoint,checkpoint_payload)
            task_manifest=[]
            for index,task in enumerate(domain_tasks,1):
                evidence_path=domain_root/'task-evidence'/f'task-{index:04d}.json'
                source_url=('https://www.baostock.com/baostock/index.php/DocIndex' if domain=='historical_st_board_rules' else ('https://www.eastmoney.com/' if any('Eastmoney' in str(row.get('source')) for row in domain_rows) else API))
                evidence={'source_url':source_url,'dataset_id':domain,'task':task,
                          'collector_manifest_sha256':hashlib.sha256((root/'manifest.json').read_bytes()).hexdigest()}
                _atomic_json(evidence_path,evidence)
                normalized_task = dict(task)
                if normalized_task.get('status') == 'candidate_rows_acquired':
                    normalized_task['source_status'] = 'candidate_rows_acquired'
                    normalized_task['status'] = 'acquired'
                task_manifest.append({**normalized_task,'evidence':{'path':f'task-evidence/{evidence_path.name}',
                    'sha256':hashlib.sha256(evidence_path.read_bytes()).hexdigest()}})
            shutil.copyfile(Path(__file__),domain_root/'collector.py')
            source_url=('https://www.baostock.com/baostock/index.php/DocIndex' if domain=='historical_st_board_rules' else ('https://www.eastmoney.com/' if any('Eastmoney' in str(row.get('source')) for row in domain_rows) else API))
            coverage_path=domain_root/'coverage-evidence.json'
            expected_units=securities if domain=='historical_st_board_rules' else dates
            observed_units=sorted({
                task.get('symbol') if domain=='historical_st_board_rules' else (task.get('trade_date') or task.get('date'))
                for task in domain_tasks if task.get('status') in ('candidate_rows_acquired','acquired')
            })
            coverage_payload={
                'coverage_schema':'longxing.coverage-reconciliation.v1',
                'method':'baostock_security_task_inventory' if domain=='historical_st_board_rules' else 'tushare_or_eastmoney_observed_limit_hit_date_inventory',
                'requested_start':datetime.strptime(min(dates),'%Y%m%d').date().isoformat(),
                'requested_end':datetime.strptime(max(dates),'%Y%m%d').date().isoformat(),
                'expected_units':sorted(expected_units),
                'observed_units':observed_units,
                'missing_units':sorted(set(expected_units)-set(observed_units)),
                'source_manifest_sha256':hashlib.sha256((root/'manifest.json').read_bytes()).hexdigest(),
                'scope':'bounded supplied security/date sample only; not full historical market coverage',
            }
            _atomic_json(coverage_path,coverage_payload)
            package_manifest={
                'schema':'longxing.collector-contract.v2','contract_version':'v2',
                'dataset_id':domain,'acceptance_tier':'T2_CORPORATE_CONTEXT','run_id':os.environ.get('GITHUB_RUN_ID'),
                'collector_entrypoint':{'path':'collector.py','sha256':hashlib.sha256((domain_root/'collector.py').read_bytes()).hexdigest()},
                'created_at':manifest['captured_at'],
                'source':{'name':'BaoStock' if domain=='historical_st_board_rules' else 'Tushare Pro / AkShare Eastmoney',
                          'version':'daily ST flags' if domain=='historical_st_board_rules' else 'stk_limit endpoint with explicitly partial limit-hit fallback'},
                'parameters':{'trade_dates':dates,'securities':securities,'token_configured':bool(token)},
                'time_window':{'start':datetime.strptime(min(dates),'%Y%m%d').date().isoformat(),
                               'end':datetime.strptime(max(dates),'%Y%m%d').date().isoformat()},
                'tasks':task_manifest,
                'counts':{'failed':sum(t.get('status')=='failed' for t in domain_tasks),
                          'empty_unverified':sum(t.get('status')=='empty_unverified' for t in domain_tasks),
                          'blocked_credentials':sum(t.get('status')=='blocked_credentials' for t in domain_tasks),
                          'blocked_provider':sum(t.get('status')=='blocked_provider' for t in domain_tasks),
                          'duplicate_primary_keys':0},
                'coverage':{'complete':False,
                            'universe':'BaoStock ST rows plus Tushare full daily limit rows or Eastmoney limit-hit-only observations; delisted/historical universe and non-hit limit prices are not proven',
                            'evidence':[{'path':'coverage-evidence.json','sha256':hashlib.sha256(coverage_path.read_bytes()).hexdigest()}],
                            'limitations':['Bounded smoke sample; no complete full-history reconciliation.',
                                           'BaoStock end-date available universe is not delisted-security complete.',
                                           'Without Tushare credentials, fallback covers only securities observed in Eastmoney up/down limit pools; non-hit securities remain uncovered.',
                                           'No official rulebook-version or historical first-public timestamp chain.']},
                'pagination':{'mode':'date_window','pages_fetched':len(domain_tasks),'resumed':checkpoint.get('resume_count',0)>0,
                              'resume_verified':False,
                              'checkpoint':{'path':'checkpoint.json','sha256':hashlib.sha256(domain_checkpoint.read_bytes()).hexdigest()}},
                'files':{'raw':{'path':'raw.jsonl','sha256':hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                         'normalized':{'path':'normalized.jsonl','sha256':hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
                'tests':{'unit_tests_passed':os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1',
                         'unit_test_run_id':os.environ.get('GITHUB_RUN_ID') if os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1' else None,
                         'live_api_passed':bool(domain_rows),'live_run_id':os.environ.get('GITHUB_RUN_ID') if domain_rows else None,
                         'forced_kill_resume_passed':False},
                'primary_key_fields':['dataset_id','source_record_id'],'strict_pit_ready':False,
                'timestamp_limitations':['BaoStock/Tushare source publication and system-known times are not independently evidenced.']
            }
            _atomic_json(domain_root/'manifest.json',package_manifest)
    return manifest

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--trade-dates-file'); p.add_argument('--securities-file')
 p.add_argument('--build-inputs-from-baostock',action='store_true')
 p.add_argument('--start-date'); p.add_argument('--end-date')
 p.add_argument('--max-securities',type=int,default=0,help='optional smoke-test cap; 0 means provider-returned universe')
 p.add_argument('--output-dir',default='artifacts/price-limit-st-rules')
 p.add_argument('--contract-artifact-root',default=None)
 a=p.parse_args()
 try:
  if a.build_inputs_from_baostock:
   if not a.start_date or not a.end_date: raise ValueError('--start-date and --end-date are required with --build-inputs-from-baostock')
   datetime.strptime(a.start_date,'%Y-%m-%d'); datetime.strptime(a.end_date,'%Y-%m-%d')
   dates,securities=fetch_baostock_inputs(a.start_date,a.end_date)
   if a.max_securities>0: securities=securities[:a.max_securities]
   root=Path(a.output_dir); root.mkdir(parents=True,exist_ok=True)
   (root/'trade_dates.txt').write_text('\\n'.join(dates)+'\n',encoding='utf-8')
   (root/'securities.txt').write_text('\\n'.join(securities)+'\n',encoding='utf-8')
  else:
   if not a.trade_dates_file or not a.securities_file: raise ValueError('provide input files or --build-inputs-from-baostock')
   dates=read_dates(a.trade_dates_file); securities=read_lines(a.securities_file)
  r=collect(dates,securities,a.output_dir,contract_artifact_root=a.contract_artifact_root)
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
 print(json.dumps({'counts':r['counts'],'trade_dates':len(dates),'securities':len(securities),'universe_boundary':'BaoStock end-date available universe; delisted universe not proven'},ensure_ascii=False))
 return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())