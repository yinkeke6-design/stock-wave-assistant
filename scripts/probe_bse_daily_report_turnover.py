#!/usr/bin/env python3
"""Collect official BSE daily market turnover for the market-breadth session set."""
from __future__ import annotations
import argparse,hashlib,json,time
from datetime import datetime,timezone
from pathlib import Path
import requests

BASE="https://www.bse.cn"
ENDPOINT=BASE+"/marketStatController/dailyReport.do"
REFERER=BASE+"/static/statisticdata.html"
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Referer":REFERER,"Accept":"application/json, text/plain, */*"}

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def parse_report(raw:bytes,trade_date:str)->dict:
    text=raw.decode("utf-8","replace").strip()
    if text.startswith("[") or text.startswith("{"):
        payload=json.loads(text)
    else:
        left=text.find("(");right=text.rfind(")")
        if left<0 or right<=left:raise ValueError("BSE daily report is not JSON/JSONP")
        payload=json.loads(text[left+1:right])
    if not isinstance(payload,list):raise ValueError("BSE daily report payload is not a list")
    rows=[x for x in payload if isinstance(x,dict) and str(x.get("xxzrlx"))=="2"]
    expected=trade_date.replace("-","")
    if len(rows)!=1:raise ValueError(f"expected exactly one BSE stock market summary row, got {len(rows)}")
    row=rows[0]
    if str(row.get("rq"))!=expected:raise ValueError(f"BSE report date mismatch: {row.get('rq')} != {expected}")
    try:amount=float(row.get("hqcjje"))
    except (TypeError,ValueError):raise ValueError("BSE daily turnover hqcjje is not numeric")
    if amount<=0:raise ValueError("BSE daily turnover must be positive")
    return {"trade_date":trade_date,"market":"BJ","turnover_amount":amount,"turnover_unit":"CNY","source_field":"hqcjje","source_report_date":str(row["rq"]),"source_public_at":None,"source_public_at_verified":False,"source_row":row}

def fetch(session:requests.Session,trade_date:str)->bytes:
    response=session.get(ENDPOINT,params={"HQJSRQ":trade_date.replace("-","")},headers=HEADERS,timeout=25)
    response.raise_for_status()
    return response.content

def normalize_date(value)->str|None:
    if value is None:return None
    text=str(value).strip().replace("/","-")
    if len(text)==8 and text.isdigit():return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    if len(text)>=10:return text[:10]
    return None

def collect(market_jsonl:Path|None,dates:list[str],output:Path,fetcher=None)->dict:
    output.mkdir(parents=True,exist_ok=True);raw_dir=output/"raw";raw_dir.mkdir(parents=True,exist_ok=True)
    expected={normalize_date(x) for x in dates if normalize_date(x)}
    if market_jsonl:
        for line in market_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():continue
            row=json.loads(line)
            value=row.get("trade_date") or row.get("date") or (row.get("source_record") or {}).get("trade_date")
            normalized=normalize_date(value)
            if normalized:expected.add(normalized)
    sessions=sorted(expected)
    session=requests.Session();session.headers.update(HEADERS)
    successes=[];empty=[];failures=[];hashes=[]
    for index,day in enumerate(sessions):
        try:
            raw=fetcher(day) if fetcher else fetch(session,day)
            (raw_dir/f"{day}.json").write_bytes(raw)
            hashes.append({"trade_date":day,"sha256":sha256(raw),"bytes":len(raw),"path":f"raw/{day}.json"})
            row=parse_report(raw,day)
            row.update({"source_url":f"{ENDPOINT}?HQJSRQ={day.replace('-','')}","source_payload_sha256":sha256(raw),"known_at":datetime.now(timezone.utc).isoformat()})
            successes.append(row)
        except Exception as exc:
            failures.append({"trade_date":day,"error":f"{type(exc).__name__}: {exc}"})
        if index+1<len(sessions):time.sleep(0.15)
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in successes).encode()
    (output/"bse_daily_turnover.jsonl").write_bytes(jsonl)
    manifest={
        "schema":"longxing.bse-daily-market-turnover.v1","source":"BSE official dailyReport endpoint",
        "source_url":ENDPOINT,"expected_sessions":len(sessions),"success_rows":len(successes),
        "empty_rows":len(empty),"failed_rows":len(failures),"duplicate_primary_keys":len(successes)-len({x["trade_date"] for x in successes}),
        "source_public_at_verified_rows":sum(x.get("source_public_at_verified") is True for x in successes),
        "coverage_complete":len(successes)==len(sessions) and not failures,
        "failures":failures,"raw_hashes":hashes,
        "output_jsonl":{"path":"bse_daily_turnover.jsonl","rows":len(successes),"sha256":sha256(jsonl)},
        "limitation":"The official daily report provides trade-date turnover but no verified official publication timestamp. known_at is retrieval time only and cannot satisfy C6.",
    }
    (output/"bse_daily_turnover_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--market-jsonl");p.add_argument("--date",action="append",default=[]);p.add_argument("--output",required=True);a=p.parse_args()
    report=collect(Path(a.market_jsonl) if a.market_jsonl else None,a.date,Path(a.output))
    return 0 if report["coverage_complete"] else 1

if __name__=="__main__":raise SystemExit(main())
