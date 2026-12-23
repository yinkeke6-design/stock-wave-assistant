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

def login(attempts=10):
    """Retry transient BaoStock socket/login failures before abandoning a shard."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            result = bs.login()
            if result.error_code == "0":
                print(f"[LOGIN OK] BaoStock session established on attempt {attempt}/{attempts}", flush=True)
                return
            last = RuntimeError(f"{result.error_code} {result.error_msg}")
        except Exception as exc:
            last = exc
        print(f"[LOGIN ERROR] attempt {attempt}/{attempts}: {last}", flush=True)
        try:
            bs.logout()
        except Exception:
            pass
        if attempt < attempts:
            delay = min(10 * (2 ** (attempt - 1)), 120)
            print(f"[LOGIN RETRY] waiting {delay}s before reconnect", flush=True)
            time.sleep(delay)
    raise RuntimeError(f"BaoStock login failed after {attempts} attempts: {last}")

def query_retry(fn, label, attempts=4):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            print(f"[QUERY] {label} attempt {attempt}/{attempts}", flush=True)
            result = read_result(fn())
            print(f"[QUERY OK] {label}: {len(result[1])} rows", flush=True)
            return result
        except Exception as exc:
            last = exc
            print(f"[QUERY ERROR] {label}: {exc}", flush=True)
            if attempt < attempts:
                try:
                    bs.logout()
                except Exception:
                    pass
                time.sleep(min(5 * (2 ** (attempt - 1)), 30))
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
        # The supported SDK exposes the complete security master via this query.
        # It includes status=0 rows for delisted securities.
        bf, br = query_retry(lambda: bs.query_stock_basic(), "query_stock_basic")
        for row in br:
            item = dict(zip(bf, row))
            if item.get("type") == "1" and item.get("code"):
                universe.append(item)
        by_code = {}
        for item in universe:
            if item.get("code"):
                by_code.setdefault(item["code"], item)
        universe = sorted(by_code.values(), key=lambda x: x["code"])
        lookup = {x["code"]: x for x in universe}
        selected = ([lookup[c] for c in SMOKE_CODES if c in lookup]
                    if a.mode == "smoke" else
                    [x for i, x in enumerate(universe) if i % a.shard_count == a.shard_index])
        present_delisted = sorted(EXPECTED_DELISTED.intersection(lookup))
        for code in sorted(EXPECTED_DELISTED - set(present_delisted)):
            warnings.append({"code": code, "stage": "universe",
                             "warning": "known delisted sample absent from BaoStock security master; delisted coverage gap"})
        if a.mode == "smoke":
            for code in SMOKE_CODES:
                if code not in lookup:
                    warnings.append({"code": code, "stage": "universe",
                                     "warning": "smoke sample absent from BaoStock security master; skipped"})

        # Per-security durable checkpoints: a completed stock is written atomically
        # before moving on, so a rerun can resume without re-querying successful stocks.
        checkpoint_dir = out / "stock-checkpoints"
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        checkpoint_path = out / "checkpoint.json"
        completed = set()
        if checkpoint_path.exists():
            try:
                checkpoint_data = json.loads(checkpoint_path.read_text(encoding="utf-8"))
                completed = set(checkpoint_data.get("completed_codes", []))
            except Exception as exc:
                raise RuntimeError(f"invalid checkpoint.json: {exc}") from exc

        for stock_no, sec in enumerate(selected, 1):
            code = sec["code"]
            safe_code = code.replace(".", "_")
            stock_file = checkpoint_dir / f"{safe_code}.json"
            if code in completed and stock_file.exists():
                print(f"[STOCK RESUME] {stock_no}/{len(selected)} {code} already checkpointed", flush=True)
                continue
            # A checkpoint is trusted only when its payload can be parsed.
            completed.discard(code)
            print(f"[STOCK] {stock_no}/{len(selected)} {code}", flush=True)
            ipo, outdate = sec.get("ipoDate", ""), sec.get("outDate", "")
            qstart = max(start, parse_date(ipo, "ipoDate")) if len(ipo) == 10 else start
            qend = min(end, parse_date(outdate, "outDate")) if len(outdate) == 10 else end
            if qstart > qend:
                payload = {"code": code, "daily_fields": DAILY_FIELDS, "daily_rows": [], "factor_fields": [], "factor_rows": []}
            else:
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
                    factor_fields, factor_rows = [], []
                    if a.mode == "full":
                        factor_fields, factor_rows = query_retry(
                            lambda c=code, lo=qstart.isoformat(), hi=qend.isoformat():
                                bs.query_adjust_factor(c, start_date=lo, end_date=hi),
                            f"adjustment factors {code}")
                    payload = {
                        "code": code, "daily_fields": fields, "daily_rows": rows,
                        "factor_fields": factor_fields, "factor_rows": factor_rows
                    }
                except Exception as exc:
                    print(f"[STOCK ERROR] {code}: {exc}", flush=True)
                    errors.append({"code": code, "stage": "history", "error": str(exc)})
                    continue

            tmp_stock_file = stock_file.with_suffix(".json.tmp")
            tmp_stock_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp_stock_file.replace(stock_file)
            completed.add(code)
            checkpoint_tmp = checkpoint_path.with_suffix(".json.tmp")
            checkpoint_tmp.write_text(json.dumps({
                "shard_index": a.shard_index,
                "shard_count": a.shard_count,
                "completed_codes": sorted(completed)
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            checkpoint_tmp.replace(checkpoint_path)
            print(f"[STOCK CHECKPOINTED] {code}; completed={len(completed)}/{len(selected)}", flush=True)
            time.sleep(0.12)

        # Rebuild final gzip files from durable per-stock payloads. A killed run
        # cannot leave a truncated gzip artifact that looks like a valid result.
        daily_count = factor_count = with_rows = 0
        first_seen = last_seen = None
        factor_header_written = False
        with gzip.open(out / "daily.csv.gz", "wt", newline="", encoding="utf-8") as df, \
             gzip.open(out / "adjust_factors.csv.gz", "wt", newline="", encoding="utf-8") as ff:
            dw, fw = csv.writer(df), csv.writer(ff)
            dw.writerow(DAILY_FIELDS)
            for sec in selected:
                code = sec["code"]
                stock_file = checkpoint_dir / f"{code.replace('.', '_')}.json"
                if not stock_file.exists():
                    continue
                payload = json.loads(stock_file.read_text(encoding="utf-8"))
                rows = payload.get("daily_rows", [])
                fields = payload.get("daily_fields", [])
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
                factor_rows = payload.get("factor_rows", [])
                factor_fields = payload.get("factor_fields", [])
                if factor_rows:
                    if not factor_header_written:
                        fw.writerow(factor_fields)
                        factor_header_written = True
                    fw.writerows(factor_rows)
                    factor_count += len(factor_rows)

        missing_checkpoints = sorted(set(x["code"] for x in selected) - completed)
        if missing_checkpoints:
            errors.extend({"code": code, "stage": "checkpoint", "error": "no completed checkpoint"} for code in missing_checkpoints)

        if a.mode == "smoke":
            if not selected:
                errors.append({
                    "stage": "smoke",
                    "error": "No configured smoke securities were found in the BaoStock security master."
                })
            elif daily_count == 0 or with_rows == 0:
                errors.append({
                    "stage": "smoke",
                    "error": "Smoke securities were selected but no daily history rows were returned."
                })
            elif last_seen and (end - date.fromisoformat(last_seen)).days > 14:
                errors.append({
                    "stage": "smoke",
                    "error": f"Latest smoke daily row {last_seen} is more than 14 days older than requested end date {end.isoformat()}."
                })

        columns = sorted({k for x in universe for k in x})
        with open(out / "securities.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=columns)
            w.writeheader()
            w.writerows(universe)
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
        return 1 if errors else 0
    finally:
        try:
            bs.logout()
        except Exception:
            pass

if __name__ == "__main__":
    sys.exit(main())
