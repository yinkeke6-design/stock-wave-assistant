#!/usr/bin/env python3
"""Cross-check BSE issuer K-lines against official daily market reports with resumable parallel fetch."""
from __future__ import annotations
import argparse,hashlib,json,time,os
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import defaultdict
from decimal import Decimal,InvalidOperation
from pathlib import Path
import requests

ENDPOINT="https://www.bse.cn/marketStatController/dailyReport.do"
REFERER="https://www.bse.cn/static/statisticdata.html"
START_DATE="2021-11-15"
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Referer":REFERER,"Accept":"application/json, text/plain, */*"}

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def atomic_write(path:Path,raw:bytes)->None:
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp");tmp.write_bytes(raw)
    with tmp.open("rb") as stream:os.fsync(stream.fileno())
    tmp.replace(path)

def money(value)->Decimal:
    try:return Decimal(str(value or 0)).quantize(Decimal("0.01"))
    except (InvalidOperation,ValueError):raise ValueError(f"invalid monetary value {value!r}")

def parse_report(raw:bytes,trade_date:str)->dict:
    text=raw.decode("utf-8","replace").strip()
    if text.startswith("[") or text.startswith("{"):payload=json.loads(text)
    else:
        left=text.find("(");right=text.rfind(")")
        if left<0 or right<=left:raise ValueError("BSE daily report is not JSON/JSONP")
        payload=json.loads(text[left+1:right])
    if not isinstance(payload,list):raise ValueError("BSE daily report payload is not a list")
    rows=[x for x in payload if isinstance(x,dict) and str(x.get("xxzrlx"))=="2"]
    if len(rows)!=1:raise ValueError(f"expected exactly one BSE stock market summary row, got {len(rows)}")
    row=rows[0];expected=trade_date.replace("-","")
    if str(row.get("rq"))!=expected:raise ValueError(f"BSE report date mismatch: {row.get('rq')} != {expected}")
    if money(row.get("hqcjje"))<=0:raise ValueError("BSE official turnover must be positive")
    return row

def fetch_report(session:requests.Session,trade_date:str,attempts:int=3)->bytes:
    last=None
    for attempt in range(1,attempts+1):
        try:
            response=session.get(ENDPOINT,params={"HQJSRQ":trade_date.replace("-","")},headers=HEADERS,timeout=25)
            response.raise_for_status()
            return response.content
        except Exception as exc:
            last=f"{type(exc).__name__}: {exc}"
            if attempt<attempts:time.sleep(attempt)
    raise RuntimeError(f"BSE daily report {trade_date} failed after {attempts} attempts: {last}")

def reconcile(bars_jsonl:Path,output:Path,start_date:str=START_DATE,fetcher=None,
              sleep_seconds:float=0.05,workers:int=6)->dict:
    if workers<1 or workers>12:raise ValueError("workers must be between 1 and 12")
    output.mkdir(parents=True,exist_ok=True);raw_dir=output/"raw";raw_dir.mkdir(parents=True,exist_ok=True)
    bars_path=Path(bars_jsonl);bars_raw=bars_path.read_bytes();bars_input_sha=sha256(bars_raw)
    bars_by_date=defaultdict(dict);intervals={};codes=set()
    for line_no,line in enumerate(bars_raw.decode("utf-8").splitlines(),1):
        if not line.strip():continue
        row=json.loads(line);code=str(row.get("code") or "");day=str(row.get("trade_date") or "")
        if len(code)!=6 or not code.isdigit() or len(day)!=10:raise ValueError(f"invalid BSE K-line row at line {line_no}")
        if day<start_date:continue
        if code in bars_by_date[day]:raise ValueError(f"duplicate BSE K-line key {code}/{day}")
        bars_by_date[day][code]=row;codes.add(code)
        if code not in intervals:intervals[code]=[day,day]
        else:intervals[code][0]=min(intervals[code][0],day);intervals[code][1]=max(intervals[code][1],day)
    sessions=sorted(bars_by_date)
    if not sessions:raise ValueError("no BSE K-line sessions in requested date range")
    checkpoint_path=output/"checkpoint.json"
    checkpoint=json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    if checkpoint.get("bars_input_sha256") and checkpoint["bars_input_sha256"]!=bars_input_sha:
        raise ValueError("BSE K-line input changed; refusing stale daily-report checkpoint")
    if checkpoint.get("start_date") and checkpoint["start_date"]!=start_date:
        raise ValueError("start_date changed; refusing stale daily-report checkpoint")
    completed=dict(checkpoint.get("completed_reports",{}));errors={x["trade_date"]:x for x in checkpoint.get("errors",[]) if x.get("trade_date")}
    reports={};hashes=[]
    for day,digest in list(completed.items()):
        raw_path=raw_dir/f"{day}.json"
        if day not in sessions or not raw_path.is_file():completed.pop(day,None);continue
        raw=raw_path.read_bytes()
        if sha256(raw)!=digest:completed.pop(day,None);continue
        try:
            reports[day]={"row":parse_report(raw,day),"sha256":digest,
                          "source_url":f"{ENDPOINT}?HQJSRQ={day.replace('-','')}"}
            hashes.append({"trade_date":day,"sha256":digest,"bytes":len(raw),"path":str(raw_path.relative_to(output))})
        except Exception:completed.pop(day,None);reports.pop(day,None)
    def persist():
        state={"schema":"longxing.bse-daily-report-checkpoint.v1","bars_input_sha256":bars_input_sha,
               "start_date":start_date,"expected_sessions":sessions,"completed_reports":dict(sorted(completed.items())),
               "completed_count":len(completed),"errors":list(errors.values())}
        atomic_write(checkpoint_path,(json.dumps(state,ensure_ascii=False,indent=2)+"\n").encode())
    pending=[day for day in sessions if day not in completed]
    def probe(day):
        session=requests.Session();session.headers.update(HEADERS)
        try:
            raw=fetcher(day) if fetcher else fetch_report(session,day)
            row=parse_report(raw,day);digest=sha256(raw)
            raw_path=raw_dir/f"{day}.json";atomic_write(raw_path,raw)
            if sleep_seconds:time.sleep(sleep_seconds)
            return day,raw,row,digest,None
        except Exception as exc:
            return day,None,None,None,{"trade_date":day,"error":f"{type(exc).__name__}: {exc}"}
        finally:session.close()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(probe,day):day for day in pending}
        for future in as_completed(futures):
            day,raw,row,digest,error=future.result()
            if error:errors[day]=error
            else:
                reports[day]={"row":row,"sha256":digest,"source_url":f"{ENDPOINT}?HQJSRQ={day.replace('-','')}"}
                completed[day]=digest;errors.pop(day,None)
                hashes.append({"trade_date":day,"sha256":digest,"bytes":len(raw),"path":f"raw/{day}.json"})
            persist()
    failures=[errors[d] for d in sorted(errors)]
    per_session=[];turnover_mismatches=[];missing_report=[]
    for day in sessions:
        observed=bars_by_date[day]
        expected_codes={code for code,(first,last) in intervals.items() if first<=day<=last}
        missing=sorted(expected_codes-set(observed))
        zero_trade=sorted(code for code,row in observed.items() if money(row.get("turnover_cny"))==0 and money(row.get("volume_shares"))==0)
        positive=sorted(set(observed)-set(zero_trade))
        observed_turnover=sum((money(row.get("turnover_cny")) for row in observed.values()),Decimal("0.00"))
        source=reports.get(day)
        if source is None:missing_report.append(day);official_turnover=None;difference=None;report_row={}
        else:
            report_row=source["row"];official_turnover=money(report_row.get("hqcjje"));difference=(observed_turnover-official_turnover).quantize(Decimal("0.01"))
            if difference!=0:turnover_mismatches.append({"trade_date":day,"kline_turnover_cny":str(observed_turnover),"official_turnover_cny":str(official_turnover),"difference_cny":str(difference)})
        per_session.append({"trade_date":day,"expected_codes_by_observed_lifecycle_interval":len(expected_codes),
            "observed_codes":len(observed),"zero_trade_no_volume_codes":len(zero_trade),"positive_turnover_codes":len(positive),
            "unexplained_missing_codes":len(missing),"missing_code_sample":missing[:20],"kline_turnover_cny":str(observed_turnover),
            "official_turnover_cny":str(official_turnover) if official_turnover is not None else None,
            "turnover_difference_cny":str(difference) if difference is not None else None,"turnover_match":difference==0 if difference is not None else False,
            "official_report_count_fields":{k:report_row.get(k) for k in ("gpgsjs","hqcjzs","hqcjbs","drxzjs")},
            "official_report_sha256":source["sha256"] if source else None})
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in per_session).encode()
    atomic_write(output/"bse_session_reconciliation.jsonl",jsonl)
    all_turnover_match=bool(per_session) and not missing_report and not turnover_mismatches and not failures
    no_unexplained_missing=all(x["unexplained_missing_codes"]==0 for x in per_session)
    manifest={"schema":"longxing.bse-official-daily-bar-reconciliation.v2",
        "source":"BSE official per-issuer daily K-line vs BSE official daily market report","source_authenticity_verified":True,
        "inputs":{"bse_official_daily_bars":{"sha256":bars_input_sha}},
        "kline_source_url":"https://www.bse.cn/companyEchartsController/getKLine/list/{code}.do",
        "daily_report_source_url":ENDPOINT,"start_date":start_date,"issuer_codes":len(codes),
        "kline_rows":sum(len(x) for x in bars_by_date.values()),"sessions_expected":len(sessions),
        "sessions_with_official_report":len(reports),"missing_report_sessions":missing_report,
        "failed_report_sessions":failures,"turnover_exact_match_sessions":sum(x["turnover_match"] for x in per_session),
        "turnover_mismatch_sessions":len(turnover_mismatches),"turnover_mismatches":turnover_mismatches[:50],
        "all_sessions_turnover_reconciled":all_turnover_match,
        "sessions_with_zero_volume_rows":sum(x["zero_trade_no_volume_codes"]>0 for x in per_session),
        "zero_volume_rows":sum(x["zero_trade_no_volume_codes"] for x in per_session),
        "sessions_with_unexplained_missing":sum(x["unexplained_missing_codes"]>0 for x in per_session),
        "unexplained_missing_rows":sum(x["unexplained_missing_codes"] for x in per_session),
        "all_observed_lifecycle_intervals_gap_free":no_unexplained_missing,\n        "independent_historical_roster_verified":False,\n        "suspension_classification_verified":False,\n        "verified_suspension_notice_rows":0,
        "suspension_classification":"UNKNOWN: zero-volume rows are retained as no-trade evidence, not promoted to verified suspension without official suspension notices",
        "source_public_at_verified_rows":0,"c2_eligible":False,
        "checkpoint":{"path":"checkpoint.json","completed_reports":len(completed),"expected_reports":len(sessions),
                      "sha256":sha256(checkpoint_path.read_bytes())},
        "raw_report_hashes":sorted(hashes,key=lambda x:x["trade_date"]),
        "output_jsonl":{"path":"bse_session_reconciliation.jsonl","rows":len(per_session),"sha256":sha256(jsonl)},
        "limitations":["Expected per-session membership is provisionally derived from each issuer's first/last observed K-line interval; it is not an independently complete historical BSE membership roster.",
            "Zero-volume K-line rows are no-trade evidence, not proof of official suspension status.",
            "The daily report has no verified official publication timestamp; C6 remains false."]}
    atomic_write(output/"bse_session_reconciliation_manifest.json",(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode())
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--bars-jsonl",required=True);p.add_argument("--output",required=True)
    p.add_argument("--start-date",default=START_DATE);p.add_argument("--sleep-seconds",type=float,default=0.05);p.add_argument("--workers",type=int,default=6);a=p.parse_args()
    report=reconcile(Path(a.bars_jsonl),Path(a.output),a.start_date,sleep_seconds=a.sleep_seconds,workers=a.workers)
    return 0 if report["all_sessions_turnover_reconciled"] and report["all_observed_lifecycle_intervals_gap_free"] else 1

if __name__=="__main__":raise SystemExit(main())
