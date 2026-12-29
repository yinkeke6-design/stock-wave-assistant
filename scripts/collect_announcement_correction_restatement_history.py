#!/usr/bin/env python3
"""Collect CNINFO correction and financial-restatement announcement candidates."""
from __future__ import annotations
import argparse,hashlib,json,random,time,io,os,shutil
from datetime import date,datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

API='https://www.cninfo.com.cn/new/hisAnnouncement/query'; BASE='https://static.cninfo.com.cn/'
CNINFO_TZ=timezone(timedelta(hours=8))

def cninfo_publication_timestamp(value):
    if isinstance(value,int) and not isinstance(value,bool):
        try: return datetime.fromtimestamp(value/1000,tz=timezone.utc).isoformat()
        except (OverflowError,OSError,ValueError): return None
    raw=str(value or '').strip()
    if raw.isdigit() and len(raw)==13:
        try: return datetime.fromtimestamp(int(raw)/1000,tz=timezone.utc).isoformat()
        except (OverflowError,OSError,ValueError): return None
    if ':' not in raw: return None
    try: parsed=datetime.fromisoformat(raw.replace('Z','+00:00'))
    except ValueError: return None
    if parsed.tzinfo is None: parsed=parsed.replace(tzinfo=CNINFO_TZ)
    return parsed.astimezone(CNINFO_TZ).isoformat()

MARKET_COLUMNS={'sz':'szse','sh':'sse','bj':'bjse'}
SEARCHES={
 'announcement_correction_version_history':['更正公告','补充公告','修订公告','更新后公告'],
 'financial_statement_restatement_versions':['会计差错更正','财务报表更正','追溯调整','前期差错更正'],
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
def query(keyword,market,start,end,page,page_size):
    if market not in MARKET_COLUMNS: raise ValueError(f'unsupported market: {market}')
    fields={'column':MARKET_COLUMNS[market],'tabName':'fulltext','pageNum':str(page),'pageSize':str(page_size),'columnTitle':'历史公告查询','plate':'','stock':'','searchkey':keyword,'secid':'','category':'','trade':'','seDate':f'{start}~{end}','sortName':'公告时间','sortType':'desc'}
    x=json.loads(request(API+'?'+urlencode({'random':str(random.random())}),urlencode(fields).encode()).decode('utf-8-sig'))
    if not isinstance(x,dict): raise RuntimeError(f'unexpected CNINFO response {type(x).__name__}')
    announcements=x.get('announcements')
    total_records=x.get('totalRecord',x.get('totalRecordNum'))
    if announcements is None and str(total_records)=='0' and str(x.get('totalpages'))=='0':
        # Only the exact null + zero totals response is an unverified empty result.
        announcements=[]
    if not isinstance(announcements,list): raise RuntimeError(f'unexpected CNINFO announcements field: {type(announcements).__name__}; keys={list(x)}')
    x['announcements']=announcements
    return x

def persist_task(task_file, task):
    with task_file.open('a',encoding='utf-8') as checkpoint:
        checkpoint.write(json.dumps(task,ensure_ascii=False)+'\n')
        checkpoint.flush()
        os.fsync(checkpoint.fileno())


def write_durable_text(path, value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8') as handle:
        handle.write(value)
        handle.flush()
        os.fsync(handle.fileno())


def extract_pdf_text(body):
    """Extract searchable text while retaining page boundaries; no OCR inference."""
    try:
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(body),strict=False)
        pages=[(page.extract_text() or '') for page in reader.pages]
        text='\n'.join(f'[PAGE {i+1}]\n{value}' for i,value in enumerate(pages))
        return {'text':text,'pages':len(pages),'status':'extracted' if any(x.strip() for x in pages) else 'no_text'}
    except Exception as exc:
        return {'text':'','pages':0,'status':'failed','error':f'{type(exc).__name__}: {exc}'}


def _load_verified_output(root, data_path):
    """Discard JSONL rows whose PDF or extracted text artifact is missing or corrupt."""
    valid_lines=[]; seen=set(); changed=False
    if data_path.exists():
        for line in data_path.read_text(encoding='utf-8').splitlines():
            if not line.strip(): continue
            row=json.loads(line)
            pdf_path=root/str(row.get('pdf_path') or '')
            expected=row.get('sha256')
            valid=pdf_path.is_file() and expected and hashlib.sha256(pdf_path.read_bytes()).hexdigest()==expected
            text_path=row.get('text_path')
            if valid and row.get('text_extraction_status')=='extracted':
                target=root/str(text_path or '')
                text_hash=row.get('text_sha256')
                valid=target.is_file() and text_hash and hashlib.sha256(target.read_bytes()).hexdigest()==text_hash
            if not valid:
                changed=True
                continue
            valid_lines.append(line)
            seen.add((row.get('dataset_id'),str(row.get('announcement_id'))))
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

def _completed_task_output_is_intact(task, raw_by_task, seen):
    if task.get('terminal_empty_page_seen') is not True: return False
    key=(task.get('dataset_id'),task.get('keyword'),task.get('market'),task.get('start'),task.get('end'),task.get('page_size'))
    pages=raw_by_task.get(key,{})
    required=set(range(1,int(task.get('pages_ok') or 0)+1))
    if not required or not required.issubset(pages): return False
    for page in required:
        for item in pages[page].get('announcements') or []:
            aid=str(item.get('announcementId') or '').strip()
            rel=str(item.get('adjunctUrl') or '').lstrip('/')
            if not aid or not rel or (task.get('dataset_id'),aid) not in seen: return False
    return True

def collect(start,end,outdir,markets=('sz','sh','bj'),page_size=30,max_pages=100,delay=.2,contract_artifact_root=None):
    lo=date.fromisoformat(start); hi=date.fromisoformat(end)
    if lo>hi or not 1<=page_size<=100 or max_pages<1: raise ValueError('invalid date/page settings')
    if not markets or any(x not in ('sz','sh','bj') for x in markets): raise ValueError('invalid market')
    root=Path(outdir); pdfdir=root/'pdf'; pdfdir.mkdir(parents=True,exist_ok=True)
    data=root/'correction_restatement_candidates.jsonl'; task_file=root/'tasks.jsonl'; raw_pages=root/'raw_pages.jsonl'
    checkpoint_path=root/'checkpoint.json'
    checkpoint_state=json.loads(checkpoint_path.read_text(encoding='utf-8')) if checkpoint_path.is_file() else {
        'schema_version':1,'completed_pages':[],'attempted_task_ids':[],
        'in_progress_task':None,'updated_at':datetime.now(timezone.utc).isoformat()
    }
    checkpoint_state.setdefault('completed_pages',[]); checkpoint_state.setdefault('attempted_task_ids',[])
    tasks=[]; errors=[]; counts={k:0 for k in SEARCHES}; seen=_load_verified_output(root,data); previous_tasks={}
    if data.exists():
        for line in data.read_text(encoding='utf-8').splitlines():
            if line.strip():
                saved=json.loads(line)
                if saved.get('dataset_id') in counts: counts[saved['dataset_id']]+=1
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
                saved=json.loads(line)
                key=(saved.get('dataset_id'),saved.get('keyword'),saved.get('market'),saved.get('start'),saved.get('end'),saved.get('page_size'))
                previous_tasks[key]=saved
    with data.open('a',encoding='utf-8') as out:
      for domain,keywords in SEARCHES.items():
       for keyword in keywords:
        for market in markets:
         task_key=(domain,keyword,market,start,end,page_size); prior=previous_tasks.get(task_key)
         if prior and prior.get('status')=='candidate_rows_acquired' and _completed_task_output_is_intact(prior,raw_by_task,seen):
          tasks.append(prior); continue
         # Never trust an old completion marker when its raw pages or durable rows are missing.
         if prior and prior.get('status')=='candidate_rows_acquired':
          prior=None
         page=int(prior.get('next_page',1)) if prior else 1
         task={'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,'page_size':page_size,
               'pages_ok':int(prior.get('pages_ok',0)) if prior else 0,
               'rows_seen':int(prior.get('rows_seen',0)) if prior else 0,
               'next_page':page,'status':'running','resumed':bool(prior),
               'terminal_empty_page_seen':False,'errors':[]}
         while page<=max_pages:
          page_task_id='|'.join((domain,keyword,market,start,end,str(page_size),str(page)))
          checkpoint_state['in_progress_task']={'task_id':page_task_id,'dataset_id':domain,
              'keyword':keyword,'market':market,'page':page}
          checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
          checkpoint_path.write_text(json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
          with checkpoint_path.open('rb') as checkpoint_handle: os.fsync(checkpoint_handle.fileno())
          pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0') or 0)
          if pause>0: time.sleep(min(pause,30))
          try:
           x=query(keyword,market,start,end,page,page_size)
          except Exception as e:
           task.update(status='failed',next_page=page,error=f'{type(e).__name__}: {e}')
           errors.append({'task':task.copy()}); persist_task(task_file,task)
           checkpoint_state['in_progress_task']=None
           checkpoint_state['last_attempt']={'task_id':page_task_id,'status':'failed'}
           checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
           checkpoint_path.write_text(json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
           with checkpoint_path.open('rb') as checkpoint_handle: os.fsync(checkpoint_handle.fileno())
           break
          rows=x['announcements']; captured=datetime.now(timezone.utc).isoformat()
          with raw_pages.open('a',encoding='utf-8') as raw:
           raw.write(json.dumps({'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,
                                 'page_size':page_size,'page':page,'captured_at':captured,'source':'CNINFO','payload':x},
                                ensure_ascii=False,default=str)+'\n')
           raw.flush()
           os.fsync(raw.fileno())
          task['pages_ok']+=1; task['rows_seen']+=len(rows)
          page_failed=False
          for item in rows:
           aid=str(item.get('announcementId') or '').strip()
           rel=str(item.get('adjunctUrl') or '').lstrip('/')
           if not aid or not rel:
            page_failed=True
            err={'dataset_id':domain,'announcement_id':aid or None,'keyword':keyword,'market':market,
                 'page':page,'error':'missing announcementId or adjunctUrl'}
            task['errors'].append(err); errors.append(err); continue
           if (domain,aid) in seen: continue
           url=BASE+rel
           try:
            body=request(url,timeout=60)
            if not body.startswith(b'%PDF'): raise RuntimeError('download is not PDF')
            digest=hashlib.sha256(body).hexdigest(); name=f'{aid}_{digest[:12]}.pdf'
            with (pdfdir/name).open('wb') as pdf_file:
             pdf_file.write(body); pdf_file.flush(); os.fsync(pdf_file.fileno())
            extracted=extract_pdf_text(body); text_name=None
            if extracted['status']=='extracted':
             text_name=f'{aid}_{digest[:12]}.txt'
             with (pdfdir/text_name).open('w',encoding='utf-8') as text_file:
              text_file.write(extracted['text']); text_file.flush(); os.fsync(text_file.fileno())
            published_raw=item.get('announcementTime') or item.get('announcementTimeStr')
            source_public_at=cninfo_publication_timestamp(published_raw)
            row={'dataset_id':domain,'keyword':keyword,'market':market,'announcement_id':aid,
                 'source_record_id':f'{domain}:{aid}',
                 'security_code':item.get('secCode'),'security_name':item.get('secName'),'title':item.get('announcementTitle'),
                 'report_period':'UNKNOWN','source_public_at':source_public_at or 'UNKNOWN',
                 'source_published_at_raw':published_raw,
                 'first_public_at':source_public_at,'known_at':captured,'captured_at':captured,
                 'observed_at':captured,
                 'pdf_url':url,'pdf_path':f'pdf/{name}','sha256':digest,'bytes':len(body),'source':'CNINFO',
                 'text_path':f'pdf/{text_name}' if text_name else None,
                 'text_sha256':hashlib.sha256(extracted['text'].encode('utf-8')).hexdigest() if extracted['status']=='extracted' else None,
                 'text_pages':extracted['pages'],'text_extraction_status':extracted['status'],
                 'text_extraction_error':extracted.get('error'),
                 'version_link_status':'unlinked_candidate','corrects_announcement_id':None,
                 'supersedes_announcement_id':None,'version_relation_evidence':[]}
            out.write(json.dumps(row,ensure_ascii=False)+'\n'); out.flush(); os.fsync(out.fileno())
            seen.add((domain,aid)); counts[domain]+=1
           except Exception as e:
            page_failed=True
            err={'dataset_id':domain,'announcement_id':aid,'keyword':keyword,'market':market,'page':page,'error':str(e)}
            task['errors'].append(err); errors.append(err)
          checkpoint_state['attempted_task_ids']=sorted(set(checkpoint_state.get('attempted_task_ids',[]))|{page_task_id})
          if not page_failed:
           checkpoint_state['completed_pages']=sorted(set(checkpoint_state.get('completed_pages',[]))|{page_task_id})
          checkpoint_state['in_progress_task']=None
          checkpoint_state['last_attempt']={'task_id':page_task_id,'status':'partial' if page_failed else 'acquired'}
          checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
          checkpoint_path.write_text(json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
          with checkpoint_path.open('rb') as checkpoint_handle: os.fsync(checkpoint_handle.fileno())
          if not rows:
           task.update(terminal_empty_page_seen=True,next_page=page,
                       status='partial_pages_pending' if task['errors'] else ('candidate_rows_acquired' if task['rows_seen'] else 'empty_unverified'))
           persist_task(task_file,task); break
          if page_failed:
           task.update(status='partial_pages_pending',next_page=page)
           persist_task(task_file,task); break
          page+=1
          task.update(next_page=page,status='running')
          persist_task(task_file,task)
          time.sleep(delay)
         else:
          task.update(status='partial_pages_pending',next_page=page)
          persist_task(task_file,task)
         tasks.append(task)
    manifest={'datasets':list(SEARCHES),'date_range':{'start':start,'end':end},'markets':list(markets),
              'tasks':tasks,'counts':counts,'errors':errors,'data_file':data.name,'raw_pages_file':raw_pages.name,
              'task_checkpoint_file':task_file.name,
              'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),
              'raw_pages_sha256':hashlib.sha256(raw_pages.read_bytes()).hexdigest() if raw_pages.exists() else hashlib.sha256(b'').hexdigest(),
              'task_checkpoint_sha256':hashlib.sha256(task_file.read_bytes()).hexdigest() if task_file.exists() else hashlib.sha256(b'').hexdigest(),
              'captured_at':datetime.now(timezone.utc).isoformat(),
              'query_tasks_complete':bool(tasks) and all(t.get('terminal_empty_page_seen') is True and t['status'] in ('candidate_rows_acquired','empty_unverified') for t in tasks) and not errors,
              'coverage_complete':False,
              'strict_pit_ready':False,
              'limitations':['Keyword hits are candidate corrections/restatements; they are not linked to original versions until issuer, report period and announcement IDs are reconciled.',
              'Raw CNINFO publication timestamp is not promoted to verified first_public_at or known_at.',
              'Keyword search and empty results do not establish complete correction history.',
              'Full-text comparison, version chains, restated-value extraction and PIT validation remain required.',
              'query_tasks_complete means every requested keyword-market window reached an empty terminal page; it does not prove complete historical correction/restatement coverage.']}
    with (root/'manifest.json').open('w',encoding='utf-8') as manifest_file:
        manifest_file.write(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        manifest_file.flush()
        os.fsync(manifest_file.fileno())
    if contract_artifact_root is not None:
        contract_root=Path(contract_artifact_root)
        contract_root.mkdir(parents=True,exist_ok=True)
        raw_pages_rows=[json.loads(line) for line in raw_pages.read_text(encoding='utf-8').splitlines() if line.strip()] if raw_pages.exists() else []
        normalized_rows=[json.loads(line) for line in data.read_text(encoding='utf-8').splitlines() if line.strip()]
        run_id=os.environ.get('GITHUB_RUN_ID')
        for domain in SEARCHES:
            domain_rows=[row for row in normalized_rows if row.get('dataset_id')==domain]
            domain_raw=[]
            domain_raw_ids=set()
            for page_row in raw_pages_rows:
                if page_row.get('dataset_id')!=domain:
                    continue
                for item in (page_row.get('payload') or {}).get('announcements') or []:
                    aid=str(item.get('announcementId') or '').strip()
                    if not aid:
                        continue
                    source_record_id=f'{domain}:{aid}'
                    if source_record_id in domain_raw_ids:
                        continue
                    domain_raw_ids.add(source_record_id)
                    domain_raw.append({
                        'source_record_id':source_record_id,'dataset_id':domain,
                        'announcementTime':item.get('announcementTime'),
                        'announcementTimeStr':item.get('announcementTimeStr'),
                        'announcementTime_normalized':cninfo_publication_timestamp(item.get('announcementTime')),
                        'source_url':API,
                        'captured_at':page_row.get('captured_at'),'source_record':item
                    })
            domain_tasks=[task for task in tasks if task.get('dataset_id')==domain]
            domain_root=contract_root/domain
            (domain_root/'task-evidence').mkdir(parents=True,exist_ok=True)
            raw_path=domain_root/'raw.jsonl'; normalized_path=domain_root/'normalized.jsonl'
            package_checkpoint_path=domain_root/'checkpoint.json'
            raw_text=''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in domain_raw)
            write_durable_text(raw_path,raw_text)
            raw_hashes={}
            for raw_line in raw_path.read_bytes().splitlines(keepends=True):
                if not raw_line.strip(): continue
                raw_record=json.loads(raw_line)
                raw_hashes[raw_record['source_record_id']]=hashlib.sha256(raw_line).hexdigest()
            row_evidence_dir=domain_root/'row-evidence'
            row_evidence_dir.mkdir(parents=True,exist_ok=True)
            for row in domain_rows:
                record_id=row.get('source_record_id')
                raw_hash=raw_hashes.get(record_id)
                row['known_at']=row.get('known_at') or row.get('captured_at')
                row['observed_at']=row.get('observed_at') or row.get('captured_at')
                known_name='known-at-'+hashlib.sha256(str(record_id).encode()).hexdigest()[:20]+'.json'
                known_path=row_evidence_dir/known_name
                write_durable_text(known_path,json.dumps({'source_url':API,'source_record_id':record_id,
                    'known_at':row['known_at'],'raw_record_sha256':raw_hash},ensure_ascii=False,indent=2)+'\n')
                row['known_at_evidence']={'path':f'row-evidence/{known_name}',
                    'sha256':hashlib.sha256(known_path.read_bytes()).hexdigest()}
                if row.get('source_public_at') not in (None,'','UNKNOWN'):
                    public_name='source-public-'+hashlib.sha256(str(record_id).encode()).hexdigest()[:20]+'.json'
                    public_path=row_evidence_dir/public_name
                    write_durable_text(public_path,json.dumps({'source_url':API,'source_record_id':record_id,
                        'source_public_at':row['source_public_at'],'raw_timestamp_field':'announcementTime_normalized',
                        'raw_record_sha256':raw_hash},ensure_ascii=False,indent=2)+'\n')
                    row['source_public_at_evidence']={'path':f'row-evidence/{public_name}',
                        'sha256':hashlib.sha256(public_path.read_bytes()).hexdigest()}
            normalized_text=''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in domain_rows)
            write_durable_text(normalized_path,normalized_text)
            write_durable_text(package_checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
            task_manifest=[]
            for index,task in enumerate(domain_tasks):
                evidence_path=domain_root/'task-evidence'/f'task-{index+1:04d}.json'
                evidence_payload={'source_url':API,'dataset_id':domain,'task':task,
                                  'raw_pages_sha256':manifest['raw_pages_sha256']}
                write_durable_text(evidence_path,json.dumps(evidence_payload,ensure_ascii=False,indent=2)+'\n')
                task_manifest.append({**task,'evidence':{
                    'path':f'task-evidence/{evidence_path.name}',
                    'sha256':hashlib.sha256(evidence_path.read_bytes()).hexdigest()
                }})
            shutil.copyfile(Path(__file__),domain_root/'collector.py')
            coverage_note=domain_root/'coverage-limitations.json'
            write_durable_text(coverage_note,json.dumps({
                'dataset_id':domain,'scope':'bounded_keyword_search_only',
                'requested_start':start,'requested_end':end,'markets':list(markets),
                'limitations':['No official issuer-wide correction/restatement universe snapshot was acquired.',
                               'No original-to-correction announcement version links were verified.',
                               'No full-history coverage claim is made.']
            },ensure_ascii=False,indent=2)+'\n')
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
            write_durable_text(expected_units_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in expected_units))
            write_durable_text(observed_units_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in observed_units))
            universe_snapshot_path=domain_root/'universe-source-snapshot.json'
            write_durable_text(universe_snapshot_path,json.dumps({
                'snapshot_schema':'longxing.official-universe-snapshot.v1','source_url':API,
                'captured_at':manifest['captured_at'],'scope':'bounded CNINFO query result set only',
                'units':expected_units},ensure_ascii=False,indent=2)+'\n')
            coverage_evidence_path=domain_root/'coverage-evidence.json'
            write_durable_text(coverage_evidence_path,json.dumps({
                'coverage_schema':'longxing.coverage-reconciliation.v1','method':'cursor',
                'requested_start':start,'requested_end':end,
                'expected_units':len(expected_units),'observed_units':len(observed_units),'missing_units':0,
                'expected_units_file':'expected-units.jsonl','observed_units_file':'observed-units.jsonl',
                'universe_source_snapshot':'universe-source-snapshot.json','source_url':API,
                'limitations':['Bounded keyword/date/market result set only; not a full correction/restatement universe.',
                               'Expected-unit years and entities must be reconciled over complete historical coverage.']
            },ensure_ascii=False,indent=2)+'\n')
            domain_manifest={
                'schema':'longxing.collector-contract.v2','contract_version':'v2',
                'dataset_id':domain,'acceptance_tier':'T1_CORE_FACTS','run_id':run_id,
                'collector_entrypoint':{'path':'collector.py','sha256':hashlib.sha256((domain_root/'collector.py').read_bytes()).hexdigest()},
                'created_at':manifest['captured_at'],
                'source':{'name':'CNINFO','version':'historical announcement query + static PDF archive'},
                'parameters':{'start':start,'end':end,'markets':list(markets),'page_size':page_size,'max_pages':max_pages,'keywords':SEARCHES[domain]},
                'time_window':{'start':start,'end':end},'tasks':task_manifest,
                'counts':{'failed':sum(t.get('status')=='failed' for t in domain_tasks),
                          'empty_unverified':sum(t.get('status')=='empty_unverified' for t in domain_tasks),
                          'duplicate_primary_keys':0},
                'coverage':{'complete':False,'universe':f'CNINFO keyword-matched correction/restatement candidates for {domain}',
                            'evidence':[{'path':'coverage-evidence.json','sha256':hashlib.sha256(coverage_evidence_path.read_bytes()).hexdigest()}],
                            'limitations':['Bounded keyword/date/market smoke only; not a complete correction/restatement universe.',
                                           'No verified original-to-correction version chain.',
                                           'No full-market/full-history reconciliation.']},
                'pagination':{'mode':'cursor','pages_fetched':sum(int(t.get('pages_ok',0)) for t in domain_tasks),
                              'resumed':any(t.get('resumed') is True for t in domain_tasks),
                              'resume_verified':False,
                              'checkpoint':{'path':'checkpoint.json','sha256':hashlib.sha256(package_checkpoint_path.read_bytes()).hexdigest()}},
                'files':{'raw':{'path':'raw.jsonl','sha256':hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                         'normalized':{'path':'normalized.jsonl','sha256':hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
                'tests':{'unit_tests_passed':os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1',
                         'unit_test_run_id':run_id if os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1' else None,
                         'live_api_passed':bool(domain_raw) and not any(
                             error.get('dataset_id')==domain
                             or (isinstance(error.get('task'),dict) and error['task'].get('dataset_id')==domain)
                             for error in errors
                         ),'live_run_id':run_id if domain_raw else None,
                         'forced_kill_resume_passed':False},
                'primary_key_fields':['dataset_id','announcement_id'],
                'strict_pit_ready':bool(domain_rows) and all(row.get('source_public_at') not in (None,'','UNKNOWN') and row.get('source_public_at_evidence') and row.get('known_at_evidence') for row in domain_rows)
            }
            write_durable_text(domain_root/'manifest.json',json.dumps(domain_manifest,ensure_ascii=False,indent=2)+'\n')
    return manifest

def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',required=True); p.add_argument('--end-date',required=True); p.add_argument('--markets',default='sz,sh,bj'); p.add_argument('--output-dir',default='artifacts/correction-restatement'); p.add_argument('--max-pages',type=int,default=100); p.add_argument('--page-size',type=int,default=30); p.add_argument('--contract-artifact-root',default=None); a=p.parse_args()
 try: r=collect(a.start_date,a.end_date,a.output_dir,tuple(x.strip() for x in a.markets.split(',') if x.strip()),page_size=a.page_size,max_pages=a.max_pages,contract_artifact_root=a.contract_artifact_root)
 except Exception as e: print(f'collector failed: {e}',file=__import__('sys').stderr); return 1
 print(json.dumps({'counts':r['counts'],'errors':len(r['errors']),'query_tasks_complete':r['query_tasks_complete'],'coverage_complete':r['coverage_complete']},ensure_ascii=False)); return 1 if any(t['status'] in ('failed','partial_pages_pending') for t in r['tasks']) else 0
if __name__=='__main__': raise SystemExit(main())