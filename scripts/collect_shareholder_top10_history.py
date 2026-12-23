#!/usr/bin/env python3
"""Collect per-security quarterly top-10 shareholder snapshots via AkShare."""
from __future__ import annotations
import argparse,hashlib,importlib,json,sys,time
from datetime import datetime,timezone
from pathlib import Path

FEEDS=(('top10','stock_gdfx_top_10_em'),('top10_tradable','stock_gdfx_free_top_10_em'))
def read_lines(path):
    vals=sorted(set(x.strip() for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.lstrip().startswith('#')))
    if not vals: raise ValueError('input file is empty')
    return vals
def collect(securities,quarters,outdir,providers=None,retries=3,sleep_seconds=1.0):
    if not securities or not quarters: raise ValueError('securities and quarters are required')
    for q in quarters:
        if len(q)!=8 or not q.isdigit(): raise ValueError('quarter dates must be YYYYMMDD')
        datetime.strptime(q,'%Y%m%d')
    if providers is None:
        ak=importlib.import_module('akshare'); providers=tuple((k,getattr(ak,n)) for k,n in FEEDS)
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True); data=outdir/'shareholder_top10.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0}
    with data.open('w',encoding='utf-8') as out:
        for sec in sorted(set(securities)):
            if not (sec.startswith(('sh','sz','bj')) and sec[2:].isdigit()): raise ValueError('security must include sh/sz/bj prefix: '+sec)
            for q in sorted(set(quarters)):
                for kind,fn in providers:
                    rows=None; err=None; attempts=0
                    for attempts in range(1,retries+1):
                        try:
                            frame=fn(symbol=sec,date=q)
                            rows=[] if frame is None or (hasattr(frame,'empty') and frame.empty) else frame.to_dict(orient='records') if hasattr(frame,'to_dict') else list(frame)
                            break
                        except Exception as exc:
                            err=f'{type(exc).__name__}: {exc}'
                            if attempts<retries: time.sleep(sleep_seconds*attempts)
                    task={'security':sec,'report_period':q,'feed':kind,'attempts':attempts}
                    if rows is None: task.update(status='failed',error=err); counts['failed']+=1
                    elif not rows: task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
                    else:
                        captured=datetime.now(timezone.utc).isoformat()
                        for row in rows:
                            out.write(json.dumps({'dataset_id':'shareholder_top10_and_control_changes','security':sec,'report_period':q,'feed':kind,'first_public_at':None,'known_at':None,'captured_at':captured,'source':'AkShare.'+dict(FEEDS)[kind],'source_record':row},ensure_ascii=False,default=str)+'\\n')
                        task.update(status='candidate_rows_acquired',row_count=len(rows)); counts['rows']+=len(rows)
                    tasks.append(task); out.flush()
    manifest={'dataset_id':'shareholder_top10_and_control_changes','sources':['AkShare.stock_gdfx_top_10_em','AkShare.stock_gdfx_free_top_10_em'],'securities':sorted(set(securities)),'quarters':sorted(set(quarters)),'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'strict_pit_ready':False,'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'limitations':['Quarter-end report period is not public disclosure time.','No original filing links or verified first-public timestamps are inferred.','Per-security provider coverage and earliest available quarter must be reconciled.','Empty responses are empty_unverified, not proof of no shareholders.','Control/beneficial-owner change history requires legal-entity and filing-level linkage beyond these top-10 snapshots.']}
    (outdir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\\n',encoding='utf-8'); return manifest
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--securities-file',required=True); p.add_argument('--quarters-file',required=True); p.add_argument('--output-dir',default='artifacts/shareholder-top10'); p.add_argument('--retries',type=int,default=3); a=p.parse_args()
    try: r=collect(read_lines(a.securities_file),read_lines(a.quarters_file),a.output_dir,retries=a.retries)
    except Exception as exc: print(f'collector failed: {type(exc).__name__}: {exc}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())