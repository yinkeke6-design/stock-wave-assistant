#!/usr/bin/env python3
"""Collect daily market sentiment proxies with resumable raw/normalized outputs."""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path

DATASET='market_daily_breadth_turnover_sentiment_history'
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
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def primary_key(record):
    source=record.get('source_record') or record.get('fields') or {}
    code=source.get('代码') or source.get('股票代码') or source.get('证券代码') or source.get('code')
    if code not in (None,''):
        kind,value='security',str(code).strip()
    else:
        metric=source.get('单日情况') or source.get('指标') or source.get('项目') or source.get('名称')
        kind,value=('metric',str(metric).strip()) if metric not in (None,'') else ('row_hash',hashlib.sha256(json.dumps(source,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest())
    return '|'.join((str(record.get('dataset_id',DATASET)),str(record.get('trade_date','')),str(record.get('feed','')),kind,value))
def official_publication_time(source):
    # Only explicit timezone-aware source publication fields qualify; never infer
    # publication time from the trade date or retrieval timestamp.
    for name in ('官方发布时间','发布时间','公告时间','publish_time','publishDate','source_public_at','first_public_at'):
        value=source.get(name)
        if value in (None,''): continue
        try:
            parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
            if parsed.tzinfo is not None and parsed.utcoffset() is not None:
                return parsed.astimezone(timezone.utc).isoformat()
        except (TypeError,ValueError):
            pass
    return None
def collect(dates,outdir,providers=None,retries=3,sleep_seconds=1.0):
    if not dates: raise ValueError('dates required')
    if retries<1: raise ValueError('retries must be >= 1')
    if providers is None:
        ak=importlib.import_module('akshare')
        sse_daily=getattr(ak,'stock_deal_daily_sse',None) or getattr(ak,'stock_sse_deal_daily',None)
        def sse_turnover_for_date(date):
            primary_error=None
            if sse_daily is not None:
                try:
                    primary=rows_of(sse_daily(date=date))
                    if primary:
                        return primary
                except Exception as exc:
                    primary_error=f'{type(exc).__name__}: {exc}'
            # Resilient fallback: Shanghai Composite daily bars expose the
            # exchange-wide traded amount as a market proxy. Keep the provider
            # explicit; never relabel this vendor series as an official SSE feed.
            fallback=getattr(ak,'stock_zh_index_daily_em',None)
            if fallback is None:
                raise RuntimeError('SSE daily turnover unavailable and Eastmoney index fallback missing; '+str(primary_error))
            history=rows_of(fallback(symbol='sh000001'))
            wanted=datetime.strptime(date,'%Y%m%d').date()
            for row in history:
                raw_date=row.get('日期') or row.get('date') or row.get('trade_date')
                try:
                    observed=datetime.strptime(str(raw_date)[:10].replace('/','-'),'%Y-%m-%d').date()
                except (TypeError,ValueError):
                    continue
                if observed==wanted:
                    amount=row.get('成交额') or row.get('amount') or row.get('turnover')
                    if amount in (None,''):
                        raise RuntimeError('Eastmoney Shanghai Composite row has no traded-amount field')
                    return [{**row,'_source_provider':'Eastmoney Shanghai Composite daily-bar traded-amount proxy','_source_endpoint':'stock_zh_index_daily_em(sh000001)'}]
            raise RuntimeError('no Shanghai Composite daily-bar row for '+date+'; primary='+str(primary_error))
        providers={'limit_up':lambda date:ak.stock_zt_pool_em(date=date),'limit_down':lambda date:ak.stock_zt_pool_dtgc_em(date=date),'broken_board':lambda date:ak.stock_zt_pool_zbgc_em(date=date),'previous_limit_up':lambda date:ak.stock_zt_pool_previous_em(date=date),'sse_turnover':sse_turnover_for_date}
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True)
    raw=outdir/'raw.jsonl'; normalized=outdir/'normalized.jsonl'; checkpoint=outdir/'checkpoint.json'; payload_dir=outdir/'source-payloads'; payload_dir.mkdir(exist_ok=True)
    state=json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else {'completed':[]}
    completed=set(state.get('completed',[])); tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0,'resumed':0,'duplicate_primary_keys':0,'duplicate_rows_suppressed':0}
    seen_keys=set()
    if raw.exists():
        with raw.open(encoding='utf-8') as existing:
            for line in existing:
                if line.strip():
                    prior=json.loads(line); pk=prior.get('primary_key') or primary_key(prior)
                    if pk in seen_keys: counts['duplicate_primary_keys']+=1
                    seen_keys.add(pk)
    mode='a' if raw.exists() else 'w'
    with raw.open(mode,encoding='utf-8') as rout, normalized.open(mode,encoding='utf-8') as nout:
        for date in sorted(set(dates)):
            for kind,fn in providers.items():
                key=f'{date}:{kind}'
                if key in completed:
                    counts['resumed']+=1; tasks.append({'date':date,'feed':kind,'status':'candidate_rows_acquired','resumed_from_checkpoint':True}); continue
                result=None; error=None; attempts=0
                for attempts in range(1,retries+1):
                    try: result=rows_of(fn(date)); break
                    except Exception as exc:
                        error=f'{type(exc).__name__}: {exc}'
                        if attempts<retries: time.sleep(sleep_seconds*attempts)
                task={'date':date,'feed':kind,'attempts':attempts}
                if result is None:
                    task.update(status='failed',error=error); counts['failed']+=1
                elif not result:
                    task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
                else:
                    captured=datetime.now(timezone.utc).isoformat()
                    written=0
                    for index,row in enumerate(result):
                        source_public_at=official_publication_time(row)
                        key_record={'dataset_id':DATASET,'trade_date':date,'feed':kind,'source_record':row}
                        pk=primary_key(key_record)
                        if pk in seen_keys:
                            counts['duplicate_rows_suppressed']+=1
                            continue
                        seen_keys.add(pk)
                        known_at=captured
                        payload_name=hashlib.sha256(pk.encode('utf-8')).hexdigest()+'.json'
                        payload_path=payload_dir/payload_name
                        payload_bytes=(json.dumps(row,ensure_ascii=False,sort_keys=True,default=str)+'\n').encode('utf-8')
                        if not payload_path.exists():
                            payload_path.write_bytes(payload_bytes)
                        payload_sha256=digest(payload_path)
                        source_name=row.get('_source_provider') or ('SSE daily turnover feed' if kind=='sse_turnover' else 'AkShare/Eastmoney limit-pool feed')
                        common={'dataset_id':DATASET,'data_class':'market_observation','trade_date':date,'feed':kind,'source':source_name,'source_row_number':index,'primary_key':pk,'report_period':None,'first_public_at':source_public_at,'source_public_at':source_public_at,'source_public_at_verified':row.get('source_public_at_verified') is True,'source_publication_evidence':row.get('source_publication_evidence') or {},'source_payload_path':'source-payloads/'+payload_name,'source_payload_sha256':payload_sha256,'known_at':known_at,'captured_at':captured,'available_at':captured}
                        record={**common,'source_record':row}
                        normalized_record={**common,'fields':{str(k):v for k,v in row.items()}}
                        rout.write(json.dumps(record,ensure_ascii=False,default=str)+'\n')
                        nout.write(json.dumps(normalized_record,ensure_ascii=False,default=str)+'\n')
                        written+=1
                    rout.flush(); nout.flush()
                    task.update(status='candidate_rows_acquired',row_count=written,source_rows=len(result)); counts['rows']+=written
                    completed.add(key)
                    checkpoint_tmp=checkpoint.with_suffix('.json.tmp')
                    with checkpoint_tmp.open('w',encoding='utf-8') as stream:
                        stream.write(json.dumps({'completed':sorted(completed)},indent=2)+'\n')
                        stream.flush(); os.fsync(stream.fileno())
                    checkpoint_tmp.replace(checkpoint)
                    # Test-only pause lets CI send SIGKILL after a durable live-source checkpoint.
                    pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0'))
                    if pause>0: time.sleep(pause)
                tasks.append(task)
    # A run with only failed/empty tasks still needs a durable, hashable checkpoint.
    if not checkpoint.exists():
        checkpoint_tmp=checkpoint.with_suffix('.json.tmp')
        with checkpoint_tmp.open('w',encoding='utf-8') as stream:
            stream.write(json.dumps({'completed':sorted(completed)},indent=2)+'\n')
            stream.flush(); os.fsync(stream.fileno())
        checkpoint_tmp.replace(checkpoint)
    captured_at=datetime.now(timezone.utc).isoformat()
    run_id=os.environ.get('GITHUB_RUN_ID')
    raw_records=[json.loads(line) for line in raw.open(encoding='utf-8') if line.strip()]
    # C6 is data-class aware: source observations need retained payload lineage;
    # derived metrics need reproducible input lineage; only publication events
    # require an official first-public timestamp/document.
    def has_class_provenance(row):
        data_class=row.get('data_class') or row.get('record_class')
        if data_class=='market_observation':
            payload=outdir/str(row.get('source_payload_path') or '__missing__')
            return (bool(row.get('trade_date')) and bool(row.get('source') or row.get('provider'))
                    and bool(row.get('captured_at')) and bool(row.get('available_at')) and bool(row.get('known_at'))
                    and payload.is_file() and digest(payload)==row.get('source_payload_sha256'))
        if data_class=='derived_metric':
            snapshot=outdir/str(row.get('input_snapshot_path') or '__missing__')
            return (bool(row.get('observation_date')) and bool(row.get('formula_id'))
                    and bool(row.get('formula_version')) and bool(row.get('input_dataset_ids'))
                    and snapshot.is_file() and digest(snapshot)==row.get('input_snapshot_sha256')
                    and bool(row.get('computed_at')) and bool(row.get('available_at')) and bool(row.get('known_at')))
        if data_class=='official_source_event':
            evidence=row.get('source_publication_evidence') or {}
            payload=outdir/str(evidence.get('source_payload_path') or '__missing__')
            return (row.get('source_public_at_verified') is True and bool(row.get('source_public_at'))
                    and evidence.get('published_at')==row.get('source_public_at')
                    and bool(evidence.get('document_id')) and bool(evidence.get('source_field'))
                    and bool(evidence.get('publisher')) and bool(evidence.get('url'))
                    and payload.is_file() and digest(payload)==evidence.get('source_payload_sha256'))
        return False
    c6_lineage_count=sum(1 for row in raw_records if has_class_provenance(row))
    strict_pit_eligible_count=0
    for row in raw_records:
        decision=row.get('pit_decision_at')
        if not decision:
            continue
        try:
            decision_dt=datetime.fromisoformat(str(decision).replace('Z','+00:00'))
            available=row.get('available_at')
            if not available and row.get('data_class')=='official_source_event':
                available=row.get('known_at')
            available_dt=datetime.fromisoformat(str(available).replace('Z','+00:00'))
            if decision_dt.tzinfo is not None and available_dt.tzinfo is not None and available_dt<=decision_dt:
                strict_pit_eligible_count+=1
        except (TypeError,ValueError):
            pass
    c6_provenance_complete=bool(raw_records) and c6_lineage_count==len(raw_records)
    pit_source_public_count=sum(1 for row in raw_records if row.get('source_public_at_verified') is True and row.get('source_public_at'))
    pit_known_count=sum(1 for row in raw_records if row.get('known_at'))
    strict_pit_ready=bool(raw_records) and strict_pit_eligible_count==len(raw_records)
    counts['rows_new_this_process']=counts['rows']
    counts['rows']=len(raw_records)
    forced_kill=os.environ.get('COLLECTOR_FORCED_KILL_RESUME_CONFIRMED')=='1' and counts['resumed']>0
    unit_tests=os.environ.get('COLLECTOR_UNIT_TESTS_PASSED')=='1'
    manifest={
        'dataset_id':DATASET,
        'run_id':run_id or 'UNKNOWN',
        'collector_entrypoint':'scripts/collect_market_daily_breadth_sentiment_history.py',
        'created_at':captured_at,
        'source':{'name':'AkShare Eastmoney limit pools + Shanghai market turnover','components':['Eastmoney limit-up/down/broken-board/previous-limit-up pools','SSE daily turnover with explicit Eastmoney Shanghai Composite fallback']},
        'sources':['AkShare Eastmoney limit pools','SSE daily turnover / Eastmoney Shanghai Composite traded-amount proxy'],
        'parameters':{'retries':retries,'requested_dates':sorted(set(dates))},
        'time_window':{'start':min(dates),'end':max(dates)},
        'requested_dates':sorted(set(dates)),
        'tasks':tasks,
        'counts':counts,
        'coverage':{'complete':False,'universe':'five sentiment feeds; not all A-share securities','evidence':['one bounded trading-date smoke only','Eastmoney limit pools are recent-only','SSE turnover covers Shanghai only, not total A-share turnover']},
        'coverage_complete':False,
        'historical_breadth_source_candidate':{'source':'BaoStock full-history daily bars','source_run_id':48123450347,'artifact_id':16282360967,'artifact_sha256':'617862abfdaf26107e091d17c4c1175ac19b80101d59aa3ce4a16723cf6496d2','reported_securities':5568,'reported_daily_rows':18767274,'reported_exchange_sessions':8781,'reported_breadth_days':8721,'date_range':['1990-12-19','2026-12-09'],'bse_included':False,'historical_delisted_bse_coverage':False,'eligible_for_c2_pass':False},
        'pagination':{'mode':'per-date-per-feed durable checkpoint','resumed':counts['resumed']>0,'resume_verified':forced_kill,'checkpoint':{'path':checkpoint.name,'sha256':digest(checkpoint)}},
        'c6_provenance_complete':c6_provenance_complete,
        'c6_provenance_verified_rows':c6_lineage_count,
        'c6_provenance_missing_rows':len(raw_records)-c6_lineage_count,
        'strict_pit_eligible_count':strict_pit_eligible_count,
        'strict_pit_ready':strict_pit_ready,
        'pit_evidence':{'records':len(raw_records),'source_public_at_present':pit_source_public_count,'source_public_at_missing':len(raw_records)-pit_source_public_count,'known_at_present':pit_known_count,'known_at_missing':len(raw_records)-pit_known_count,'known_at_semantics':'first_observed_and_persisted_at_utc','captured_at_semantics':'retrieval_time_only','strict_pit_ready':strict_pit_ready},
        'first_public_at':None,
        'known_at':None,
        'captured_at':captured_at,
        'files':{
            'raw':{'path':raw.name,'sha256':digest(raw),'rows':sum(1 for _ in raw.open(encoding='utf-8'))},
            'normalized':{'path':normalized.name,'sha256':digest(normalized),'rows':sum(1 for _ in normalized.open(encoding='utf-8'))},
            'checkpoint':checkpoint.name
        },
        'tests':{
            'unit_tests_passed':unit_tests,
            'unit_test_run_id':run_id if unit_tests else None,
            'live_api_passed':counts['rows_new_this_process']>0 and counts['failed']==0 and counts['empty_unverified']==0,
            'live_run_id':run_id if counts['rows']>0 else None,
            'forced_kill_resume_passed':forced_kill
        },
        'limitations':[
            'Sentiment pools are not full-market advancing/declining breadth.',
            'Eastmoney limit-pool feeds are recent-only.',
            'Shanghai turnover is an exchange-level proxy only, not total A-share turnover; fallback provider is recorded per row.',
            'Complete breadth requires complete all-A daily bars and listing/suspension/limit-rule controls.',
            'Empty responses remain empty_unverified and are retried on later runs.'
        ]
    }
    (outdir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return manifest
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--dates-file',required=True); p.add_argument('--output-dir',default='artifacts/market-breadth'); p.add_argument('--retries',type=int,default=3); a=p.parse_args()
    try: r=collect(read_dates(a.dates_file),a.output_dir,retries=a.retries)
    except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())
