#!/usr/bin/env python3
"""Collect auditable A-share daily history from BaoStock.

Writes raw (unadjusted) OHLCV and adjustment factors separately.
This is a collector, not a strategy backtester.
"""
from __future__ import annotations
import argparse, csv, gzip, json, socket, sys, time
from datetime import date
from pathlib import Path
from typing import Any
import baostock as bs

DAILY_FIELDS = [
    "date", "code", "open", "high", "low", "close", "preclose",
    "volume", "amount", "adjustflag", "turn", "tradestatus", "pctChg", "isST",
]
SMOKE_CODES = ["sh.600000", "sh.600002", "sz.000003"]
EXPECTED_DELISTED = {"sh.600002", "sz.000003"}

def read_result(rs: Any):
    if rs.error_code != "0":
        raise RuntimeError(f"BaoStock error {rs.error_code}: {rs.error_msg}")
    fields, rows = list(rs.fields), []
    while rs.next():
        rows.append(list(rs.get_row_data()))
    return fields, rows

def login():
    result = bs.login()
    if result.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {result.error_code} {result.error_msg}")

def query_retry(fn, label, attempts=2):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            return read_result(fn())
        except Exception as exc:
            last = exc
            if attempt < attempts:
                try:
                    bs.logout()
                except Exception:
                    pass
                time.sleep(min(2 ** attempt, 8))
                login()
    raise RuntimeError(f"{label} failed after {attempts} attempts: {last}")

def parse_date(value, name):
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SystemExit(f"{name} must be YYYY-MM-DD: {value}") from exc

def main():
    # Prevent a blocked TCP response from leaving an Actions runner hung indefinitely.
    socket.setdefaulttimeout(30)
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=("smoke", "full"), default="smoke")
    p.add_argument("--start-date", default="1990-12-19")
    p.add_argument("--end-date", default=date.today().isoformat())
    p.add_argument("--shard-index", type=int, default=0)
    p.add_argument("--shard-count", type=int, default=1)
    p.add_argument("--output", default="baostock-output")
    a = p.parse_args()
    start, end = parse_date(a.start_date, "start-date"), parse_date(a.end_date, "end-date")
    if start > end:
        raise SystemExit("start-date must not be later than end-date")
    if a.shard_count < 1 or not 0 <= a.shard_index < a.shard_count:
        raise SystemExit("invalid shard index/count")
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    errors, warnings, universe = [], [], []
    daily_count = factor_count = attempted = with_rows = 0
    first_seen = last_seen = None
    login()
    try:
        if a.mode == "smoke":
            # Query only a few active/delisted probes so the smoke test stays small.
            for sample_code in SMOKE_CODES:
                bf, br = query_retry(
                    lambda c=sample_code: bs.query_stock_basic(code=c),
                    f"query_stock_basic {sample_code}")
                for row in br:
                    item = dict(zip(bf, row))
                    if item.get("code"):
                        universe.append(item)
        else:
            bf, br = query_retry(lambda: bs.query_stock_basic(), "query_stock_basic")
            for row in br:
                item = dict(zip(bf, row))
                # type=1 is stock; retain status=0 delisted securities.
                if item.get("type") == "1" and item.get("code"):
                    universe.append(item)
        if a.mode == "full":
            try:
                tf, tr = query_retry(lambda: bs.query_terminated_stocks(end.isoformat()),
                                     "query_terminated_stocks")
                known = {x.get("code") for x in universe}
                for row in tr:
                    item = dict(zip(tf, row))
                    code = item.get("code")
                    if code and code not in known:
                        item.setdefault("type", "1")
                        item.setdefault("status", "0")
                        universe.append(item)
                        known.add(code)
            except Exception as exc:
                warnings.append(f"terminated-stock endpoint unavailable: {exc}")
        else:
            warnings.append("Smoke mode does not query the full terminated-stock endpoint; this is tested during full collection.")

        by_code = {}
        for item in universe:
            if item.get("code"):
                by_code.setdefault(item["code"], item)
        universe = sorted(by_code.values(), key=lambda x: x["code"])
        if a.mode == "smoke":
            lookup = {x["code"]: x for x in universe}
            selected = [lookup[c] for c in SMOKE_CODES if c in lookup]
            for code in SMOKE_CODES:
                if code not in lookup:
                    warnings.append(f"smoke sample absent from security master: {code}")
        else:
            selected = [x for i, x in enumerate(universe) if i % a.shard_count == a.shard_index]

        with gzip.open(out / "daily.csv.gz", "wt", newline="", encoding="utf-8") as df, \
             gzip.open(out / "adjust_factors.csv.gz", "wt", newline="", encoding="utf-8") as ff:
            dw, fw = csv.writer(df), csv.writer(ff)
            dw.writerow(DAILY_FIELDS)
            factor_header = False
            for sec in selected:
                code = sec["code"]
                ipo, outdate = sec.get("ipoDate", ""), sec.get("outDate", "")
                qstart = max(start, parse_date(ipo, "ipoDate")) if len(ipo) == 10 else start
                qend = min(end, parse_date(outdate, "outDate")) if len(outdate) == 10 else end
                if qstart > qend:
                    continue
                attempted += 1
                try:
                    fields, rows = query_retry(
                        lambda c=code, lo=qstart.isoformat(), hi=qend.isoformat():
                            bs.query_history_k_data_plus(
                                c, ",".join(DAILY_FIELDS), start_date=lo, end_date=hi,
                                frequency="d", adjustflag="3"),
                        f"daily history {code}")
                    if not set(DAILY_FIELDS).issubset(set(fields)):
                        raise RuntimeError(f"unexpected daily fields: {fields}")
                    for row in rows:
                        record = dict(zip(fields, row))
                        dw.writerow([record.get(k, "") for k in DAILY_FIELDS])
                        daily_count += 1
                        d = record.get("date", "")
                        if d:
                            first_seen = min(first_seen, d) if first_seen else d
                            last_seen = max(last_seen, d) if last_seen else d
                    if rows:
                        with_rows += 1
                    if a.mode == "full":
                        af, ar = query_retry(
                            lambda c=code, lo=qstart.isoformat(), hi=qend.isoformat():
                                bs.query_adjust_factor(c, start_date=lo, end_date=hi),
                            f"adjustment factors {code}")
                        if ar:
                            if not factor_header:
                                fw.writerow(af)
                                factor_header = True
                            fw.writerows(ar)
                            factor_count += len(ar)
                    time.sleep(0.12)
                except Exception as exc:
                    errors.append({"code": code, "stage": "history", "error": str(exc)})

        columns = sorted({k for x in universe for k in x})
        with open(out / "securities.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=columns)
            w.writeheader()
            w.writerows(universe)
        present_delisted = sorted(EXPECTED_DELISTED.intersection({x["code"] for x in universe}))
        manifest = {
            "source": "BaoStock public Python SDK",
            "mode": a.mode,
            "requested_start_date": a.start_date,
            "requested_end_date": a.end_date,
            "shard_index": a.shard_index,
            "shard_count": a.shard_count,
            "security_master_rows": len(universe),
            "selected_securities": len(selected),
            "stocks_attempted": attempted,
            "stocks_with_daily_rows": with_rows,
            "daily_rows": daily_count,
            "adjust_factor_rows": factor_count,
            "first_daily_date": first_seen,
            "last_daily_date": last_seen,
            "delisted_smoke_codes_present": present_delisted,
            "errors": errors,
            "warnings": warnings,
            "limitations": [
                "Daily OHLCV is raw unadjusted data (adjustflag=3); adjustment factors are separate.",
                "Security-master completeness, especially delisted stocks, requires independent audit.",
                "Historical daily price limits, point-in-time ST/board rules and point-in-time fundamentals are not included.",
                "Missing daily rows must be reconciled against exchange calendars and suspensions."
            ]
        }
        (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 1 if errors and a.mode == "full" else 0
    finally:
        try:
            bs.logout()
        except Exception:
            pass

if __name__ == "__main__":
    sys.exit(main())
