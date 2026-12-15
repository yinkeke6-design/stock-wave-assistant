#!/usr/bin/env python3
"""Small, targeted BaoStock PIT financial verification for historical case dates."""
from __future__ import annotations
import argparse, json, socket, time
from datetime import date
from pathlib import Path
import baostock as bs

METHODS = {
    "profit": "query_profit_data",
    "growth": "query_growth_data",
    "operation": "query_operation_data",
    "balance": "query_balance_data",
    "cash_flow": "query_cash_flow_data",
}
CASES = [
    ("sz.002594", "2012-07-09"),
    ("sh.600584", "2014-09-24"),
]

def read_rows(rs):
    if rs.error_code != "0":
        raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
    fields = list(rs.fields)
    rows = []
    while rs.next():
        rows.append(dict(zip(fields, rs.get_row_data())))
    return fields, rows

def run(output):
    socket.setdefaulttimeout(30)
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    report = {"schema_version": 1, "source": "BaoStock PIT financial APIs",
              "rule": "Only rows with pubDate <= asof_date; rank by statDate then pubDate. No Eastmoney UPDATE_DATE inference.",
              "cases": [], "request_count": 0, "error_count": 0}
    try:
        for code, asof_s in CASES:
            asof = date.fromisoformat(asof_s)
            case = {"code": code, "asof_date": asof_s, "tables": {}}
            for table, method in METHODS.items():
                rows_all, errors, fields_seen = [], [], []
                for year in (asof.year - 1, asof.year):
                    for quarter in range(1, 5):
                        report["request_count"] += 1
                        try:
                            fields, rows = read_rows(getattr(bs, method)(code=code, year=year, quarter=quarter))
                            fields_seen = fields
                            for row in rows:
                                row["query_year"] = year
                                row["query_quarter"] = quarter
                                rows_all.append(row)
                        except Exception as exc:
                            errors.append({"year": year, "quarter": quarter, "error": str(exc)[:240]})
                            report["error_count"] += 1
                        time.sleep(0.15)
                eligible = []
                for row in rows_all:
                    pub = str(row.get("pubDate") or "")[:10]
                    stat = str(row.get("statDate") or "")[:10]
                    if len(pub) == 10 and len(stat) == 10 and pub <= asof_s and stat <= asof_s:
                        eligible.append(row)
                eligible.sort(key=lambda r: (str(r.get("statDate") or ""), str(r.get("pubDate") or "")), reverse=True)
                case["tables"][table] = {
                    "status": "AVAILABLE" if eligible else "NOT_AVAILABLE",
                    "fields": fields_seen,
                    "rows_scanned": len(rows_all),
                    "eligible_rows": len(eligible),
                    "latest_pit_row": eligible[0] if eligible else None,
                    "eligible_sample": eligible[:4],
                    "errors": errors,
                }
            statuses = {k: v["status"] for k, v in case["tables"].items()}
            case["five_table_pit_status"] = "AVAILABLE" if all(v == "AVAILABLE" for v in statuses.values()) else "PARTIAL"
            report["cases"].append(case)
            print(f"[CASE] {code} {asof_s}: {statuses}", flush=True)
    finally:
        try: bs.logout()
        except Exception: pass
    report["overall_status"] = "SUCCESS" if report["error_count"] == 0 else "PARTIAL_WITH_ERRORS"
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["overall_status"], "requests": report["request_count"],
                      "errors": report["error_count"], "cases": [
                          {"code": c["code"], "asof": c["asof_date"], "status": c["five_table_pit_status"],
                           "tables": {k: {"status": v["status"], "rows": v["eligible_rows"],
                                          "latest_pubDate": (v["latest_pit_row"] or {}).get("pubDate"),
                                          "latest_statDate": (v["latest_pit_row"] or {}).get("statDate")}
                                      for k, v in c["tables"].items()}}
                          for c in report["cases"]]}, ensure_ascii=False, indent=2), flush=True)
    return report

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="pit-financial-targeted/targeted-pit-financials.json")
    run(p.parse_args().output)
