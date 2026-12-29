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


def _atomic_json(path, payload):
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\\n").encode("utf-8")
    with temp.open("wb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def _record_page_checkpoint(outdir, feed, checkpoint_path, completed_pages):
    outdir = Path(outdir)
    state_path = outdir / "collector_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {
        "schema_version": 1, "feeds": {}, "completed_tasks": []
    }
    checkpoint_path = Path(checkpoint_path)
    state.setdefault("feeds", {})[feed] = {
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "completed_pages": sorted(int(page) for page in completed_pages),
    }
    state["completed_tasks"] = sorted(
        f"{feed_name}:{page}"
        for feed_name, details in state["feeds"].items()
        for page in details.get("completed_pages", [])
    )
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _atomic_json(state_path, state)
    pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
    if pause > 0:
        time.sleep(pause)


def collect_eastmoney_pages(feed, outdir, retries=2, timeout=(10, 35), page_size=500, max_pages_per_run=20):
    """Fetch Eastmoney pages independently; completed pages are durable checkpoints."""
    import requests
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    if feed == "pledges":
        base = {"sortColumns":"NOTICE_DATE","sortTypes":"-1","pageSize":str(page_size),
                "reportName":"RPTA_APP_ACCUMDETAILS","columns":"ALL","quoteColumns":"",
                "source":"WEB","client":"WEB"}
    elif feed == "reductions":
        base = {"sortColumns":"END_DATE,SECURITY_CODE,EITIME","sortTypes":"-1,-1,-1",
                "pageSize":str(page_size),"reportName":"RPT_SHARE_HOLDER_INCREASE",
                "quoteColumns":"f2~01~SECURITY_CODE~NEWEST_PRICE,f3~01~SECURITY_CODE~CHANGE_RATE_QUOTES",
                "quoteType":"0","columns":"ALL","source":"WEB","client":"WEB",
                "filter":'(DIRECTION="减持")'}
    else:
        raise ValueError("unsupported paged feed: "+feed)
    outdir = Path(outdir)
    # Checkpoints are query-scoped: changing page size, filters, endpoint or feed
    # must never reuse page numbers from a different result ordering.
    query_fingerprint = hashlib.sha256(json.dumps(
        {"feed": feed, "url": url, "params": base},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()[:16]
    checkpoint = outdir / f"{feed}.pages.{query_fingerprint}.jsonl"
    completed = {}
    if checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                # Legacy/unscoped or mismatched checkpoints are intentionally
                # ignored rather than risking omissions or cross-query mixing.
                if item.get("query_fingerprint") != query_fingerprint:
                    continue
                completed[int(item["page_number"])] = item.get("rows") or []
    def fetch_page(page):
        params = dict(base, pageNumber=str(page))
        last = None
        for attempt in range(1, retries + 1):
            try:
                response = requests.get(url, params=params, timeout=timeout,
                                        headers={"User-Agent":"Mozilla/5.0"})
                response.raise_for_status()
                payload = response.json()
                result = payload.get("result") or {}
                rows = result.get("data") or []
                if not isinstance(rows, list):
                    raise TypeError("Eastmoney result.data is not a list")
                return result, rows
            except Exception as exc:
                last = f"{type(exc).__name__}: {exc}"
                if attempt < retries:
                    time.sleep(attempt)
        raise RuntimeError(last or "page fetch failed")
    # Page 1 establishes the provider's current page count and is itself checkpointed.
    failed_pages = []
    if 1 not in completed:
        first_result, first_rows = fetch_page(1)
        total_pages = int(first_result.get("pages") or 0)
        if not total_pages and first_result.get("count") is not None:
            total_pages = (int(first_result.get("count") or 0) + page_size - 1) // page_size
        completed[1] = first_rows
        with checkpoint.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"page_number":1,"rows":first_rows,
                                  "query_fingerprint":query_fingerprint,
                                  "captured_at":datetime.now(timezone.utc).isoformat()},
                                 ensure_ascii=False,default=str)+"\n")
            out.flush()
            os.fsync(out.fileno())
        _record_page_checkpoint(outdir, feed, checkpoint, completed)
    else:
        try:
            first_result, _ = fetch_page(1)
            total_pages = int(first_result.get("pages") or 0)
            if not total_pages and first_result.get("count") is not None:
                total_pages = (int(first_result.get("count") or 0) + page_size - 1) // page_size
        except Exception as exc:
            # Never discard checkpointed pages because refreshing page-count metadata failed.
            total_pages = max(completed)
            failed_pages.append({"page_number":1,"error":f"page-count refresh failed: {exc}"})
    if max_pages_per_run < 1:
        raise ValueError("max_pages_per_run must be >= 1")
    next_page = max(completed, default=0) + 1
    page_end = min(total_pages, next_page + max_pages_per_run - 1)
    for page in range(next_page, page_end + 1):
        if page in completed:
            continue
        try:
            _, rows = fetch_page(page)
            completed[page] = rows
            with checkpoint.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"page_number":page,"rows":rows,
                                      "query_fingerprint":query_fingerprint,
                                      "captured_at":datetime.now(timezone.utc).isoformat()},
                                     ensure_ascii=False,default=str)+"\n")
                out.flush()
                os.fsync(out.fileno())
            _record_page_checkpoint(outdir, feed, checkpoint, completed)
        except Exception as exc:
            failed_pages.append({"page_number":page,"error":str(exc)})
            # Stop at first gap; next run resumes from this page without losing prior pages.
            break
    all_rows = []
    for page in sorted(completed):
        all_rows.extend(completed[page])
    pending_pages = [page for page in range(1, total_pages + 1) if page not in completed]
    return all_rows, {"total_pages":total_pages,"completed_pages":sorted(completed),
                      "pending_pages":pending_pages,"coverage_complete":not pending_pages and not failed_pages,
                      "failed_pages":failed_pages,"checkpoint_file":checkpoint.name,"query_fingerprint":query_fingerprint}

def collect(start_date,end_date,outdir,providers=None,retries=1,sleep_seconds=1.0,timeout_seconds=90,max_pages_per_feed=20):
    for d in (start_date,end_date):
        if len(d)!=8 or not d.isdigit(): raise ValueError('dates must be YYYYMMDD')
        datetime.strptime(d,'%Y%m%d')
    if start_date>end_date: raise ValueError('start_date must not exceed end_date')
    if retries<1 or timeout_seconds<1: raise ValueError('retries and timeout_seconds must be >= 1')
    paged_feeds = set()
    page_details = {}
    if providers is None:
        ak=importlib.import_module('akshare')
        # Unlocks remain first; pledge/reduction feeds use independently resumable pages.
        providers={'unlocks':(ak.stock_restricted_release_detail_em,{'start_date':start_date,'end_date':end_date})}
        paged_feeds = {'pledges','reductions'}
    else:
        # Preserve injected test/provider order except that unlocks are always first.
        providers=dict(providers)
        if 'unlocks' in providers:
            providers={'unlocks':providers.pop('unlocks'),**providers}
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True); data=outdir/'pledge_reduction_unlocks.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0,'partial_pages_pending':0}
    seen_records=set()
    if data.exists():
        for line in data.read_text(encoding='utf-8').splitlines():
            if line.strip():
                existing=json.loads(line)
                key=(existing.get('feed'),hashlib.sha256(json.dumps(existing.get('source_record'),ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest())
                seen_records.add(key)
    with data.open('a',encoding='utf-8') as out:
        ordered = list(providers.items()) + [(k, (None, {})) for k in ('pledges','reductions') if k in paged_feeds]
        for kind,(fn,kwargs) in ordered:
            pages_pending=False
            if kind in paged_feeds:
                rows,detail=collect_eastmoney_pages(kind,outdir,retries=max(1,retries),timeout=(10,min(45,timeout_seconds)),max_pages_per_run=max_pages_per_feed)
                page_details[kind]=detail
                attempts=1
                error=(f"partial page failure: {detail['failed_pages'][0]}" if detail['failed_pages'] else None)
                pages_pending=bool(detail.get('pending_pages'))
            else:
                rows,attempts,error=call_retry(fn,kwargs,retries,sleep_seconds,timeout_seconds)
            task={'feed':kind,'query':kwargs,'attempts':attempts}
            if kind in page_details: task['pagination']=page_details[kind]
            if rows is None: task.update(status='failed',error=error); counts['failed']+=1
            elif error and not rows:
                task.update(status='partial_failed',error=error,row_count=0); counts['failed']+=1
            elif not rows and pages_pending:
                task.update(status='partial_pages_pending',row_count=0); counts['partial_pages_pending']=counts.get('partial_pages_pending',0)+1
            elif not rows: task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
            else:
                captured=datetime.now(timezone.utc).isoformat()
                written=0
                for row in rows:
                    key=(kind,hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest())
                    if key in seen_records: continue
                    event_date=(row.get('质押开始日期') or row.get('公告日期') or row.get('NOTICE_DATE')) if kind=='pledges' else ((row.get('变动截止日') or row.get('公告日') or row.get('END_DATE')) if kind=='reductions' else row.get('解禁时间'))
                    record={'dataset_id':'pledge_reduction_unlocks_history','feed':kind,'event_date':event_date,'first_public_at':None,'known_at':None,'captured_at':captured,'source':('Eastmoney paginated API' if kind in paged_feeds else 'AkShare.'+fn.__name__),'source_record':row}
                    out.write(json.dumps(record,ensure_ascii=False,default=str)+'\n')
                    seen_records.add(key); written+=1
                out.flush()
                status='partial_failed' if error else ('partial_pages_pending' if pages_pending else 'candidate_rows_acquired')
                task.update(status=status,row_count=written)
                counts['rows']+=written
                if error: task['error']=error; counts['failed']+=1
                elif pages_pending: counts['partial_pages_pending']+=1
            tasks.append(task); out.flush(); os.fsync(out.fileno()); os.fsync(out.fileno())
    manifest={'dataset_id':'pledge_reduction_unlocks_history','sources':['AkShare.stock_restricted_release_detail_em(start_date,end_date)','Eastmoney API RPTA_APP_ACCUMDETAILS (page checkpointed)','Eastmoney API RPT_SHARE_HOLDER_INCREASE (page checkpointed)'],'query_range':[start_date,end_date],'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'checkpoint_file':'collector_state.json','page_details':page_details,'strict_pit_ready':False,'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'limitations':['Unlock feed is collected first so its acquired rows survive later feed failures. Pledge and reduction feeds are page-checkpointed and resumable.','Pledge detail feed is a current provider snapshot, not a verified point-in-time historical series.','Reduction period and announcement date are preserved raw, not normalized to verified first-public time.','Unlock date is an event date, not disclosure time.','Provider historical range and completeness require independent reconciliation.','Empty results are empty_unverified, not proof of no events.']}
    manifest_path=outdir/'manifest.json'
    with manifest_path.open('w',encoding='utf-8') as stream:
        stream.write(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        stream.flush()
        os.fsync(stream.fileno())
    json.loads(manifest_path.read_text(encoding='utf-8'))
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',required=True); p.add_argument('--end-date',required=True); p.add_argument('--output-dir',default='artifacts/reduction-unlocks'); p.add_argument('--retries',type=int,default=1); p.add_argument('--timeout-seconds',type=int,default=90); p.add_argument('--max-pages-per-feed',type=int,default=20); a=p.parse_args()
    try: r=collect(a.start_date,a.end_date,a.output_dir,retries=a.retries,timeout_seconds=a.timeout_seconds,max_pages_per_feed=a.max_pages_per_feed)
    except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())
