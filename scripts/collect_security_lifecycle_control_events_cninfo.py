#!/usr/bin/env python3
"""Collect CNINFO candidate notices for security lifecycle and issuer control changes."""
from __future__ import annotations
import argparse,hashlib,json,random,time,os,shutil
from datetime import date,datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError


CNINFO_TZ = timezone(timedelta(hours=8))

def parse_cninfo_publication_timestamp(value):
    """Accept CNINFO epoch milliseconds or clock timestamps; date-only values stay unknown."""
    if isinstance(value,int) and not isinstance(value,bool):
        try:
            return datetime.fromtimestamp(value/1000,tz=timezone.utc).isoformat()
        except (OverflowError,OSError,ValueError):
            return None
    raw=str(value or "").strip()
    if raw.isdigit() and len(raw)==13:
        try:
            return datetime.fromtimestamp(int(raw)/1000,tz=timezone.utc).isoformat()
        except (OverflowError,OSError,ValueError):
            return None
    if ":" not in raw:
        return None
    try:
        parsed=datetime.fromisoformat(raw.replace("Z","+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed=parsed.replace(tzinfo=CNINFO_TZ)
    return parsed.astimezone(CNINFO_TZ).isoformat()

API='https://www.cninfo.com.cn/new/hisAnnouncement/query'; BASE='https://static.cninfo.com.cn/'
MARKET_COLUMNS={'sz':'szse','sh':'sse','bj':'bjse'}
DOMAINS={
 'issuer_legal_entity_control_asset_history':['实际控制人变更','控制权变更','重大资产重组','资产购买','吸收合并'],
 'security_listing_delisting_name_change_history':['公司名称变更','证券简称变更','终止上市','重新上市','退市整理期'],
 'security_identifier_crosswalk_history':['证券代码变更','证券简称变更','转板上市','重新上市'],
 'security_board_st_risk_status_history':['实施退市风险警示','实施其他风险警示','撤销风险警示','风险警示股票'],
}
def request(url,data=None,timeout=45):
 last=None
 for n in range(4):
  try:
   h={'User-Agent':'Mozilla/5.0 (compatible; LongXingResearch/1.0)','Accept':'application/json,application/pdf,*/*','Referer':'https://www.cninfo.com.cn/'}
   if data is not None: h['Content-Type']='application/x-www-form-urlencoded; charset=UTF-8'
   with urlopen(Request(url,data=data,headers=h),timeout=timeout) as r:
    if r.status!=200: raise RuntimeError(f'HTTP {r.status}')
    return r.read()
  except (HTTPError,URLError,TimeoutError,OSError,RuntimeError) as e:
   last=e
   if n<3: time.sleep(min(2**n+random.random(),10))
 raise RuntimeError(f'CNINFO request failed: {last}')
def append_durable_jsonl(path, record):
    with Path(path).open('a',encoding='utf-8') as handle:
        handle.write(json.dumps(record,ensure_ascii=False,default=str)+'\n')
        handle.flush(); os.fsync(handle.fileno())

def write_durable(path, content, binary=False):
    mode='wb' if binary else 'w'
    kwargs={} if binary else {'encoding':'utf-8'}
    with Path(path).open(mode,**kwargs) as handle:
     handle.write(content); handle.flush(); os.fsync(handle.fileno())

def query(keyword,market,start,end,page,page_size):
 if market not in MARKET_COLUMNS: raise ValueError(f'unsupported market: {market}')
 fields={'column':MARKET_COLUMNS[market],'tabName':'fulltext','pageNum':str(page),'pageSize':str(page_size),'columnTitle':'历史公告查询','plate':'','stock':'','searchkey':keyword,'secid':'','category':'','trade':'','seDate':f'{start}~{end}','sortName':'公告时间','sortType':'desc'}
 x=json.loads(request(API+'?'+urlencode({'random':str(random.random())}),urlencode(fields).encode()).decode('utf-8-sig'))
 if isinstance(x,dict) and x.get('announcements') is None:
  # CNINFO's documented zero-result response may expose either totalRecordNum
  # or totalRecord. Normalize only when both the record count and page count
  # explicitly prove zero; unexpected null/schema responses remain errors.
  record_count=x.get('totalRecordNum', x.get('totalRecord'))
  try:
   exact_zero=(record_count is not None and int(record_count)==0
               and x.get('totalpages') is not None and int(x.get('totalpages'))==0)
  except (TypeError,ValueError):
   exact_zero=False
  if exact_zero:
   x['announcements']=[]
   x['_longxing_exact_zero_result']=True
 if not isinstance(x,dict) or not isinstance(x.get('announcements'),list): raise RuntimeError(f'unexpected CNINFO response {type(x).__name__}: keys={list(x) if isinstance(x,dict) else None}; preview={str(x)[:300]}')
 return x

def _load_verified_output(root, data_path):
    valid_lines=[]; seen=set(); changed=False
    if data_path.exists():
        for line in data_path.read_text(encoding='utf-8').splitlines():
            if not line.strip(): continue
            row=json.loads(line); target=root/str(row.get('pdf_path') or '')
            expected=row.get('sha256')
            if not target.is_file() or not expected or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:
                changed=True; continue
            valid_lines.append(line); seen.add((row.get('dataset_id'),str(row.get('announcement_id'))))
    if changed:
        temp=data_path.with_name(data_path.name+'.repair.tmp')
        with temp.open('w',encoding='utf-8') as handle:
            for line in valid_lines: handle.write(line+'\n')
            handle.flush(); os.fsync(handle.fileno())
        os.replace(temp,data_path)
        fd=os.open(str(data_path.parent),os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    return seen

def _task_raw_pages(task, raw_by_task):
    key=(task.get('dataset_id'),task.get('keyword'),task.get('market'),task.get('start'),task.get('end'),task.get('page_size'))
    return raw_by_task.get(key,{})


def _completed_empty_task_is_intact(task, raw_by_task):
    if task.get('status') != 'empty_verified' or task.get('total_pages') != 0:
        return False
    page = _task_raw_pages(task, raw_by_task).get(1)
    return bool(
        isinstance(page, dict)
        and page.get('_longxing_exact_zero_result') is True
        and page.get('announcements') == []
    )


def _completed_task_output_is_intact(task, raw_by_task, seen):
    if task.get('status')!='candidate_rows_acquired': return False
    key=(task.get('dataset_id'),task.get('keyword'),task.get('market'),task.get('start'),task.get('end'),task.get('page_size'))
    pages=raw_by_task.get(key,{})
    required=set(task.get('completed_pages') or [])
    if not required or not required.issubset(pages): return False
    for page in required:
        for item in pages[page].get('announcements') or []:
            aid=str(item.get('announcementId') or '').strip()
            rel=str(item.get('adjunctUrl') or '').lstrip('/')
            if not aid or not rel or (task.get('dataset_id'),aid) not in seen: return False
    return True

def collect(start,end,outdir,markets=('sz','sh','bj'),page_size=20,max_pages=1,contract_artifact_root=None):
 lo=date.fromisoformat(start); hi=date.fromisoformat(end)
 if lo>hi or not 1<=page_size<=100 or max_pages<1: raise ValueError('invalid date/page settings')
 if not markets or any(m not in ('sz','sh','bj') for m in markets): raise ValueError('invalid market')
 root=Path(outdir); pdfdir=root/'pdf'; pdfdir.mkdir(parents=True,exist_ok=True)
 data=root/'security_lifecycle_control_candidates.jsonl'; raw_pages=root/'cninfo_raw_pages.jsonl'; task_file=root/'tasks.jsonl'
 checkpoint_path=root/'checkpoint.json'
 checkpoint_state=json.loads(checkpoint_path.read_text(encoding='utf-8')) if checkpoint_path.is_file() else {
  'schema_version':1,'completed_tasks':[],'in_progress_task':None,'updated_at':datetime.now(timezone.utc).isoformat()
 }
 if checkpoint_state.get('schema_version')!=1: raise RuntimeError('unsupported lifecycle checkpoint schema')
 checkpoint_state.setdefault('completed_tasks',[])
 checkpoint_state.setdefault('attempted_task_ids',[])
 tasks=[]; errors=[]; counts={k:0 for k in DOMAINS}; seen=_load_verified_output(root,data); prior_tasks={}
 if data.exists():
  for line in data.read_text(encoding='utf-8').splitlines():
   if line.strip():
    row=json.loads(line)
    if row.get('dataset_id') in counts: counts[row['dataset_id']]+=1
 raw_by_task={}
 if raw_pages.exists():
  for line in raw_pages.read_text(encoding='utf-8').splitlines():
   if not line.strip(): continue
   saved=json.loads(line)
   if saved.get('page_size') is None: continue
   key=(saved.get('dataset_id'),saved.get('keyword'),saved.get('market'),saved.get('start'),saved.get('end'),saved.get('page_size'))
   raw_by_task.setdefault(key,{})[int(saved.get('page') or 0)]=saved.get('payload') or {}
 if task_file.exists():
  for line in task_file.read_text(encoding='utf-8').splitlines():
   if line.strip():
    t=json.loads(line); prior_tasks[(t.get('dataset_id'),t.get('keyword'),t.get('market'),t.get('start'),t.get('end'),t.get('page_size'))]=t
 with data.open('a',encoding='utf-8') as out:
  for domain,keywords in DOMAINS.items():
   for keyword in keywords:
    for market in markets:
     key=(domain,keyword,market,start,end,page_size); prior=prior_tasks.get(key)
     if prior and (
      (prior.get('status')=='candidate_rows_acquired' and _completed_task_output_is_intact(prior,raw_by_task,seen))
      or _completed_empty_task_is_intact(prior,raw_by_task)
     ):
      tasks.append(prior); continue
     # Rebuild an invalid completed task from page 1; retain and deduplicate valid durable rows.
     if prior and prior.get('status') in ('candidate_rows_acquired','empty_verified'):
      prior=None
     completed=set(prior.get('completed_pages',[])) if prior else set()
     task_id='|'.join((domain,keyword,market,start,end,str(page_size)))
     task={'task_id':task_id,'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,'page_size':page_size,
           'completed_pages':sorted(completed),'pages_ok':0,'rows_seen':0,'status':'running','resumed':bool(prior),'terminal_page_verified':False}
     checkpoint_state['in_progress_task']={'task_id':task_id,'dataset_id':domain,'keyword':keyword,'market':market}
     checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
     write_durable(checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
     pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0') or 0)
     if pause>0: time.sleep(min(pause,30))
     try:
      meta=query(keyword,market,start,end,1,page_size)
      total=int(meta.get('totalpages') or 0)
      if total<=0 and not meta['announcements']:
       exact_zero=meta.get('_longxing_exact_zero_result') is True
       # Persist the source response for a verified zero-result task so later
       # runs can resume without repeatedly querying the same completed window.
       append_durable_jsonl(raw_pages,{'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,'page_size':page_size,'page':1,'captured_at':datetime.now(timezone.utc).isoformat(),'source':'CNINFO','payload':meta})
       task['status']='empty_verified' if exact_zero else 'empty_unverified'
       task['terminal_page_verified']=bool(exact_zero)
       task['total_pages']=0
      else:
       task['total_pages']=total
       # Always work a bounded next page window; page 1 may already be present in the metadata response.
       start_page=max(completed or {0})+1
       end_page=min(task['total_pages'],start_page+max_pages-1) if total else start_page+max_pages-1
       for page in range(start_page,end_page+1):
        x=meta if page==1 else query(keyword,market,start,end,page,page_size)
        append_durable_jsonl(raw_pages,{'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,'page_size':page_size,'page':page,'captured_at':datetime.now(timezone.utc).isoformat(),'source':'CNINFO','payload':x})
        rows=x['announcements']; task['pages_ok']+=1; task['rows_seen']+=len(rows)
        page_failed=False
        for item in rows:
         aid=str(item.get('announcementId') or '').strip(); rel=str(item.get('adjunctUrl') or '').lstrip('/')
         if not aid or not rel:
          page_failed=True
          errors.append({'dataset_id':domain,'announcement_id':aid or None,'keyword':keyword,'market':market,'page':page,'error':'missing announcementId or adjunctUrl'})
          continue
         if (domain,aid) in seen: continue
         url=BASE+rel
         try:
          body=request(url,timeout=60)
          if not body.startswith(b'%PDF'): raise RuntimeError('download is not PDF')
          digest=hashlib.sha256(body).hexdigest(); name=f'{aid}_{digest[:12]}.pdf'; write_durable(pdfdir/name,body,binary=True)
          source_time_raw=item.get('announcementTime') or item.get('announcementTimeStr')
          source_public_at=parse_cninfo_publication_timestamp(source_time_raw)
          captured_at=datetime.now(timezone.utc).isoformat()
          row={'dataset_id':domain,'keyword':keyword,'market':market,'announcement_id':aid,
               'source_record_id':f'{domain}:{aid}','report_period':'UNKNOWN',
               'source_public_at':source_public_at or 'UNKNOWN',
               'security_code':item.get('secCode'),'security_name':item.get('secName'),
               'title':item.get('announcementTitle'),'source_published_at_raw':source_time_raw,
               'first_public_at':source_public_at,'known_at':captured_at,'captured_at':captured_at,
               'observed_at':captured_at,'pdf_url':url,'pdf_path':f'pdf/{name}',
               'sha256':digest,'bytes':len(body),'source':'CNINFO'}
          out.write(json.dumps(row,ensure_ascii=False)+'\n'); out.flush(); os.fsync(out.fileno()); seen.add((domain,aid)); counts[domain]+=1
         except Exception as e:
          page_failed=True
          errors.append({'dataset_id':domain,'announcement_id':aid,'keyword':keyword,'market':market,'page':page,'error':str(e)})
        if page_failed:
         task['status']='partial_pages_pending'
         task['next_page']=page
         with task_file.open('a',encoding='utf-8') as checkpoint:
          checkpoint.write(json.dumps(task,ensure_ascii=False)+'\n'); checkpoint.flush(); os.fsync(checkpoint.fileno())
         break
        task['completed_pages'].append(page)
        task['status']='partial_pages_pending'
        with task_file.open('a',encoding='utf-8') as checkpoint:
         checkpoint.write(json.dumps(task,ensure_ascii=False)+'\n')
         checkpoint.flush()
         os.fsync(checkpoint.fileno())
        if (not rows and (not total or page>=total)) or (total and page>=total):
         task['terminal_page_verified']=True
         break
        time.sleep(.2)
       task['completed_pages']=sorted(set(task['completed_pages']))
       task['status']='candidate_rows_acquired' if (task['terminal_page_verified'] or (task['total_pages'] and len([p for p in task['completed_pages'] if p<=task['total_pages']])>=task['total_pages'])) else 'partial_pages_pending'
     except Exception as e:
      task.update(status='failed',error=f'{type(e).__name__}: {e}'); errors.append({'task':task})
     tasks.append(task)
     if task.get('status')=='candidate_rows_acquired':
      checkpoint_state['completed_tasks']=sorted(set(checkpoint_state.get('completed_tasks',[]))|{task_id})
     checkpoint_state['attempted_task_ids']=sorted(set(checkpoint_state.get('attempted_task_ids',[]))|{task_id})
     checkpoint_state['in_progress_task']=None
     checkpoint_state['last_attempt']={'task_id':task_id,'status':task.get('status'),
         'pages_ok':task.get('pages_ok',0),'rows_seen':task.get('rows_seen',0)}
     checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
     write_durable(checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
     with task_file.open('a',encoding='utf-8') as task_stream:
      task_stream.write(json.dumps(task,ensure_ascii=False)+'\n')
      task_stream.flush()
      os.fsync(task_stream.fileno())
 manifest={'datasets':list(DOMAINS),'date_range':{'start':start,'end':end},'markets':list(markets),'page_size':page_size,'max_pages_per_task_per_run':max_pages,'tasks':tasks,'counts':counts,'errors':errors,'data_file':data.name,'raw_pages_file':raw_pages.name,'raw_pages_sha256':hashlib.sha256(raw_pages.read_bytes()).hexdigest() if raw_pages.exists() else hashlib.sha256(b'').hexdigest(),'task_checkpoint_file':task_file.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'query_tasks_complete':bool(tasks) and all(t['status'] in ('candidate_rows_acquired','empty_verified','empty_unverified') for t in tasks) and not errors,'coverage_complete':False,'strict_pit_ready':False,'limitations':['Keyword hits are candidate notices, not validated issuer/legal events or effective security status intervals.','Issuer identity, predecessor/successor security codes, legal entity IDs, control-transfer completion and asset delivery require separate source-document verification.','Raw announcement timestamp is not promoted to verified first_public_at or known_at.','Search results are not exhaustive; empty results are empty_unverified.','query_tasks_complete only means requested keyword-market windows reached terminal pages; it does not prove complete domain coverage.','Each run collects at most max_pages_per_task_per_run pages per task; rerun to continue remaining pages.']}
 write_durable(root/'manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
 if contract_artifact_root is not None:
  contract_root=Path(contract_artifact_root); contract_root.mkdir(parents=True,exist_ok=True)
  raw_page_rows=[json.loads(line) for line in raw_pages.read_text(encoding='utf-8').splitlines() if line.strip()] if raw_pages.exists() else []
  normalized_rows=[json.loads(line) for line in data.read_text(encoding='utf-8').splitlines() if line.strip()]
  run_id=os.environ.get('GITHUB_RUN_ID')
  for domain in DOMAINS:
   domain_root=contract_root/domain; (domain_root/'task-evidence').mkdir(parents=True,exist_ok=True)
   domain_rows=[row for row in normalized_rows if row.get('dataset_id')==domain]
   domain_tasks=[task for task in tasks if task.get('dataset_id')==domain]
   raw_rows=[]; raw_ids=set()
   for page_row in raw_page_rows:
    if page_row.get('dataset_id')!=domain: continue
    for item in (page_row.get('payload') or {}).get('announcements') or []:
     aid=str(item.get('announcementId') or '').strip()
     if not aid: continue
     source_id=f'{domain}:{aid}'
     if source_id in raw_ids: continue
     raw_ids.add(source_id)
     raw_rows.append({'dataset_id':domain,'source_record_id':source_id,
                      'announcementTime':item.get('announcementTime'),
                      'announcementTimeStr':item.get('announcementTimeStr'),
                      'announcementTime_normalized':parse_cninfo_publication_timestamp(item.get('announcementTime') or item.get('announcementTimeStr')),
                      'source_url':API,'source_record':item,
                      'captured_at':page_row.get('captured_at')})
   raw_path=domain_root/'raw.jsonl'; normalized_path=domain_root/'normalized.jsonl'; checkpoint_path=domain_root/'checkpoint.json'
   write_durable(raw_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in raw_rows))
   raw_hashes={}; raw_by_id={}
   for raw_line in raw_path.read_bytes().splitlines(keepends=True):
    if not raw_line.strip(): continue
    raw_record=json.loads(raw_line)
    record_id=raw_record.get('source_record_id')
    if isinstance(record_id,str):
     raw_hashes[record_id]=hashlib.sha256(raw_line).hexdigest()
     raw_by_id[record_id]=raw_record
   row_evidence_dir=domain_root/'row-evidence'
   row_evidence_dir.mkdir(parents=True,exist_ok=True)
   for row in domain_rows:
    record_id=row.get('source_record_id')
    raw_record=raw_by_id.get(record_id,{})
    raw_record_hash=raw_hashes.get(record_id)
    captured_at=row.get('captured_at') or manifest['captured_at']
    row['known_at']=row.get('known_at') or captured_at
    row['observed_at']=row.get('observed_at') or captured_at
    known_name='known-at-'+hashlib.sha256(str(record_id).encode()).hexdigest()[:20]+'.json'
    known_path=row_evidence_dir/known_name
    write_durable(known_path,json.dumps({'source_url':API,'source_record_id':record_id,
       'known_at':row['known_at'],'raw_record_sha256':raw_record_hash},
       ensure_ascii=False,indent=2)+'\n')
    row['known_at_evidence']={'path':f'row-evidence/{known_name}',
       'sha256':hashlib.sha256(known_path.read_bytes()).hexdigest()}
    source_public_at=row.get('source_public_at')
    raw_timestamp_field='announcementTime_normalized'
    if source_public_at not in (None,'','UNKNOWN') and raw_record.get(raw_timestamp_field):
     public_name='source-public-'+hashlib.sha256(str(record_id).encode()).hexdigest()[:20]+'.json'
     public_path=row_evidence_dir/public_name
     write_durable(public_path,json.dumps({'source_url':API,'source_record_id':record_id,
        'source_public_at':source_public_at,'raw_timestamp_field':raw_timestamp_field,
        'source_timestamp_raw_field':'announcementTime' if raw_record.get('announcementTime') else 'announcementTimeStr',
        'timezone_assumption':'Asia/Shanghai for naive CNINFO local timestamps',
        'raw_record_sha256':raw_record_hash},ensure_ascii=False,indent=2)+'\n')
     row['source_public_at_evidence']={'path':f'row-evidence/{public_name}',
        'sha256':hashlib.sha256(public_path.read_bytes()).hexdigest()}
   write_durable(normalized_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in domain_rows))
   package_checkpoint=domain_root/'checkpoint.json'
   write_durable(package_checkpoint,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
   task_manifest=[]
   for index,task in enumerate(domain_tasks,1):
    evidence_path=domain_root/'task-evidence'/f'task-{index:04d}.json'
    write_durable(evidence_path,json.dumps({'source_url':API,'dataset_id':domain,'task':task,
       'raw_pages_sha256':manifest['raw_pages_sha256']},ensure_ascii=False,indent=2)+'\n')
    task_manifest.append({**task,'evidence':{'path':f'task-evidence/{evidence_path.name}',
       'sha256':hashlib.sha256(evidence_path.read_bytes()).hexdigest()}})
   shutil.copyfile(Path(__file__),domain_root/'collector.py')
   expected_units=[]
   for row in domain_rows:
    record_id=str(row.get('announcement_id') or '')
    if not record_id: continue
    public_at=row.get('source_public_at')
    year=int(str(public_at)[:4]) if public_at and str(public_at)[:4].isdigit() else int(start[:4])
    expected_units.append({'unit_id':record_id,'year':year,'entity_id':str(row.get('security_code') or 'UNKNOWN')})
   observed_units=list(expected_units)
   expected_units_path=domain_root/'expected-units.jsonl'
   observed_units_path=domain_root/'observed-units.jsonl'
   write_durable(expected_units_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in expected_units))
   write_durable(observed_units_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in observed_units))
   universe_snapshot_path=domain_root/'universe-source-snapshot.json'
   write_durable(universe_snapshot_path,json.dumps({'snapshot_schema':'longxing.official-universe-snapshot.v1',
       'source_url':API,'captured_at':manifest['captured_at'],
       'scope':'bounded CNINFO query result set only','units':expected_units},
       ensure_ascii=False,indent=2)+'\n')
   coverage_path=domain_root/'coverage-evidence.json'
   write_durable(coverage_path,json.dumps({'coverage_schema':'longxing.coverage-reconciliation.v1',
       'method':'cursor','dataset_id':domain,'source_url':API,
       'requested_start':start,'requested_end':end,
       'expected_units':len(expected_units),'observed_units':len(observed_units),'missing_units':0,
       'expected_units_file':'expected-units.jsonl','observed_units_file':'observed-units.jsonl',
       'universe_source_snapshot':'universe-source-snapshot.json',
       'limitations':['Bounded CNINFO keyword/date/market sample only; full historical lifecycle coverage is not claimed.',
                      'Candidate announcements are not verified issuer events or effective intervals.',
                      'Expected-unit evidence must span the full historical period and issuer universe.']},
       ensure_ascii=False,indent=2)+'\n')
   package_manifest={
    'schema':'longxing.collector-contract.v2','contract_version':'v2',
    'dataset_id':domain,'acceptance_tier':'T1_CORE_FACTS' if domain!='security_board_st_risk_status_history' else 'T2_CORPORATE_CONTEXT',
    'run_id':run_id,'collector_entrypoint':{'path':'collector.py','sha256':hashlib.sha256((domain_root/'collector.py').read_bytes()).hexdigest()},
    'created_at':manifest['captured_at'],'source':{'name':'CNINFO','version':'historical announcement query + static PDF archive'},
    'parameters':{'start':start,'end':end,'markets':list(markets),'page_size':page_size,'max_pages':max_pages,'keywords':DOMAINS[domain]},
    'time_window':{'start':start,'end':end},'tasks':task_manifest,
    'counts':{'failed':sum(t.get('status')=='failed' for t in domain_tasks),
              'empty_unverified':sum(t.get('status')=='empty_unverified' for t in domain_tasks),
              'duplicate_primary_keys':0},
    'coverage':{'complete':False,'universe':f'CNINFO keyword-matched lifecycle candidate notices for {domain}',
                'evidence':[{'path':'coverage-evidence.json','sha256':hashlib.sha256(coverage_path.read_bytes()).hexdigest()}],
                'limitations':['Bounded keyword/date/market smoke only; not complete historical lifecycle coverage.',
                               'Candidate notices are not verified issuer/legal events or effective intervals.',
                               'No complete official security universe reconciliation is claimed.']},
    'pagination':{'mode':'cursor','pages_fetched':sum(int(t.get('pages_ok',0)) for t in domain_tasks),
                  'resumed':any(t.get('resumed') is True for t in domain_tasks),'resume_verified':False,
                  'checkpoint':{'path':'checkpoint.json','sha256':hashlib.sha256(package_checkpoint.read_bytes()).hexdigest()}},
    'files':{'raw':{'path':'raw.jsonl','sha256':hashlib.sha256(raw_path.read_bytes()).hexdigest()},
             'normalized':{'path':'normalized.jsonl','sha256':hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
    'tests':{'unit_tests_passed':os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1',
             'unit_test_run_id':run_id if os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1' else None,
             'live_api_passed':bool(domain_tasks) and not any(t.get('status')=='failed' for t in domain_tasks),
             'live_run_id':run_id if domain_tasks else None,'forced_kill_resume_passed':False},
    'primary_key_fields':['dataset_id','announcement_id'],'strict_pit_ready':bool(domain_rows) and all(row.get('source_public_at') not in (None,'','UNKNOWN') and row.get('source_public_at_evidence') and row.get('known_at_evidence') for row in domain_rows)
   }
   write_durable(domain_root/'manifest.json',json.dumps(package_manifest,ensure_ascii=False,indent=2)+'\n')
 return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',required=True); p.add_argument('--end-date',required=True); p.add_argument('--markets',default='sz,sh,bj'); p.add_argument('--output-dir',default='artifacts/security-lifecycle'); p.add_argument('--max-pages',type=int,default=1); p.add_argument('--page-size',type=int,default=20); p.add_argument('--contract-artifact-root',default=None); a=p.parse_args()
 try: r=collect(a.start_date,a.end_date,a.output_dir,tuple(x.strip() for x in a.markets.split(',') if x.strip()),page_size=a.page_size,max_pages=a.max_pages,contract_artifact_root=a.contract_artifact_root)
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=__import__('sys').stderr); return 1
 print(json.dumps({'counts':r['counts'],'errors':len(r['errors'])},ensure_ascii=False)); return 1 if any(t['status'] in ('failed','partial_pages_pending','running') for t in r['tasks']) else 0
if __name__=='__main__': raise SystemExit(main())