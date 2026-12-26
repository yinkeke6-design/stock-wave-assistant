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
            stream.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+"\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()

def select_sample_codes(master_rows):
    equities=[row for row in master_rows if str(row.get("type"))=="1"]
    active={str(row.get("code")) for row in equities if str(row.get("status"))=="1"}
    selected=["sh.600000","sz.000001"]
    if not set(selected).issubset(active):
        raise RuntimeError("expected active SH/SZ sample securities missing from BaoStock equity universe")
    candidates=[row for row in equities if str(row.get("status"))=="0"
                and str(row.get("ipoDate",""))<="2010-01-01"
                and str(row.get("outDate",""))>="2020-01-01"]
    for prefix in ("sh.","sz."):
        matches=sorted((row for row in candidates if str(row.get("code","")).startswith(prefix)),
                       key=lambda row:str(row.get("outDate","")),reverse=True)
        if not matches:
            raise RuntimeError(f"no delisted {prefix} equity with 2010+ historical span in BaoStock master")
        selected.append(str(matches[0]["code"]))
    return selected

def assess_contract_gate(report, bse_manifest=None, session_reconciliation=None):
    """Fail closed unless historical BSE and per-session universe evidence are proven."""
    bse_ok = bool(bse_manifest and bse_manifest.get("coverage_complete") is True and bse_manifest.get("historical_delisted_bse_coverage") is True)
    reconciliation_ok = bool(session_reconciliation and session_reconciliation.get("all_sessions_reconciled") is True and session_reconciliation.get("missing_unexplained", 1) == 0)
    c2_blockers = []
    if not bse_ok:
        c2_blockers.append("current BSE list/daily bars do not prove historical delisted-BSE coverage")
    if not reconciliation_ok:
        c2_blockers.append("per-session expected/observed/suspended/missing reconciliation is absent or incomplete")
    c2 = not c2_blockers
    c6 = report.get("market_data_lineage_verified") is True
    return {"C2": {"pass": c2, "blockers": c2_blockers}, "C6": {"pass": c6, "blocker": None if c6 else "BaoStock security-master probe does not assess market-row provenance; downstream C6 audit must validate official events, source observations, and derived metrics by data class."}, "contract_pass": c2 and c6}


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
        master_sha=write_jsonl(output/"security-master-all-instruments.jsonl",master_rows)
        equity_rows=[row for row in master_rows if str(row.get("type"))=="1"]
        equity_codes=[str(row.get("code","")).strip() for row in equity_rows]
        equity_duplicates=len(equity_codes)-len(set(equity_codes))
        equity_status_counts=dict(Counter(str(row.get("status","UNKNOWN")) for row in equity_rows))
        equity_sha=write_jsonl(output/"equity-universe.jsonl",equity_rows)
        sample_codes=select_sample_codes(master_rows)

        sample_rows=[]
        sample_results=[]
        fields="date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
        for code in sample_codes:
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
            "all_instrument_rows":len(master_rows),
            "unique_all_instrument_codes":len(set(master_codes)),
            "duplicate_all_instrument_codes":duplicate_codes,
            "all_instrument_status_counts":status_counts,
            "master_fields":master_fields,
            "all_instrument_snapshot_sha256":master_sha,
            "equity_universe_rows":len(equity_rows),
            "unique_equity_codes":len(set(equity_codes)),
            "duplicate_equity_codes":equity_duplicates,
            "equity_status_counts":equity_status_counts,
            "equity_universe_sha256":equity_sha,
            "historical_sample_codes":sample_codes,
            "historical_sample_windows":[list(x) for x in SAMPLE_WINDOWS],
            "historical_sample_tasks":sample_results,
            "historical_sample_rows":len(sample_rows),
            "historical_samples_sha256":sample_sha,
            "bse_included":False,
            "historical_delisted_bse_coverage":"UNKNOWN",
            "official_publication_time_field_present":official_time_fields,
            "source_public_at":"UNKNOWN" if not official_time_fields else "FIELD_PRESENT_REQUIRES_SEMANTIC_REVIEW",
            "coverage_complete":False,
            "source_public_at_verified":False,
            "blockers":[
                "BaoStock master is a source snapshot, not independently authenticated as the complete historical SH/SZ/BSE issuer universe.",
                "BaoStock master and daily samples do not include BSE securities.",
                "Historical delisted BSE coverage is not verified.",
                "Per-trading-session expected/observed/suspended/missing security reconciliation is not yet generated.",
                "Daily endpoint exposes trade date but no official publication timestamp; source_public_at remains UNKNOWN and strict PIT is false."
            ]
        }
        report["contract_gate"] = assess_contract_gate(report)
        (output/"source-audit-manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False,sort_keys=True))
        if not master_rows or duplicate_codes or equity_duplicates:
            raise RuntimeError("full BaoStock master/equity universe is empty or contains duplicate security codes")
        if not sample_rows:
            raise RuntimeError("all BaoStock historical cross-year sample windows returned no rows")
    finally:
        bs.logout()

if __name__=="__main__":
    main()
