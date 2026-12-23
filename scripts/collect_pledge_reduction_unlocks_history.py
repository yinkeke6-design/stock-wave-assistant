#!/usr/bin/env python3
"""Collect Eastmoney/AkShare shareholder reductions and restricted-share unlocks. Network calls are isolated in killable child processes."""
from __future__ import annotations
import argparse,hashlib,importlib,json,sys,time,multiprocessing,tempfile,os
from datetime import datetime,timezone
from pathlib import Path

def rows_of(x):
    if x is None or (hasattr(x,'empty') and x.empty): return []
    if hasattr(x,'to_dict'): return x.to_dict(orient='records')
    if isinstance(x,list): return [dict(v) for v in x]
    raise TypeError('unsupported provider response: '+type(x).__name__)

def _provider_worker(fn,kwargs,result_path):
    """Run an untrusted network provider in a killable child process."""
    try:
        payload={'ok':True,'rows':rows_of(fn(**kwargs))}
    except BaseException as exc:
        payload={'ok':False,'error':f'{type(exc).__name__}: {exc}'}
    Path(result_path).write_text(json.dumps(payload,ensure_ascii=False,default=str),encoding='utf-8')


def call_retry(fn,kwargs,retries,delay,timeout_seconds):
    """Hard timeout: terminate a provider process even if its socket read hangs."""
    err=None
    methods=multiprocessing.get_all_start_methods()
    ctx=multiprocessing.get_context('fork' if 'fork' in methods else methods[0])
    for n in range(1,retries+1):
        fd,result_path=tempfile.mkstemp(prefix='lx-provider-',suffix='.json')
        os.close(fd)
        try:
            proc=ctx.Process(target=_provider_worker,args=(fn,kwargs,result_path),daemon=True)
            proc.start()
            proc.join(timeout_seconds)
            if proc.is_alive():
                proc.terminate()
                proc.join(5)
                if proc.is_alive() and hasattr(proc,'kill'):
                    proc.kill()
                    proc.join()
                err=f'TimeoutError: provider process exceeded hard limit of {timeout_seconds}s'
            elif not os.path.exists(result_path) or os.path.getsize(result_path)==0:
                err=f'ProviderProcessError: child exited with code {proc.exitcode} without a result'
            else:
                payload=json.loads(Path(result_path).read_text(encoding='utf-8'))
                if payload.get('ok'):
                    return payload.get('rows') or [],n,None
                err=payload.get('error','ProviderProcessError: unknown child failure')
        except Exception as exc:
            err=f'{type(exc).__name__}: {exc}'
        finally:
            try: os.unlink(result_path)
            except FileNotFoundError: pass
        if n<retries: time.sleep(delay*n)
    return None,retries,err

def collect(start_date,end_date,outdir,providers=None,retries=1,sleep_seconds=1.0,timeout_seconds=90):
    for d in (start_date,end_date):
        if len(d)!=8 or not d.isdigit(): raise ValueError('dates must be YYYYMMDD')
        datetime.strptime(d,'%Y%m%d')
    if start_date>end_date: raise ValueError('start_date must not exceed end_date')
    if retries<1 or timeout_seconds<1: raise ValueError('retries and timeout_seconds must be >= 1')
    if providers is None:
        ak=importlib.import_module('akshare')
        # Acquire the bounded historical unlock feed first. A slow snapshot endpoint
        # must not prevent already-available unlock rows from reaching the artifact.
        providers={
            'unlocks':(ak.stock_restricted_release_detail_em,{'start_date':start_date,'end_date':end_date}),
            'pledges':(ak.stock_gpzy_pledge_ratio_detail_em,{}),
            'reductions':(ak.stock_ggcg_em,{'symbol':'股东减持'})
        }
    else:
        # Preserve injected test/provider order except that unlocks are always first.
        providers=dict(providers)
        if 'unlocks' in providers:
            providers={'unlocks':providers.pop('unlocks'),**providers}
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True); data=outdir/'pledge_reduction_unlocks.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0}
    with data.open('w',encoding='utf-8') as out:
        for kind,(fn,kwargs) in providers.items():
            rows,attempts,error=call_retry(fn,kwargs,retries,sleep_seconds,timeout_seconds)
            task={'feed':kind,'query':kwargs,'attempts':attempts}
            if rows is None: task.update(status='failed',error=error); counts['failed']+=1
            elif not rows: task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
            else:
                captured=datetime.now(timezone.utc).isoformat()
                for row in rows:
                    event_date=(row.get('质押开始日期') or row.get('公告日期')) if kind=='pledges' else ((row.get('变动截止日') or row.get('公告日')) if kind=='reductions' else row.get('解禁时间'))
                    out.write(json.dumps({'dataset_id':'pledge_reduction_unlocks_history','feed':kind,'event_date':event_date,'first_public_at':None,'known_at':None,'captured_at':captured,'source':'AkShare.'+fn.__name__,'source_record':row},ensure_ascii=False,default=str)+'\n')
                task.update(status='candidate_rows_acquired',row_count=len(rows)); counts['rows']+=len(rows)
            tasks.append(task); out.flush()
    manifest={'dataset_id':'pledge_reduction_unlocks_history','sources':['AkShare.stock_restricted_release_detail_em(start_date,end_date)','AkShare.stock_gpzy_pledge_ratio_detail_em()','AkShare.stock_ggcg_em(symbol=股东减持)'],'query_range':[start_date,end_date],'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'strict_pit_ready':False,'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'limitations':['Unlock feed is collected first so its acquired rows survive later feed failures.','Pledge detail feed is a current provider snapshot, not a verified point-in-time historical series.','Reduction period and announcement date are preserved raw, not normalized to verified first-public time.','Unlock date is an event date, not disclosure time.','Provider historical range and completeness require independent reconciliation.','Empty results are empty_unverified, not proof of no events.']}
    (outdir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',required=True); p.add_argument('--end-date',required=True); p.add_argument('--output-dir',default='artifacts/reduction-unlocks'); p.add_argument('--retries',type=int,default=1); p.add_argument('--timeout-seconds',type=int,default=90); a=p.parse_args()
    try: r=collect(a.start_date,a.end_date,a.output_dir,retries=a.retries,timeout_seconds=a.timeout_seconds)
    except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())
