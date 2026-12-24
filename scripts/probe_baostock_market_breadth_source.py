#!/usr/bin/env python3
"""Live audit of BaoStock's historical breadth source, universe and PIT limits."""
from __future__ import annotations
import argparse
import hashlib
import json
import socket
import time
from pathlib import Path
from collections import Counter
import baostock as bs

SAMPLE_CODES = ("sh.600000", "sz.000001", "sh.600002", "sz.000003")
SAMPLE_WINDOWS = (
    ("2010-01-04", "2010-01-08"),
    ("2018-01-02", "2018-01-08"),
    ("2024-01-02", "2024-01-08"),
)

def read_all(result):
    if result.error_code != "0":
        raise RuntimeError(f"BaoStock {result.error_code}: {result.error_msg}")
    rows=[]
    while result.next():
        rows.append(dict(zip(result.fields,result.get_row_data())))
    return rows

def query_with_retry(label, query, attempts=2):
    last_error=None
    for attempt in range(1, attempts+1):
        result=query()
        try:
            rows=read_all(result)
            return result, rows
        except Exception as exc:
            last_error=f"{type(exc).__name__}: {exc}"
            print(json.dumps({"probe":label,"attempt":attempt,"attempts":attempts,"error":last_error},ensure_ascii=False),flush=True)
            if attempt < attempts:
                try:
                    bs.logout()
                except Exception:
                    pass
                time.sleep(min(2 * attempt, 8))
                login=bs.login()
                if login.error_code != "0":
                    last_error=f"relogin failed: {login.error_code} {login.error_msg}; prior={last_error}"
    raise RuntimeError(f"{label} failed after {attempts} attempts: {last_error}")

def write_jsonl(path, rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+"\\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",default="artifacts/market-breadth/source-audit")
    args=parser.parse_args()
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=True)
    socket.setdefaulttimeout(60)
    login=bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        master_result, master_rows=query_with_retry(
            "query_stock_basic_full_universe",
            lambda: bs.query_stock_basic(code="",code_name=""))
        master_fields=list(master_result.fields)
        master_codes=[str(row.get("code","")).strip() for row in master_rows]
        duplicate_codes=len(master_codes)-len(set(master_codes))
        status_counts=dict(Counter(str(row.get("status","UNKNOWN")) for row in master_rows))
        master_sha=write_jsonl(output/"security-master.jsonl",master_rows)

        sample_rows=[]
        sample_results=[]
        fields="date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
        for code in SAMPLE_CODES:
            for start_date,end_date in SAMPLE_WINDOWS:
                label=f"history:{code}:{start_date}:{end_date}"
                result,rows=query_with_retry(
                    label,
                    lambda code=code,start_date=start_date,end_date=end_date:
                        bs.query_history_k_data_plus(code,fields,start_date=start_date,end_date=end_date,
                                                     frequency="d",adjustflag="3"))
                sample_rows.extend(rows)
                sample_results.append({
                    "code":code,"start_date":start_date,"end_date":end_date,
                    "rows":len(rows),"fields":list(result.fields),
                    "status":"success" if rows else "empty_unverified"
                })
        sample_sha=write_jsonl(output/"historical-samples.jsonl",sample_rows)
        official_time_fields=any(
            field.lower() in {"publish_time","publication_time","first_public_at","source_public_at","publishdate"}
            for field in master_fields)
        report={
            "schema":"longxing.market-breadth-source-audit.v1",
            "source":"BaoStock public SDK",
            "query":"query_stock_basic(code='', code_name='')",
            "security_master_rows":len(master_rows),
            "unique_security_codes":len(set(master_codes)),
            "duplicate_security_codes":duplicate_codes,
            "status_counts":status_counts,
            "master_fields":master_fields,
            "security_master_sha256":master_sha,
            "historical_sample_codes":list(SAMPLE_CODES),
            "historical_sample_windows":[list(x) for x in SAMPLE_WINDOWS],
            "historical_sample_tasks":sample_results,
            "historical_sample_rows":len(sample_rows),
            "historical_samples_sha256":sample_sha,
            "bse_included":False,
            "historical_delisted_bse_coverage":"UNKNOWN",
            "official_publication_time_field_present":official_time_fields,
            "source_public_at":"UNKNOWN" if not official_time_fields else "FIELD_PRESENT_REQUIRES_SEMANTIC_REVIEW",
            "coverage_complete":False,
            "blockers":[
                "BaoStock master is a source snapshot, not independently authenticated as the complete historical SH/SZ/BSE issuer universe.",
                "BaoStock master and daily samples do not include BSE securities.",
                "Historical delisted BSE coverage is not verified.",
                "Per-trading-session expected/observed/suspended/missing security reconciliation is not yet generated.",
                "Daily endpoint exposes trade date but no official publication timestamp; source_public_at remains UNKNOWN and strict PIT is false."
            ]
        }
        (output/"source-audit-manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False,sort_keys=True))
        if not master_rows or duplicate_codes:
            raise RuntimeError("full BaoStock master is empty or contains duplicate security codes")
        if not sample_rows:
            raise RuntimeError("all BaoStock historical cross-year sample windows returned no rows")
    finally:
        bs.logout()

if __name__=="__main__":
    main()
