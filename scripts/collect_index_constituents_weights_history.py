#!/usr/bin/env python3
"""Archive CSI index constituent and weight snapshots from AkShare."""
from __future__ import annotations
import argparse,hashlib,importlib,json,sys,time
from datetime import datetime,timezone
from pathlib import Path

def read_codes(path):
    xs=sorted(set(x.strip() for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.lstrip().startswith('#')))
    if not xs: raise ValueError('index code file is empty')
    return xs
def rows_of(x):
    if x is None or (hasattr(x,'empty') and x.empty): return []
    if hasattr(x,'to_dict'): return x.to_dict(orient='records')
    if isinstance(x,list): return [dict(v) for v in x]
    raise TypeError('unsupported response: '+type(x).__name__)
def collect(index_codes,outdir,providers=None,retries=3,sleep_seconds=1.0):
    if not index_codes: raise ValueError('index_codes required')
    if retries<1: raise ValueError('retries must be >= 1')
    if providers is None:
        ak=importlib.import_module('akshare')
        providers={'constituents':ak.index_stock_cons_csindex,'weights':ak.index_stock_cons_weight_csindex}
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True); data=outdir/'index_constituents_weights.jsonl'
    tasks=[]; counts={'rows':0,'empty_unverified':0,'failed':0}
    with data.open('w',encoding='utf-8') as out:
        for code in sorted(set(index_codes)):
            for kind,fn in providers.items():
                result=None; error=None; attempts=0
                for attempts in range(1,retries+1):
                    try: result=rows_of(fn(symbol=code)); break
                    except Exception as exc:
                        error=f'{type(exc).__name__}: {exc}'
                        if attempts<retries: time.sleep(sleep_seconds*attempts)
                task={'index_code':code,'feed':kind,'attempts':attempts}
                if result is None: task.update(status='failed',error=error); counts['failed']+=1
                elif not result: task.update(status='empty_unverified',row_count=0); counts['empty_unverified']+=1
                else:
                    captured=datetime.now(timezone.utc).isoformat()
                    for row in result:
                        out.write(json.dumps({'dataset_id':'historical_index_constituents_weights','index_code':code,'feed':kind,'source_date':row.get('日期'),'first_public_at':None,'known_at':None,'captured_at':captured,'source':'AkShare.'+fn.__name__,'source_record':row},ensure_ascii=False,default=str)+'\n')
                    task.update(status='candidate_rows_acquired',row_count=len(result)); counts['rows']+=len(result)
                tasks.append(task); out.flush()
    manifest={'dataset_id':'historical_index_constituents_weights','sources':['AkShare.index_stock_cons_csindex','AkShare.index_stock_cons_weight_csindex'],'index_codes':sorted(set(index_codes)),'tasks':tasks,'counts':counts,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'strict_pit_ready':False,'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'limitations':['These interfaces provide provider snapshots; returned date is retained but not asserted as first-public timestamp.','A current snapshot does not reconstruct historical constituents/weights before the provider makes them available.','Repeated scheduled snapshots are required for forward PIT history; original index notices and effective dates must be reconciled.','Empty responses are empty_unverified.']}
    (outdir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--index-codes-file',required=True); p.add_argument('--output-dir',default='artifacts/index-constituents'); p.add_argument('--retries',type=int,default=3); a=p.parse_args()
    try: r=collect(read_codes(a.index_codes_file),a.output_dir,retries=a.retries)
    except Exception as e: print(f'collector failed: {type(e).__name__}: {e}',file=sys.stderr); return 1
    print(json.dumps(r['counts'],ensure_ascii=False)); return 1 if r['counts']['failed'] else 0
if __name__=='__main__': raise SystemExit(main())