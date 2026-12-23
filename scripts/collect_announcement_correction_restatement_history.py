#!/usr/bin/env python3
"""Collect CNINFO correction and financial-restatement announcement candidates."""
from __future__ import annotations
import argparse,hashlib,json,random,time
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

API='https://www.cninfo.com.cn/new/hisAnnouncement/query'; BASE='https://static.cninfo.com.cn/'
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
    fields={'column':'szse','tabName':'fulltext','pageNum':str(page),'pageSize':str(page_size),'columnTitle':'历史公告查询','plate':market,'stock':'','searchkey':keyword,'secid':'','category':'','trade':'','seDate':f'{start}~{end}','sortName':'公告时间','sortType':'desc'}
    x=json.loads(request(API+'?'+urlencode({'random':str(random.random())}),urlencode(fields).encode()).decode('utf-8-sig'))
    if isinstance(x,dict) and x.get('announcements') is None and int(x.get('totalRecordNum') or 0)==0 and int(x.get('totalpages') or 0)==0:
        # CNINFO returns null for valid zero-result queries; keep them empty_unverified.
        x['announcements']=[]
    if not isinstance(x,dict) or not isinstance(x.get('announcements'),list): raise RuntimeError(f'unexpected CNINFO response {type(x).__name__}: keys={list(x) if isinstance(x,dict) else None}; preview={str(x)[:300]}')
    return x
def collect(start,end,outdir,markets=('sz','sh','bj'),page_size=30,max_pages=100,delay=.2):
    lo=date.fromisoformat(start); hi=date.fromisoformat(end)
    if lo>hi or not 1<=page_size<=100 or max_pages<1: raise ValueError('invalid date/page settings')
    if any(x not in ('sz','sh','bj') for x in markets): raise ValueError('invalid market')
    root=Path(outdir); pdfdir=root/'pdf'; pdfdir.mkdir(parents=True,exist_ok=True); data=root/'correction_restatement_candidates.jsonl'
    tasks=[]; errors=[]; counts={k:0 for k in SEARCHES}; seen=set()
    with data.open('w',encoding='utf-8') as out:
      for domain,keywords in SEARCHES.items():
       for keyword in keywords:
        for market in markets:
         page=1; task={'dataset_id':domain,'keyword':keyword,'market':market,'pages_ok':0,'rows_seen':0,'status':'running'}
         try:
          while page<=max_pages:
           x=query(keyword,market,start,end,page,page_size); rows=x['announcements']; total=int(x.get('totalpages') or 0); task['pages_ok']+=1; task['rows_seen']+=len(rows)
           for item in rows:
            aid=str(item.get('announcementId') or '').strip(); rel=str(item.get('adjunctUrl') or '').lstrip('/')
            if not aid or not rel or (domain,aid) in seen: continue
            seen.add((domain,aid)); url=BASE+rel
            try:
             body=request(url,timeout=60)
             if not body.startswith(b'%PDF'): raise RuntimeError('download is not PDF')
             digest=hashlib.sha256(body).hexdigest(); name=f'{aid}_{digest[:12]}.pdf'; (pdfdir/name).write_bytes(body)
             out.write(json.dumps({'dataset_id':domain,'keyword':keyword,'market':market,'announcement_id':aid,'security_code':item.get('secCode'),'security_name':item.get('secName'),'title':item.get('announcementTitle'),'source_published_at_raw':item.get('announcementTime') or item.get('announcementTimeStr'),'first_public_at':None,'known_at':None,'captured_at':datetime.now(timezone.utc).isoformat(),'pdf_url':url,'pdf_path':f'pdf/{name}','sha256':digest,'bytes':len(body),'source':'CNINFO'},ensure_ascii=False)+'\n'); out.flush(); counts[domain]+=1
            except Exception as e: errors.append({'announcement_id':aid,'keyword':keyword,'error':str(e)})
           if not rows or (total and page>=total) or len(rows)<page_size: break
           page+=1; time.sleep(delay)
          task['status']='candidate_rows_acquired' if task['rows_seen'] else 'empty_unverified'
         except Exception as e: task.update(status='failed',error=str(e)); errors.append({'task':task})
         tasks.append(task)
    manifest={'datasets':list(SEARCHES),'date_range':{'start':start,'end':end},'markets':list(markets),'tasks':tasks,'counts':counts,'errors':errors,'data_file':data.name,'data_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'captured_at':datetime.now(timezone.utc).isoformat(),'strict_pit_ready':False,'limitations':['Keyword hits are candidate corrections/restatements; they are not linked to original versions until issuer, report period and announcement IDs are reconciled.','Raw CNINFO publication timestamp is not promoted to verified first_public_at or known_at.','Keyword search and empty results do not establish complete correction history.','Full-text comparison, version chains, restated-value extraction and PIT validation remain required.']}
    (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return manifest
def main():
 p=argparse.ArgumentParser(description=__doc__); p.add_argument('--start-date',required=True); p.add_argument('--end-date',required=True); p.add_argument('--markets',default='sz,sh,bj'); p.add_argument('--output-dir',default='artifacts/correction-restatement'); p.add_argument('--max-pages',type=int,default=100); a=p.parse_args()
 try: r=collect(a.start_date,a.end_date,a.output_dir,tuple(x.strip() for x in a.markets.split(',') if x.strip()),max_pages=a.max_pages)
 except Exception as e: print(f'collector failed: {e}',file=__import__('sys').stderr); return 1
 print(json.dumps({'counts':r['counts'],'errors':len(r['errors'])},ensure_ascii=False)); return 1 if any(t['status']=='failed' for t in r['tasks']) else 0
if __name__=='__main__': raise SystemExit(main())