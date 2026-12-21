#!/usr/bin/env python3
"""Build auditable D4/D5/D7/D8 event candidates from dated A-share disclosure indexes.

This deliberately emits candidates, not verified facts. The upstream AkShare/Eastmoney
index exposes a calendar date rather than a trustworthy first-public timestamp and may
omit historical records. Original rows, hashes, source IDs and capture times are retained.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, random, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC=timezone.utc
RULES={
 "D4_business_technology":[
  "主营业务","业务构成","分部收入","产品","新产品","新技术","核心技术","技术突破","专利","知识产权",
  "发明专利","实用新型","技术许可","独家","唯一","国产替代","进口替代","认证","资质","研发"
 ],
 "D5_customer_supply_capacity":[
  "客户","供应商","战略合作","框架协议","采购合同","销售合同","重大合同","中标","中标候选人",
  "订单","在手订单","交付","验收","量产","批量生产","投产","试生产","产能","扩产","募投项目",
  "项目建设","设备采购","供应链","定点","客户验证","产品导入"
 ],
 "D7_capital_control":[
  "重大资产重组","资产重组","发行股份购买资产","收购","并购","资产注入","资产出售","控制权变更",
  "实际控制人","控股股东","股权转让","股份转让","协议转让","增持","减持","回购","股权激励",
  "定向增发","非公开发行","可转债","吸收合并","分拆上市","子公司股权"
 ],
 "D8_expectations_institution_events":[
  "业绩预告","业绩快报","业绩说明会","投资者关系活动","机构调研","调研纪要","分析师",
  "盈利预测","一致预期","评级","目标价","路演","机构投资者","股东大会","风险提示",
  "重大事项","停牌","复牌","异常波动","严重异常波动","股价异动"
 ]
}
RULE_VERSION="candidate-keywords-v1.0.0"

def stable_hash(v):
 return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":")).encode()).hexdigest()

def parse_day(s): return datetime.strptime(s,"%Y-%m-%d").date()

def shard_dates(start,end,index,count):
 if count < 1 or not 0 <= index < count:
  raise ValueError("invalid shard index/count")
 d=start
 while d<=end:
  if ((d-start).days % count)==index: yield d
  d+=timedelta(days=1)

def clear_date_failure(state, ds):
 state["failed_dates"]=[x for x in state.get("failed_dates",[]) if x.get("date") != ds]

def summarize_candidate_files(out):
 total=0
 counts={k:0 for k in RULES}
 for path in sorted(out.glob("*.jsonl.gz")):
  with gzip.open(path,"rt",encoding="utf-8") as stream:
   for line in stream:
    if not line.strip(): continue
    record=json.loads(line)
    total+=1
    if record.get("domain") in counts: counts[record["domain"]]+=1
 return total,counts

def main():
 p=argparse.ArgumentParser()
 p.add_argument("--start",required=True); p.add_argument("--end",required=True)
 p.add_argument("--shard-index",type=int,default=0); p.add_argument("--shard-count",type=int,default=8)
 p.add_argument("--out",default="artifacts/domain-event-candidates"); p.add_argument("--sleep",type=float,default=0.8)
 p.add_argument("--retries",type=int,default=4); p.add_argument("--resume",action="store_true"); p.add_argument("--upload-hf",action="store_true")
 a=p.parse_args(); start,end=parse_day(a.start),parse_day(a.end)
 if end<start or a.shard_count<1 or not 0<=a.shard_index<a.shard_count: raise SystemExit("invalid date range or shard")
 try: import akshare as ak
 except Exception as e: raise SystemExit("AkShare import failed: "+repr(e))
 out=Path(a.out)/f"shard-{a.shard_index:02d}"; out.mkdir(parents=True,exist_ok=True)
 state_path=out/"checkpoint.json"
 state=json.loads(state_path.read_text("utf-8")) if a.resume and state_path.exists() else {"completed_dates":[],"failed_dates":[]}
 completed=set(state.get("completed_dates",[])); stats=[]; total=0; domain_counts={k:0 for k in RULES}
 for day in shard_dates(start,end,a.shard_index,a.shard_count):
  ds=day.isoformat(); target=out/f"{ds}.jsonl.gz"
  if a.resume and ds in completed and target.exists():
   stats.append({"date":ds,"status":"restored"}); continue
  captured=datetime.now(UTC).isoformat(); frame=None; last_error=None
  for attempt in range(1,a.retries+1):
   try:
    frame=ak.stock_notice_report(symbol="全部",date=day.strftime("%Y%m%d")); last_error=None; break
   except Exception as exc:
    last_error=repr(exc)
    if attempt<a.retries: time.sleep(min(30,2**attempt)+random.random())
  if last_error:
   clear_date_failure(state,ds); state.setdefault("failed_dates",[]).append({"date":ds,"error":last_error})
   stats.append({"date":ds,"status":"failed","error":last_error})
   state["last_attempted_date"]=ds; state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
   time.sleep(max(0,a.sleep)); continue
  rows=[] if frame is None else frame.to_dict(orient="records")
  records=[]
  for row in rows:
   raw={str(k):(v.isoformat() if hasattr(v,"isoformat") else (None if v is None else str(v) if not isinstance(v,(str,int,float,bool,list,dict)) else v)) for k,v in row.items()}
   text_value=" ".join(str(raw.get(k,"")) for k in ("公告标题","标题","公告名称","公告类型","分类","类型"))
   matched=[domain for domain,terms in RULES.items() if any(term in text_value for term in terms)]
   if not matched: continue
   code=next((raw[k] for k in ("股票代码","证券代码","代码","stock_code","code") if raw.get(k) not in (None,"")),None)
   title=next((raw[k] for k in ("公告标题","标题","公告名称","title") if raw.get(k) not in (None,"")),None)
   pub=next((raw[k] for k in ("公告日期","发布日期","公告时间","publish_date","date") if raw.get(k) not in (None,"")),ds)
   source_id=next((raw[k] for k in ("公告ID","公告编号","信息ID","公告唯一标识","编码","art_code","id") if raw.get(k) not in (None,"")),None)
   rid=str(source_id or stable_hash([code,pub,title,raw]))
   h=stable_hash(raw)
   for domain in matched:
    records.append({
     "domain":domain,"candidate_id":stable_hash([domain,rid,h]),"classification_rule_version":RULE_VERSION,
     "security_code":str(code) if code is not None else None,"title":str(title) if title is not None else None,
     "event_date":ds,"provider_publication_value":str(pub),"first_public_at":None,"known_at":None,
     "captured_at":captured,"source_id":"akshare.stock_notice_report","source_provider":"Eastmoney via AkShare",
     "source_record_id":rid,"source_url":next((raw[k] for k in ("公告链接","详情链接","下载链接","网址","URL","url") if raw.get(k)),None),
     "raw_payload":raw,"raw_payload_hash":h,"candidate_status":"unverified_keyword_candidate",
     "strict_pit_ready":False
    })
    domain_counts[domain]+=1
  tmp=target.with_suffix(".tmp")
  with gzip.open(tmp,"wt",encoding="utf-8") as f:
   for rec in records: f.write(json.dumps(rec,ensure_ascii=False,sort_keys=True)+"\n")
  tmp.replace(target); total+=len(records); completed.add(ds)
  clear_date_failure(state,ds)
  state["completed_dates"]=sorted(completed); state["last_attempted_date"]=ds
  state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
  stats.append({"date":ds,"status":"success","index_rows":len(rows),"candidate_rows":len(records)})
  if len(stats)%25==0: print(json.dumps({"shard":a.shard_index,"days_processed":len(stats),"candidate_rows":total,"failed_dates":len(state.get("failed_dates",[]))}),flush=True)
  time.sleep(max(0,a.sleep))
 actual_total,actual_domain_counts=summarize_candidate_files(out)
 manifest={
  "dataset":"a_share_company_domain_event_candidates","shard_index":a.shard_index,"shard_count":a.shard_count,
  "requested_start":a.start,"requested_end":a.end,"queried_dates":len(stats),"successful_or_restored_dates":sum(x["status"] in ("success","restored") for x in stats),
  "failed_dates":state.get("failed_dates",[]),"candidate_rows":actual_total,"domain_candidate_rows":actual_domain_counts,
  "provider":"AkShare stock_notice_report(symbol='全部')","akshare_version":getattr(ak,"__version__","unknown"),
  "classification_rule_version":RULE_VERSION,"date_shard_rule":"calendar-day modulo shard-count",
  "coverage_warning":"Keyword candidates only; index completeness, original document text, entity resolution, exact first-public timestamps and event truth are unverified. D8 price/volume reaction joins are not performed.",
  "strict_pit_ready":False
 }
 (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
 print(json.dumps(manifest,ensure_ascii=False),flush=True)
 if a.upload_hf:
  token=os.getenv("HF_TOKEN")
  if not token: raise SystemExit("HF_TOKEN missing")
  from huggingface_hub import HfApi
  api=HfApi(token=token); repo=os.getenv("HF_DATASET_REPO","yinkaka2024/longxing-stock-data")
  api.create_repo(repo_id=repo,repo_type="dataset",exist_ok=True)
  result=api.upload_folder(repo_id=repo,repo_type="dataset",folder_path=str(out),path_in_repo=f"domain-event-candidates/runs/{os.getenv('GITHUB_RUN_ID','local')}/shard-{a.shard_index:02d}")
  print(json.dumps({"hf_upload":"success","commit_url":getattr(result,"commit_url",None)},ensure_ascii=False))
 if state.get("failed_dates"): raise SystemExit("partial date shard; rerun with --resume")
if __name__=="__main__": main()
