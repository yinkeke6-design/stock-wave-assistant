#!/usr/bin/env python3
"""Probe BaoStock point-in-time industry/concept classification coverage.

This is an API validation job, not a backtest. It records the exact dates,
row counts, returned fields, distinct codes/categories, and errors.
"""
from __future__ import annotations
import json, socket, sys, time
from pathlib import Path
import baostock as bs

DATES = ["1991-12-31", "1995-12-29", "2000-12-29", "2005-12-30", "2006-12-29", "2007-12-31", "2008-12-31", "2009-12-31", "2010-12-31", "2015-12-31", "2020-12-31", "2024-12-31", "2026-12-09"]

def read_result(rs):
    if rs.error_code != "0":
        raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
    fields, rows = list(rs.fields), []
    while rs.next():
        rows.append(list(rs.get_row_data()))
    return fields, rows

def query_with_retry(fn, label):
    last = None
    for attempt in range(1, 4):
        try:
            print(f"[QUERY] {label} attempt {attempt}/3", flush=True)
            fields, rows = read_result(fn())
            print(f"[OK] {label}: {len(rows)} rows; fields={fields}", flush=True)
            return {"ok": True, "fields": fields, "rows": rows}
        except Exception as exc:
            last = str(exc)
            print(f"[ERROR] {label}: {last}", flush=True)
            if attempt < 3:
                try: bs.logout()
                except Exception: pass
                time.sleep(attempt * 5)
                login()
    return {"ok": False, "error": last, "fields": [], "rows": []}

def login():
    rs = bs.login()
    if rs.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {rs.error_code} {rs.error_msg}")

def summarize(payload, code_keys, name_keys):
    rows = payload["rows"]
    def idx(keys):
        for key in keys:
            if key in payload["fields"]: return payload["fields"].index(key)
        return None
    ci, ni = idx(code_keys), idx(name_keys)
    codes = sorted({r[ci] for r in rows if ci is not None and len(r) > ci and r[ci]})
    names = sorted({r[ni] for r in rows if ni is not None and len(r) > ni and r[ni]})
    return {"row_count": len(rows), "distinct_codes": len(codes),
            "distinct_categories": len(names), "sample_codes": codes[:8],
            "sample_categories": names[:20]}

def main():
    socket.setdefaulttimeout(25)
    out = Path("classification-probe")
    out.mkdir(parents=True, exist_ok=True)
    report = {"source": "BaoStock Python SDK", "dates": DATES, "concept_api_available": callable(getattr(bs, "query_stock_concept", None)), "results": [],
              "limitations": ["A successful historical-date response does not by itself prove complete point-in-time coverage.",
                              "Counts and returned fields must be compared with independent historical constituent sources.",
                              "A single year-end sample cannot establish daily membership continuity."]}
    login()
    try:
        for day in DATES:
            item = {"date": day}
            industry = query_with_retry(lambda d=day: bs.query_stock_industry(date=d), f"industry {day}")
            concept_fn = getattr(bs, "query_stock_concept", None)
            concept = (query_with_retry(lambda d=day: concept_fn(date=d), f"concept {day}")
                       if callable(concept_fn) else
                       {"ok": False, "error": "BaoStock SDK does not expose query_stock_concept", "fields": [], "rows": []})
            item["industry"] = {k:v for k,v in industry.items() if k != "rows"}
            item["concept"] = {k:v for k,v in concept.items() if k != "rows"}
            if industry["ok"]:
                item["industry"]["summary"] = summarize(industry, ["code"], ["industry"])
                (out / f"industry-{day}.json").write_text(json.dumps(industry, ensure_ascii=False), encoding="utf-8")
            if concept["ok"]:
                item["concept"]["summary"] = summarize(concept, ["code"], ["concept"])
                (out / f"concept-{day}.json").write_text(json.dumps(concept, ensure_ascii=False), encoding="utf-8")
            report["results"].append(item)
        (out / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        return 0 if all(x["industry"]["ok"] for x in report["results"]) else 1
    finally:
        try: bs.logout()
        except Exception: pass

if __name__ == "__main__":
    sys.exit(main())
