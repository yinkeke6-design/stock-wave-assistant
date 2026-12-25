#!/usr/bin/env python3
"""Cross-check all BSE issuer K-lines against the official BSE daily market report."""
from __future__ import annotations
import argparse, hashlib, json, time
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import requests

ENDPOINT="https://www.bse.cn/marketStatController/dailyReport.do"
REFERER="https://www.bse.cn/static/statisticdata.html"
START_DATE="2021-11-15"
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Referer":REFERER,"Accept":"application/json, text/plain, */*"}

def sha256(raw:bytes)->str:
    return hashlib.sha256(raw).hexdigest()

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
    row=rows[0]
    expected=trade_date.replace("-","")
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

def reconcile(bars_jsonl:Path,output:Path,start_date:str=START_DATE,fetcher=None,sleep_seconds:float=0.15)->dict:
    output.mkdir(parents=True,exist_ok=True)
    raw_dir=output/"raw";raw_dir.mkdir(parents=True,exist_ok=True)
    bars_by_date=defaultdict(dict);intervals={};codes=set()
    for line_no,line in enumerate(Path(bars_jsonl).read_text(encoding="utf-8").splitlines(),1):
        if not line.strip():continue
        row=json.loads(line);code=str(row.get("code") or "");day=str(row.get("trade_date") or "")
        if len(code)!=6 or not code.isdigit() or len(day)!=10:raise ValueError(f"invalid BSE K-line row at line {line_no}")
        if day<start_date:continue
        if code in bars_by_date[day]:raise ValueError(f"duplicate BSE K-line key {code}/{day}")
        bars_by_date[day][code]=row;codes.add(code)
        if code not in intervals:intervals[code]=[day,day]
        else:
            intervals[code][0]=min(intervals[code][0],day);intervals[code][1]=max(intervals[code][1],day)
    sessions=sorted(bars_by_date)
    if not sessions:raise ValueError("no BSE K-line sessions in requested date range")
    session=requests.Session();session.headers.update(HEADERS)
    reports={};hashes=[];failures=[]
    for index,day in enumerate(sessions):
        try:
            raw=fetcher(day) if fetcher else fetch_report(session,day)
            report=parse_report(raw,day)
            raw_path=raw_dir/f"{day}.json";tmp=raw_path.with_suffix(".json.tmp");tmp.write_bytes(raw);tmp.replace(raw_path)
            digest=sha256(raw);hashes.append({"trade_date":day,"sha256":digest,"bytes":len(raw),"path":str(raw_path.relative_to(output))})
            reports[day]={"row":report,"sha256":digest,"source_url":f"{ENDPOINT}?HQJSRQ={day.replace('-','')}"}
        except Exception as exc:
            failures.append({"trade_date":day,"error":f"{type(exc).__name__}: {exc}"})
        if fetcher is None and index+1<len(sessions) and sleep_seconds:time.sleep(sleep_seconds)
    session.close()
    per_session=[];turnover_mismatches=[];missing_report=[]
    for day in sessions:
        observed=bars_by_date[day]
        expected_codes={code for code,(first,last) in intervals.items() if first<=day<=last}
        missing=sorted(expected_codes-set(observed))
        zero_trade=sorted(code for code,row in observed.items() if money(row.get("turnover_cny"))==0 and money(row.get("volume_shares"))==0)
        positive=sorted(set(observed)-set(zero_trade))
        observed_turnover=sum((money(row.get("turnover_cny")) for row in observed.values()),Decimal("0.00"))
        source=reports.get(day)
        if source is None:
            missing_report.append(day);official_turnover=None;difference=None;report_row={}
        else:
            report_row=source["row"];official_turnover=money(report_row.get("hqcjje"));difference=(observed_turnover-official_turnover).quantize(Decimal("0.01"))
            if difference!=0:
                turnover_mismatches.append({"trade_date":day,"kline_turnover_cny":str(observed_turnover),"official_turnover_cny":str(official_turnover),"difference_cny":str(difference)})
        per_session.append({
            "trade_date":day,"expected_codes_by_observed_lifecycle_interval":len(expected_codes),
            "observed_codes":len(observed),"zero_trade_no_volume_codes":len(zero_trade),
            "positive_turnover_codes":len(positive),"unexplained_missing_codes":len(missing),
            "missing_code_sample":missing[:20],"kline_turnover_cny":str(observed_turnover),
            "official_turnover_cny":str(official_turnover) if official_turnover is not None else None,
            "turnover_difference_cny":str(difference) if difference is not None else None,
            "turnover_match":difference==0 if difference is not None else False,
            "official_report_count_fields":{k:report_row.get(k) for k in ("gpgsjs","hqcjzs","hqcjbs","drxzjs")},
            "official_report_sha256":source["sha256"] if source else None,
        })
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in per_session).encode()
    (output/"bse_session_reconciliation.jsonl").write_bytes(jsonl)
    all_turnover_match=bool(per_session) and not missing_report and not turnover_mismatches
    no_unexplained_missing=all(x["unexplained_missing_codes"]==0 for x in per_session)
    manifest={
        "schema":"longxing.bse-official-daily-bar-reconciliation.v1",
        "source":"BSE official per-issuer daily K-line vs BSE official daily market report",
        "kline_source_url":"https://www.bse.cn/companyEchartsController/getKLine/list/{code}.do",
        "daily_report_source_url":ENDPOINT,"start_date":start_date,
        "issuer_codes":len(codes),"kline_rows":sum(len(x) for x in bars_by_date.values()),
        "sessions_expected":len(sessions),"sessions_with_official_report":len(reports),
        "missing_report_sessions":missing_report,"failed_report_sessions":failures,
        "turnover_exact_match_sessions":sum(x["turnover_match"] for x in per_session),
        "turnover_mismatch_sessions":len(turnover_mismatches),"turnover_mismatches":turnover_mismatches[:50],
        "all_sessions_turnover_reconciled":all_turnover_match,
        "sessions_with_zero_volume_rows":sum(x["zero_trade_no_volume_codes"]>0 for x in per_session),
        "zero_volume_rows":sum(x["zero_trade_no_volume_codes"] for x in per_session),
        "sessions_with_unexplained_missing":sum(x["unexplained_missing_codes"]>0 for x in per_session),
        "unexplained_missing_rows":sum(x["unexplained_missing_codes"] for x in per_session),
        "all_observed_lifecycle_intervals_gap_free":no_unexplained_missing,
        "suspension_classification":"UNKNOWN: zero-volume rows are retained as no-trade evidence, not promoted to verified suspension without official suspension notices",
        "source_public_at_verified_rows":0,
        "c2_eligible":False,
        "limitations":[
            "Expected per-session membership is provisionally derived from each issuer's first/last observed K-line interval; it is not an independently complete historical BSE membership roster.",
            "Zero-volume K-line rows are no-trade evidence, not proof of official suspension status.",
            "The daily report has no verified official publication timestamp; C6 remains false.",
        ],
        "raw_report_hashes":hashes,
        "output_jsonl":{"path":"bse_session_reconciliation.jsonl","rows":len(per_session),"sha256":sha256(jsonl)},
    }
    (output/"bse_session_reconciliation_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--bars-jsonl",required=True);p.add_argument("--output",required=True);p.add_argument("--start-date",default=START_DATE);p.add_argument("--sleep-seconds",type=float,default=0.15);a=p.parse_args()
    report=reconcile(Path(a.bars_jsonl),Path(a.output),a.start_date,sleep_seconds=a.sleep_seconds)
    return 0 if report["all_sessions_turnover_reconciled"] and report["all_observed_lifecycle_intervals_gap_free"] else 1

if __name__=="__main__":raise SystemExit(main())
