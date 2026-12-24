#!/usr/bin/env python3
"""Live audit of BaoStock's historical breadth source and its universe/PIT limits."""
from __future__ import annotations
import json, socket, time
from collections import Counter
import baostock as bs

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

def main():
    socket.setdefaulttimeout(60)
    login=bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        known_delisted=("sh.600002","sz.000003")
        # The full BaoStock security-master response is slow and has already
        # been audited in a prior successful run. Recheck only two known
        # delisted identities here; do not let a bulk universe transfer
        # starve the independent daily-history/PIT probe.
        sample_master={}
        for code in known_delisted:
            _, matches=query_with_retry(
                f"query_stock_basic({code})",
                lambda code=code: bs.query_stock_basic(code=code))
            sample_master[code]=any(r.get("code")==code for r in matches)
        history, sample_rows=query_with_retry(
            "query_history_k_data_plus",
            lambda: bs.query_history_k_data_plus(
                "sh.600000",
                "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST",
                start_date="2026-12-23",end_date="2026-12-23",
                frequency="d",adjustflag="3"))
        fields=list(history.fields)
        result={
            "source":"BaoStock public SDK",
            "security_master_rows":None,
            "security_master_rows_note":"bulk master row count from prior successful full query: 5569; current run uses bounded code-filtered checks",
            "known_delisted_samples_present":sample_master,
            "historical_daily_endpoint":"query_history_k_data_plus",
            "daily_fields":fields,
            "daily_sample_rows":len(sample_rows),
            "official_publication_time_field_present":any(
                x.lower() in {"publish_time","publication_time","first_public_at","source_public_at","publishdate"}
                for x in fields),
            "coverage_complete":False,
            "blockers":[
                "BaoStock security master is not an independently verified complete historical A-share universe.",
                "BaoStock historical daily fields expose trade date but no official publication timestamp.",
                "The existing retained 5,568-security full-history dataset explicitly excludes BSE; historical delisted BSE coverage is unverified."
            ]
        }
        print(json.dumps(result,ensure_ascii=False,sort_keys=True))
        if not sample_rows:
            raise RuntimeError("BaoStock live historical daily sample returned no rows")
    finally:
        bs.logout()

if __name__=="__main__":
    main()
