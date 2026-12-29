#!/usr/bin/env python3
"""Collect per-security quarterly top-10 shareholder snapshots via AkShare.

Completed non-empty security/period/feed tasks are durable and resumable. Empty
and failed tasks remain retryable; report period is never treated as disclosure
or known-at time.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path

FEEDS=(('top10','stock_gdfx_top_10_em'),('top10_tradable','stock_gdfx_free_top_10_em'))

def read_lines(path):
    vals=sorted(set(x.strip() for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.lstrip().startswith('#')))
    if not vals: raise ValueError('input file is empty')
    return vals

def _json_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,default=str,separators=(',',':')).encode('utf-8')).hexdigest()

def _task_id(sec, quarter, kind):
    return f'{sec}|{quarter}|{kind}'

def _atomic_json(path, payload):
    path=Path(path); tmp=path.with_name(path.name+'.tmp')
    with tmp.open('w',encoding='utf-8') as stream:
        stream.write(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
        stream.flush(); os.fsync(stream.fileno())
    os.replace(tmp,path)
    dir_fd=os.open(str(path.parent),os.O_RDONLY)
    try: os.fsync(dir_fd)
    finally: os.close(dir_fd)
    json.loads(path.read_text(encoding='utf-8'))

def _normalized(sec, quarter, kind, row, digest):
    def pick(*names):
        for name in names:
            if row.get(name) not in (None,''):
                return row.get(name)
        return None
    return {
        'security_code':sec[2:],
        'exchange':sec[:2],
        'report_period':quarter,
        'feed':kind,
        'rank':pick('名次','排名','序号','rank'),
        'shareholder_name':pick('股东名称','股东','股东名称全称','shareholder_name'),
        'holding_quantity_raw':pick('持股数量','持股总数','持股数','holding_quantity'),
        'holding_ratio_raw':pick('持股比例','占总股本比例','持股占比','holding_ratio'),
        'source_record_hash':digest,
        'unit_status':'source_unit_unverified',
        'normalization_status':'partial_field_mapping'
    }

def collect(securities,quarters,outdir,providers=None,retries=3,sleep_seconds=1.0):
    if not securities or not quarters: raise ValueError('securities and quarters are required')
    if retries<1: raise ValueError('retries must be >= 1')
    for q in quarters:
        if len(q)!=8 or not q.isdigit(): raise ValueError('quarter dates must be YYYYMMDD')
        datetime.strptime(q,'%Y%m%d')
    securities=sorted(set(securities)); quarters=sorted(set(quarters))
    for sec in securities:
        if not (sec.startswith(('sh','sz','bj')) and sec[2:].isdigit()):
            raise ValueError('security must include sh/sz/bj prefix: '+sec)
    if providers is None:
        ak=importlib.import_module('akshare'); providers=tuple((k,getattr(ak,n)) for k,n in FEEDS)
    providers=tuple(providers)
    if not providers: raise ValueError('at least one provider feed is required')
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True)
    data=outdir/'shareholder_top10.jsonl'; checkpoint=outdir/'collector_state.json'
    completed=set()
    if checkpoint.exists():
        saved=json.loads(checkpoint.read_text(encoding='utf-8'))
        if saved.get('schema_version')!=1 or not isinstance(saved.get('completed_tasks'),list):
            raise ValueError('invalid collector checkpoint; refusing unsafe restart')
        completed=set(saved['completed_tasks'])
        saved_counts=saved.get('completed_task_row_counts')
        saved_hashes=saved.get('completed_task_row_hashes')
        # Legacy checkpoints did not bind completed tasks to durable row identities.
        # Re-query them rather than risk silently skipping data lost after checkpoint.
        if not isinstance(saved_counts,dict) or not isinstance(saved_hashes,dict):
            completed=set()
            saved_counts={}
            saved_hashes={}
        elif (any(not isinstance(v,int) or v<1 for v in saved_counts.values())
              or any(not isinstance(v,list) or not v
                     or any(not isinstance(h,str) or len(h)!=64
                            or any(ch not in '0123456789abcdef' for ch in h)
                            for h in v) for v in saved_hashes.values())):
            raise ValueError('invalid completed task integrity evidence; refusing unsafe restart')
    else:
        saved_counts={}
        saved_hashes={}
    existing_keys=set(); cumulative_rows=0
    if data.exists():
        for line_no,line in enumerate(data.read_text(encoding='utf-8').splitlines(),1):
            if not line.strip(): continue
            try: item=json.loads(line)
            except json.JSONDecodeError as exc: raise ValueError(f'invalid JSONL at line {line_no}: {exc}') from exc
            record=item.get('source_record',{})
            digest=_json_hash(record)
            stored_hash=item.get('source_record_hash')
            if stored_hash and stored_hash!=digest:
                raise ValueError(f'source_record_hash mismatch at line {line_no}')
            existing_keys.add((item.get('security'),item.get('report_period'),item.get('feed'),digest))
            cumulative_rows+=1
    # A completed checkpoint is trusted only when its exact source-row hashes remain durable.
    actual_task_hashes={}
    for sec,q,kind,digest in existing_keys:
        actual_task_hashes.setdefault(_task_id(sec,q,kind),set()).add(digest)
    for task_id in list(completed):
        actual=actual_task_hashes.get(task_id,set())
        expected=set(saved_hashes.get(task_id,[]))
        if len(actual)!=saved_counts.get(task_id) or actual!=expected:
            if not actual.issubset(expected):
                raise ValueError(f'durable rows differ from checkpoint for {task_id}; refusing unsafe resume')
            completed.discard(task_id)
            saved_counts.pop(task_id,None)
            saved_hashes.pop(task_id,None)
    tasks=[]; counts={'rows':0,'new_rows':0,'duplicate_rows':0,'empty_unverified':0,'failed':0,'skipped_completed':0}
    feed_names=dict(FEEDS)
    with data.open('a',encoding='utf-8') as out:
        for sec in securities:
            for q in quarters:
                for kind,fn in providers:
                    task_id=_task_id(sec,q,kind)
                    if task_id in completed:
                        tasks.append({'security':sec,'report_period':q,'feed':kind,'status':'skipped_completed'})
                        counts['skipped_completed']+=1
                        continue
                    # Persist an attempt boundary before the provider call. This makes
                    # forced termination recoverable even when the upstream API stalls
                    # or returns an empty/failed response before the post-attempt write.
                    _atomic_json(checkpoint,{'schema_version':1,'completed_tasks':sorted(completed),
                        'completed_task_row_counts':saved_counts,
                        'completed_task_row_hashes':saved_hashes,
                        'in_progress_task':task_id,
                        'updated_at':datetime.now(timezone.utc).isoformat()})
                    rows=None; err=None; attempts=0
                    for attempts in range(1,retries+1):
                        try:
                            frame=fn(symbol=sec,date=q)
                            rows=[] if frame is None or (hasattr(frame,'empty') and frame.empty) else frame.to_dict(orient='records') if hasattr(frame,'to_dict') else list(frame)
                            if not isinstance(rows,list): raise TypeError('provider rows must be a list')
                            break
                        except Exception as exc:
                            err=f'{type(exc).__name__}: {exc}'
                            if attempts<retries: time.sleep(sleep_seconds*attempts)
                    task={'security':sec,'report_period':q,'feed':kind,'attempts':attempts}
                    if rows is None:
                        task.update(status='failed',error=err); counts['failed']+=1
                    elif not rows:
                        task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
                    else:
                        captured=datetime.now(timezone.utc).isoformat(); added=0; duplicates=0
                        for row in rows:
                            digest=_json_hash(row); key=(sec,q,kind,digest)
                            if key in existing_keys:
                                duplicates+=1; continue
                            payload={'dataset_id':'shareholder_top10_and_control_changes','security':sec,
                                'report_period':q,'feed':kind,'first_public_at':None,'known_at':None,
                                'captured_at':captured,'source':'AkShare.'+feed_names.get(kind,getattr(fn,'__name__',kind)),
                                'source_record_hash':digest,'source_record':row,
                                'normalized_record':_normalized(sec,q,kind,row,digest)}
                            out.write(json.dumps(payload,ensure_ascii=False,default=str)+'\n')
                            existing_keys.add(key); added+=1
                        out.flush(); os.fsync(out.fileno())
                        task.update(status='candidate_rows_acquired',row_count=len(rows),new_rows=added,duplicate_rows=duplicates)
                        counts['rows']+=len(rows); counts['new_rows']+=added; counts['duplicate_rows']+=duplicates
                        # Only a non-empty successful provider response is terminal.
                        completed.add(task_id)
                        row_hashes=sorted({_json_hash(row) for row in rows})
                        saved_counts[task_id]=len(row_hashes)
                        saved_hashes[task_id]=row_hashes
                    tasks.append(task)
                    # Persist task row counts with completion state. On restart, a missing
                    # or truncated JSONL task is invalidated and fetched again.
                    _atomic_json(checkpoint,{'schema_version':1,'completed_tasks':sorted(completed),
                        'completed_task_row_counts':saved_counts,
                        'completed_task_row_hashes':saved_hashes,
                        'updated_at':datetime.now(timezone.utc).isoformat()})
                    pause=float(os.environ.get('COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS','0'))
                    if pause>0: time.sleep(pause)
    manifest={'dataset_id':'shareholder_top10_and_control_changes',
        'sources':['AkShare.stock_gdfx_top_10_em','AkShare.stock_gdfx_free_top_10_em'],
        'securities':securities,'quarters':quarters,'tasks':tasks,'counts':counts,
        'cumulative_rows':cumulative_rows+counts['new_rows'],'completed_task_count':len(completed),
        'pending_or_retryable_tasks':counts['empty_unverified']+counts['failed'],
        'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),
        'checkpoint_file':checkpoint.name,'strict_pit_ready':False,'first_public_at':None,'known_at':None,
        'captured_at':datetime.now(timezone.utc).isoformat(),
        'limitations':['Quarter-end report period is not public disclosure time.',
        'No original filing links or verified first-public timestamps are inferred.',
        'Per-security provider coverage and earliest available quarter must be reconciled.',
        'Empty responses are empty_unverified, not proof of no shareholders; empty and failed tasks remain retryable.',
        'Control/beneficial-owner change history requires legal-entity and filing-level linkage beyond these top-10 snapshots.',
        'Normalized holder fields are partial mappings; quantity/ratio units remain source_unit_unverified.']}
    _atomic_json(outdir/'manifest.json',manifest)
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--securities-file',required=True); p.add_argument('--quarters-file',required=True); p.add_argument('--output-dir',default='artifacts/shareholder-top10'); p.add_argument('--retries',type=int,default=3); a=p.parse_args()
    try: r=collect(read_lines(a.securities_file),read_lines(a.quarters_file),a.output_dir,retries=a.retries)
    except Exception as exc: print(f'collector failed: {type(exc).__name__}: {exc}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())
