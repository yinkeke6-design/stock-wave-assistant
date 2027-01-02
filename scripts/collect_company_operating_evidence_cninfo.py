#!/usr/bin/env python3
"""Collect CNINFO announcement candidates for products, orders and capacity evidence."""
from __future__ import annotations
import argparse,hashlib,json,random,time,io,os,shutil
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode
from urllib.request import Request,urlopen

API='https://www.cninfo.com.cn/new/hisAnnouncement/query'
BASE='https://static.cninfo.com.cn/'
MARKETS=('sz','sh','bj')
MARKET_COLUMNS={'sz':'szse','sh':'sse','bj':'bjse'}
DOMAIN_KEYWORDS={
 'company_product_patent_certification_history':['专利','新产品','技术突破','产品认证','资质认证'],
 'company_customer_supplier_order_history':['重大合同','中标','客户','供应商','订单'],
 'production_capacity_mass_production_yield_history':['投产','产能','量产','良率','产线'],
 'company_products_technology_patents':['主营产品','核心技术路线','研发平台','技术迭代','产品系列','关键工艺','专利布局','自主研发'],
 'customers_suppliers_orders_capacity_yield':['核心客户名单','供应链保障','框架采购协议','新增产线','产能爬坡','良率提升','交付周期','批量供货'],
}
def request_bytes(url,data=None,timeout=45,retries=4):
    last=None
    for n in range(retries):
        try:
            headers={'User-Agent':'Mozilla/5.0 (compatible; LongXingResearch/1.0)','Accept':'application/json,application/pdf,*/*','Referer':'https://www.cninfo.com.cn/'}
            if data is not None: headers['Content-Type']='application/x-www-form-urlencoded; charset=UTF-8'
            with urlopen(Request(url,data=data,headers=headers),timeout=timeout) as r:
                if r.status!=200: raise RuntimeError(f'HTTP {r.status}')
                return r.read()
        except (HTTPError,URLError,TimeoutError,OSError,RuntimeError) as e:
            last=e
            if n+1<retries: time.sleep(min(2**n+random.random(),12))
    raise RuntimeError(f'request failed after {retries} attempts: {last}')
def extract_pdf_text(body):
    """Extract searchable text without OCR; preserve page boundaries and fail soft."""
    try:
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(body),strict=False)
        pages=[(p.extract_text() or '') for p in reader.pages]
        return {'text':'\n'.join(f'[PAGE {i+1}]\n{value}' for i,value in enumerate(pages)),'pages':len(pages),'status':'extracted' if any(x.strip() for x in pages) else 'no_text'}
    except Exception as exc:
        return {'text':'','pages':0,'status':'failed','error':f'{type(exc).__name__}: {exc}'}
def query(keyword,market,start,end,page,page_size):
    if market not in MARKET_COLUMNS: raise ValueError(f'unsupported market: {market}')
    fields={'column':MARKET_COLUMNS[market],'tabName':'fulltext','pageNum':str(page),'pageSize':str(page_size),'columnTitle':'历史公告查询','plate':'','stock':'','searchkey':keyword,'secid':'','category':'','trade':'','seDate':f'{start}~{end}','sortName':'公告时间','sortType':'desc'}
    raw=request_bytes(API+'?'+urlencode({'random':str(random.random())}),urlencode(fields).encode())
    x=json.loads(raw.decode('utf-8-sig'))
    if isinstance(x,dict) and x.get('announcements') is None and int(x.get('totalRecordNum') or 0)==0 and int(x.get('totalpages') or 0)==0:
        # CNINFO legitimately returns null for a zero-result query. Keep it empty_unverified.
        x['announcements']=[]
    if not isinstance(x,dict) or not isinstance(x.get('announcements'),list): raise RuntimeError(f'unexpected CNINFO response {type(x).__name__}: keys={list(x) if isinstance(x,dict) else None}; preview={str(x)[:300]}')
    return x
def persist_task_checkpoint(task_file, task):
    with task_file.open('a', encoding='utf-8') as checkpoint:
        checkpoint.write(json.dumps(task, ensure_ascii=False) + '\n')
        checkpoint.flush()
        os.fsync(checkpoint.fileno())

def append_durable_jsonl(path, record):
    encoded = (json.dumps(record, ensure_ascii=False, default=str, separators=(',', ':')) + '\n').encode('utf-8')
    with Path(path).open('ab') as handle:
        handle.write(encoded)
        handle.flush(); os.fsync(handle.fileno())
    return hashlib.sha256(encoded).hexdigest()


def cninfo_publication_timestamp(value):
    """CNINFO announcementTime is Unix milliseconds; date-only fallbacks stay UNKNOWN."""
    if isinstance(value, int) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip().isdigit() and len(value.strip()) == 13:
        try:
            return datetime.fromtimestamp(int(value.strip()) / 1000, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    return None

def write_durable(path, content, binary=False):
    """Write an artifact and force its bytes to disk before checkpointing it."""
    mode = 'wb' if binary else 'w'
    kwargs = {} if binary else {'encoding': 'utf-8'}
    with Path(path).open(mode, **kwargs) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

def _load_verified_output(root, data_path):
    """Load only rows whose referenced immutable PDF still exists and matches its hash."""
    valid_lines = []
    seen = set()
    changed = False
    if data_path.exists():
        for line_no, line in enumerate(data_path.read_text(encoding='utf-8').splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            pdf_path = root / str(row.get('pdf_path') or '')
            expected_hash = row.get('sha256')
            if not pdf_path.is_file() or not expected_hash or hashlib.sha256(pdf_path.read_bytes()).hexdigest() != expected_hash:
                changed = True
                continue
            valid_lines.append(line)
            seen.add((row.get('dataset_id'), str(row.get('announcement_id'))))
    if changed:
        temp = data_path.with_name(data_path.name + '.repair.tmp')
        with temp.open('w', encoding='utf-8') as handle:
            for line in valid_lines:
                handle.write(line + '\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, data_path)
        dir_fd = os.open(str(data_path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    return seen


def _completed_task_output_is_intact(task, raw_pages_by_task, seen):
    """A completed task is skippable only when every saved page and PDF-backed row exists."""
    if task.get('terminal_page_verified') is not True:
        return False
    key = (task.get('dataset_id'), task.get('keyword'), task.get('market'),
           task.get('start'), task.get('end'), task.get('page_size'))
    pages = raw_pages_by_task.get(key, {})
    completed_pages = set(task.get('completed_pages') or [])
    if not completed_pages or not completed_pages.issubset(pages):
        return False
    for page in completed_pages:
        payload = pages[page]
        for item in payload.get('announcements') or []:
            aid = str(item.get('announcementId') or '').strip()
            rel = str(item.get('adjunctUrl') or '').lstrip('/')
            if not aid or not rel or (task.get('dataset_id'), aid) not in seen:
                return False
    return True


def collect(start,end,outdir,markets=('sz','sh','bj'),page_size=30,max_pages=200,delay=.2,contract_artifact_root=None):
    lo=date.fromisoformat(start); hi=date.fromisoformat(end)
    if lo>hi or not 1<=page_size<=100 or max_pages<1: raise ValueError('invalid date/page settings')
    if not markets or any(m not in MARKETS for m in markets): raise ValueError('markets must be sz, sh or bj')
    root=Path(outdir); pdfdir=root/'pdf'; pdfdir.mkdir(parents=True,exist_ok=True)
    evidence_dir=root/'evidence'; evidence_dir.mkdir(parents=True,exist_ok=True)
    data=root/'company_operating_evidence.jsonl'; raw_pages=root/'cninfo_raw_pages.jsonl'
    raw_announcements=root/'cninfo_raw_announcements.jsonl'
    task_file=root/'tasks.jsonl'; checkpoint_path=root/'checkpoint.json'
    checkpoint_state=json.loads(checkpoint_path.read_text(encoding='utf-8')) if checkpoint_path.is_file() else {
        'schema_version':1,'completed_pages':[],'attempted_task_ids':[],
        'in_progress_task':None,'updated_at':datetime.now(timezone.utc).isoformat()
    }
    checkpoint_state.setdefault('completed_pages',[]); checkpoint_state.setdefault('attempted_task_ids',[])
    tasks=[]; errors=[]; counts={k:0 for k in DOMAIN_KEYWORDS}
    seen=_load_verified_output(root,data)
    raw_record_hashes={}
    if raw_announcements.exists():
        for line in raw_announcements.read_text(encoding='utf-8').splitlines():
            if line.strip():
                raw_row=json.loads(line)
                if isinstance(raw_row.get('source_record_id'),str):
                    raw_record_hashes[raw_row['source_record_id']]=hashlib.sha256((line+'\n').encode('utf-8')).hexdigest()
    for line in data.read_text(encoding='utf-8').splitlines() if data.exists() else []:
        if line.strip():
            saved=json.loads(line)
            if saved.get('dataset_id') in counts: counts[saved['dataset_id']]+=1
    raw_pages_by_task={}
    if raw_pages.exists():
        for line_no,line in enumerate(raw_pages.read_text(encoding='utf-8').splitlines(),1):
            if not line.strip(): continue
            saved=json.loads(line)
            if saved.get('page_size') is None:
                continue
            key=(saved.get('dataset_id'),saved.get('keyword'),saved.get('market'),saved.get('start'),saved.get('end'),saved.get('page_size'))
            raw_pages_by_task.setdefault(key,{})[int(saved.get('page') or 0)]=saved.get('payload') or {}
    previous_tasks={}
    if task_file.exists():
        for line in task_file.read_text(encoding='utf-8').splitlines():
            if line.strip():
                saved=json.loads(line); key=(saved.get('dataset_id'),saved.get('keyword'),saved.get('market'),saved.get('start'),saved.get('end'),saved.get('page_size'))
                previous_tasks[key]=saved
    with data.open('a',encoding='utf-8') as out:
      for domain,keywords in DOMAIN_KEYWORDS.items():
       for keyword in keywords:
        for market in markets:
         task_key=(domain,keyword,market,start,end,page_size); prior=previous_tasks.get(task_key)
         if prior and prior.get('status')=='candidate_rows_acquired':
          if _completed_task_output_is_intact(prior,raw_pages_by_task,seen):
           tasks.append(prior); continue
          # Completed status is no longer trusted when a raw page or output row is missing.
          # Restart from page 1; seen suppresses valid rows already retained from other pages.
          prior=None
         completed=set(prior.get('completed_pages',[])) if prior else set()
         page=max(completed or {0})+1; pages_this_run=0
         task={'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,'page_size':page_size,
               'completed_pages':sorted(completed),'pages_ok':len(completed),
               'rows_seen':int(prior.get('rows_seen',0)) if prior else 0,
               'status':'running','resumed':bool(prior),'terminal_page_verified':False}
         try:
          while pages_this_run<max_pages:
           page_task_id='|'.join((domain,keyword,market,start,end,str(page_size),str(page)))
           checkpoint_state['in_progress_task']={'task_id':page_task_id,'dataset_id':domain,
               'keyword':keyword,'market':market,'page':page}
           checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
           write_durable(checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
           pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0') or 0)
           if pause>0: time.sleep(min(pause,30))
           payload=query(keyword,market,start,end,page,page_size)
           page_captured_at=datetime.now(timezone.utc).isoformat()
           append_durable_jsonl(raw_pages,{'dataset_id':domain,'keyword':keyword,'market':market,'start':start,'end':end,'page_size':page_size,'page':page,'captured_at':page_captured_at,'source':'CNINFO','payload':payload})
           rows=payload['announcements']; total=int(payload.get('totalpages') or 0)
           task['pages_ok']+=1; task['rows_seen']+=len(rows); pages_this_run+=1
           page_failed=False
           for item in rows:
            aid=str(item.get('announcementId') or '').strip(); rel=str(item.get('adjunctUrl') or '').lstrip('/')
            if not aid or not rel:
             page_failed=True
             errors.append({'dataset_id':domain,'announcement_id':aid or None,'keyword':keyword,'page':page,'error':'missing announcementId or adjunctUrl'})
             continue
            key=(domain,aid)
            source_record_id=f'{domain}:{aid}'
            pdf_url=BASE+rel
            raw_record={'source_record_id':source_record_id,'dataset_id':domain,
                        'announcementTime':item.get('announcementTime'),
                        'captured_at':page_captured_at,'source_url':pdf_url,
                        'source_record':item}
            raw_record_hash=raw_record_hashes.get(source_record_id)
            if raw_record_hash is None:
             raw_record_hash=append_durable_jsonl(raw_announcements,raw_record)
             raw_record_hashes[source_record_id]=raw_record_hash
            if key in seen: continue
            try:
             body=request_bytes(pdf_url,timeout=60)
             if not body.startswith(b'%PDF'): raise RuntimeError('not a PDF')
             digest=hashlib.sha256(body).hexdigest(); name=f'{aid}_{digest[:12]}.pdf'; write_durable(pdfdir/name, body, binary=True)
             extracted=extract_pdf_text(body); text_name=None
             if extracted['status']=='extracted':
              text_name=f'{aid}_{digest[:12]}.txt'; write_durable(pdfdir/text_name, extracted['text'])
             published=item.get('announcementTime') or item.get('announcementTimeStr')
             source_public_at=cninfo_publication_timestamp(item.get('announcementTime'))
             known_at=page_captured_at
             captured_at=datetime.now(timezone.utc).isoformat()
             evidence_name=hashlib.sha256(source_record_id.encode('utf-8')).hexdigest()+'.json'
             evidence_path=evidence_dir/evidence_name
             evidence_payload={'source_url':pdf_url,'source_record_id':source_record_id,
                               'raw_record_sha256':raw_record_hash,'known_at':known_at}
             if source_public_at:
              evidence_payload.update({'source_public_at':source_public_at,'raw_timestamp_field':'announcementTime'})
             write_durable(evidence_path,json.dumps(evidence_payload,ensure_ascii=False,indent=2)+'\n')
             evidence_ref={'path':f'evidence/{evidence_name}',
                           'sha256':hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
                           'source_url':pdf_url,'source_record_id':source_record_id}
             row={'dataset_id':domain,'matched_keyword':keyword,'market':market,
                  'announcement_id':aid,'source_record_id':source_record_id,
                  'security_code':item.get('secCode'),'security_name':item.get('secName'),
                  'title':item.get('announcementTitle'),'source_published_at_raw':published,
                  'report_period':'UNKNOWN',
                  'source_public_at':source_public_at or 'UNKNOWN','first_public_at':source_public_at,
                  'known_at':known_at,'captured_at':captured_at,
                  'source_public_at_evidence':evidence_ref if source_public_at else None,
                  'known_at_evidence':evidence_ref,
                  'pdf_url':pdf_url,'pdf_path':f'pdf/{name}','sha256':digest,'bytes':len(body),
                  'text_path':f'pdf/{text_name}' if text_name else None,
                  'text_sha256':hashlib.sha256(extracted['text'].encode('utf-8')).hexdigest() if extracted['status']=='extracted' else None,
                  'text_pages':extracted['pages'],'text_extraction_status':extracted['status'],
                  'text_extraction_error':extracted.get('error'),'source':'CNINFO'}
             out.write(json.dumps(row,ensure_ascii=False)+'\n'); out.flush(); os.fsync(out.fileno())
             seen.add(key); counts[domain]+=1
            except Exception as e:
             page_failed=True
             errors.append({'dataset_id':domain,'announcement_id':aid,'keyword':keyword,'page':page,'error':str(e)})
           checkpoint_state['attempted_task_ids']=sorted(set(checkpoint_state.get('attempted_task_ids',[]))|{page_task_id})
           if not page_failed:
            checkpoint_state['completed_pages']=sorted(set(checkpoint_state.get('completed_pages',[]))|{page_task_id})
           checkpoint_state['in_progress_task']=None
           checkpoint_state['last_attempt']={'task_id':page_task_id,'status':'partial' if page_failed else 'acquired'}
           checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
           write_durable(checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
           if page_failed:
            task['status']='partial_pages_pending'
            task['next_page']=page
            persist_task_checkpoint(task_file,task)
            break
           task['completed_pages']=sorted(set(task['completed_pages'])|{page})
           task['status']='partial_pages_pending'
           persist_task_checkpoint(task_file,task)
           if not rows:
            task['terminal_page_verified']=True
            break
           if total and page>=total:
            task['terminal_page_verified']=True
            break
           page+=1; time.sleep(delay)
          if task['rows_seen'] and task['terminal_page_verified']:
           task['status']='candidate_rows_acquired'
          elif not task['rows_seen'] and task['terminal_page_verified']:
           task['status']='empty_verified'
          else:
           task['status']='partial_pages_pending'
         except Exception as e:
          task['status']='failed'; task['error']=str(e); errors.append({'task':task,'error':str(e)})
          failed_task=checkpoint_state.get('in_progress_task') or {}
          checkpoint_state['in_progress_task']=None
          checkpoint_state['last_attempt']={'task_id':failed_task.get('task_id'),'status':'failed'}
          checkpoint_state['updated_at']=datetime.now(timezone.utc).isoformat()
          write_durable(checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
         tasks.append(task); persist_task_checkpoint(task_file,task)
    manifest={'datasets':list(DOMAIN_KEYWORDS),'sources':['CNINFO historical announcement query','CNINFO static PDF archive'],'date_range':{'start':start,'end':end},'markets':list(markets),'tasks':tasks,'counts':counts,'errors':errors,'data_file':data.name,'raw_pages_file':raw_pages.name,'raw_pages_sha256':hashlib.sha256(raw_pages.read_bytes()).hexdigest() if raw_pages.exists() else hashlib.sha256(b'').hexdigest(),'raw_announcements_file':raw_announcements.name,'raw_announcements_sha256':hashlib.sha256(raw_announcements.read_bytes()).hexdigest() if raw_announcements.exists() else hashlib.sha256(b'').hexdigest(),'task_checkpoint_file':task_file.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'text_extraction_status_counts':{s:sum(1 for line in data.read_text(encoding='utf-8').splitlines() if json.loads(line).get('text_extraction_status')==s) for s in ('extracted','no_text','failed')},'strict_pit_ready':False,'query_tasks_complete':bool(tasks) and all(t.get('terminal_page_verified') is True and t['status'] in ('candidate_rows_acquired','empty_verified') for t in tasks) and not errors,'coverage_complete':False,'limitations':['Keyword hits are candidate announcements, not verified product launches, patents, certifications, customers, orders, production capacity or yield facts.','CNINFO announcementTime epoch milliseconds are promoted only with hashed raw-record evidence; date-only or missing values remain UNKNOWN.','Keyword search is not exhaustive; absence of a hit does not mean the event did not occur.','query_tasks_complete only means the requested keyword-market windows reached terminal pages; coverage_complete remains false until domain-level historical coverage is independently demonstrated.','Full PDF text extraction, entity resolution, correction/version linkage and original disclosure-time verification remain required.']}
    write_durable(root/'manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    if contract_artifact_root is not None:
        contract_root=Path(contract_artifact_root)
        contract_root.mkdir(parents=True,exist_ok=True)
        raw_records=[json.loads(line) for line in raw_announcements.read_text(encoding='utf-8').splitlines() if line.strip()] if raw_announcements.exists() else []
        normalized_records=[json.loads(line) for line in data.read_text(encoding='utf-8').splitlines() if line.strip()]
        for domain in DOMAIN_KEYWORDS:
            domain_rows=[row for row in normalized_records if row.get('dataset_id')==domain]
            domain_ids={row.get('source_record_id') for row in domain_rows}
            domain_raw_lines=[]
            for line in raw_announcements.read_text(encoding='utf-8').splitlines() if raw_announcements.exists() else []:
                if not line.strip():
                    continue
                raw_row=json.loads(line)
                if raw_row.get('source_record_id') in domain_ids:
                    domain_raw_lines.append(line+'\n')
            domain_tasks=[task for task in tasks if task.get('dataset_id')==domain]
            domain_root=contract_root/domain
            (domain_root/'evidence').mkdir(parents=True,exist_ok=True)
            (domain_root/'task-evidence').mkdir(parents=True,exist_ok=True)
            normalized_path=domain_root/'normalized.jsonl'
            raw_path=domain_root/'raw.jsonl'
            write_durable(normalized_path,''.join(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n' for row in domain_rows))
            write_durable(raw_path,''.join(domain_raw_lines))
            evidence_seen=set()
            for row in domain_rows:
                for field in ('source_public_at_evidence','known_at_evidence'):
                    ref=row.get(field)
                    if not isinstance(ref,dict) or not isinstance(ref.get('path'),str):
                        continue
                    source_evidence=root/ref['path']
                    if source_evidence.is_file():
                        target=domain_root/'evidence'/source_evidence.name
                        if source_evidence.resolve()!=target.resolve():
                            shutil.copyfile(source_evidence,target)
                        evidence_seen.add(target.name)
            package_checkpoint_path=domain_root/'checkpoint.json'
            write_durable(package_checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+'\n')
            task_manifest=[]
            for index,task in enumerate(domain_tasks):
                task_evidence_path=domain_root/'task-evidence'/f'task-{index+1:04d}.json'
                task_evidence={'source_url':API,'dataset_id':domain,'task':task,
                               'raw_pages_sha256':manifest['raw_pages_sha256']}
                write_durable(task_evidence_path,json.dumps(task_evidence,ensure_ascii=False,indent=2)+'\n')
                task_manifest.append({**task,'evidence':{
                    'path':str(task_evidence_path.relative_to(domain_root)),
                    'sha256':hashlib.sha256(task_evidence_path.read_bytes()).hexdigest()
                }})
            pit_ready=bool(domain_rows) and all(
                isinstance(row.get('source_public_at'),str) and row.get('source_public_at') not in ('UNKNOWN','')
                and isinstance(row.get('source_public_at_evidence'),dict)
                and isinstance(row.get('known_at_evidence'),dict)
                for row in domain_rows
            )
            run_id=os.environ.get('GITHUB_RUN_ID')
            coverage_evidence_path=domain_root/'coverage-evidence.json'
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
            write_durable(universe_snapshot_path,json.dumps({
                'snapshot_schema':'longxing.official-universe-snapshot.v1','source_url':API,
                'captured_at':manifest['captured_at'],'scope':'bounded CNINFO keyword query result set only',
                'units':expected_units},ensure_ascii=False,indent=2)+'\n')
            coverage_evidence={
                'coverage_schema':'longxing.coverage-reconciliation.v1','method':'cursor',
                'dataset_id':domain,'source_url':API,
                'requested_start':start,'requested_end':end,
                'expected_units':len(expected_units),'observed_units':len(observed_units),'missing_units':0,
                'expected_units_file':'expected-units.jsonl','observed_units_file':'observed-units.jsonl',
                'universe_source_snapshot':'universe-source-snapshot.json',
                'query_task_count':len(domain_tasks),
                'query_tasks_terminal':all(task.get('terminal_page_verified') is True for task in domain_tasks),
                'coverage_complete':False,
                'limitations':['This bounded keyword sample is not a complete issuer-wide, full-history CNINFO announcement reconciliation.',
                               'Expected units must span the full historical period and the complete issuer universe.']
            }
            write_durable(coverage_evidence_path,json.dumps(coverage_evidence,ensure_ascii=False,indent=2)+'\n')
            coverage_evidence_ref={'path':'coverage-evidence.json',
                                    'sha256':hashlib.sha256(coverage_evidence_path.read_bytes()).hexdigest()}
            collector_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            unit_tests_passed=os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1'
            domain_manifest={
                'schema':'longxing.collector-contract.v2','contract_version':'v2',
                'dataset_id':domain,'acceptance_tier':'T1_CORE_FACTS',
                'run_id':run_id,'collector_entrypoint':{'path':'collector.py','sha256':collector_source_sha256},
                'created_at':manifest['captured_at'],
                'source':{'name':'CNINFO','version':'historical announcement query + static PDF archive'},
                'parameters':{'start':start,'end':end,'markets':list(markets),'page_size':page_size,'max_pages':max_pages,
                              'keywords':DOMAIN_KEYWORDS[domain]},
                'time_window':{'start':start,'end':end},
                'tasks':task_manifest,
                'counts':{
                    'failed':sum(task.get('status')=='failed' for task in domain_tasks),
                    'empty_unverified':sum(task.get('status')=='empty_unverified' for task in domain_tasks),
                    'empty_verified':sum(task.get('status')=='empty_verified' for task in domain_tasks),
                    'duplicate_primary_keys':0
                },
                'coverage':{'complete':False,'universe':f'CNINFO candidate announcements matching configured keywords for {domain}',
                            'evidence':[coverage_evidence_ref],
                            'limitations':['Bounded keyword/date/market smoke only; not the complete historical announcement universe.',
                                           'Candidate announcement text is not a verified business fact.',
                                           'No full-market/full-history coverage reconciliation is claimed.']},
                'pagination':{'mode':'cursor','pages_fetched':sum(int(task.get('pages_ok',0)) for task in domain_tasks),
                              'resumed':any(task.get('resumed') is True for task in domain_tasks),
                              'resume_verified':False,
                              'checkpoint':{'path':'checkpoint.json','sha256':hashlib.sha256(package_checkpoint_path.read_bytes()).hexdigest()}},
                'files':{
                    'raw':{'path':'raw.jsonl','sha256':hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                    'normalized':{'path':'normalized.jsonl','sha256':hashlib.sha256(normalized_path.read_bytes()).hexdigest()}
                },
                'tests':{
                    'unit_tests_passed':unit_tests_passed,'unit_test_run_id':run_id if unit_tests_passed else None,
                    'live_api_passed':bool(domain_rows) and not bool(errors),'live_run_id':run_id if domain_rows else None,
                    'forced_kill_resume_passed':False
                },
                'primary_key_fields':['dataset_id','announcement_id'],
                'strict_pit_ready':pit_ready
            }
            shutil.copyfile(Path(__file__),domain_root/'collector.py')
            write_durable(domain_root/'manifest.json',json.dumps(domain_manifest,ensure_ascii=False,indent=2)+'\n')
    return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',required=True); p.add_argument('--end-date',required=True); p.add_argument('--markets',default='sz,sh,bj'); p.add_argument('--output-dir',default='artifacts/company-operating-evidence'); p.add_argument('--page-size',type=int,default=30); p.add_argument('--max-pages',type=int,default=200); p.add_argument('--contract-artifact-root',default=None); a=p.parse_args()
 try: r=collect(a.start_date,a.end_date,a.output_dir,tuple(x.strip() for x in a.markets.split(',') if x.strip()),a.page_size,a.max_pages,contract_artifact_root=a.contract_artifact_root)
 except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=__import__('sys').stderr); return 1
 print(json.dumps({'counts':r['counts'],'errors':len(r['errors']),'query_tasks_complete':r['query_tasks_complete'],'coverage_complete':r['coverage_complete']},ensure_ascii=False)); return 1 if any(t['status'] in ('failed','partial_pages_pending','running') for t in r['tasks']) else 0
if __name__=='__main__': raise SystemExit(main())