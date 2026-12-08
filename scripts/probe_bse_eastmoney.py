#!/usr/bin/env python3
"""Collect and audit the current Beijing Stock Exchange universe and daily bars."""
import argparse
import csv
import gzip
import json
import socket
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://push2.eastmoney.com/api/qt/clist/get"
BASE_FALLBACKS = [
    "https://push2.eastmoney.com/api/qt/clist/get",
    "https://push2delay.eastmoney.com/api/qt/clist/get",
]
KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
KLINE_FALLBACKS = [
    "https://push2his.eastmoney.com/api/qt/stock/kline/get",
    "https://push2.eastmoney.com/api/qt/stock/kline/get",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
# s:2048 is the exchange/board selector. Do not union the broad m:0+t:81
# query: it also returns non-BSE securities and contaminates the universe.

def get_json(base_urls, params, attempts=6):
    last_error = None
    for attempt in range(attempts):
        base = base_urls[attempt % len(base_urls)]
        try:
            request = Request(base + "?" + urlencode(params), headers=HEADERS)
            with urlopen(request, timeout=25) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, socket.timeout) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 12))
    raise RuntimeError(f"request failed after {attempts} attempts: {last_error}")

def rows_from(payload):
    data = payload.get("data") or {}
    diff = data.get("diff") or []
    rows = list(diff.values()) if isinstance(diff, dict) else list(diff)
    return data, rows

def fetch_universe():
    params = {
        "pn": "1", "pz": "500", "po": "1", "np": "1",
        "fltt": "2", "invt": "2", "fid": "f3",
        "fs": "m:0+t:81+s:2048", "fields": "f12,f14,f26",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
    }
    payload = get_json(BASE_FALLBACKS, params)
    data, rows = rows_from(payload)
    total = int(data.get("total") or len(rows))
    securities = {str(x.get("f12")): x for x in rows if x.get("f12")}
    page_size = max(len(rows), 1)
    pages = (total + page_size - 1) // page_size
    errors = []
    pages_fetched = 1 if rows else 0
    for page in range(2, pages + 1):
        params["pn"] = str(page)
        time.sleep(1.5)
        try:
            _, more = rows_from(get_json(BASE_FALLBACKS, params))
            pages_fetched += 1
            for item in more:
                if item.get("f12"):
                    securities[str(item["f12"])] = item
        except Exception as exc:
            errors.append({"page": page, "error": str(exc)})
            break
    # Strictly retain exchange-coded BSE securities only.
    securities = {c: x for c, x in securities.items()
                  if c.startswith(("4", "8", "9"))}
    return securities, {"filter": params["fs"], "reported_total": total,
                        "unique_rows": len(securities), "pages_expected": pages,
                        "pages_fetched": pages_fetched,
                        "page_errors": errors}

def fetch_kline(code, end_date):
    params = {
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
        "klt": "101", "fqt": "0", "secid": "0." + code,
        "beg": "20210101", "end": end_date,
    }
    payload = get_json([KLINE], params, attempts=4)
    data = payload.get("data") or {}
    rows = data.get("klines") or []
    if not rows:
        raise RuntimeError("empty daily K-line response")
    return rows

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="bse-probe")
    parser.add_argument("--end-date", default="20261209")
    args = parser.parse_args()
    socket.setdefaulttimeout(30)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    securities, list_report = fetch_universe()
    if not securities:
        raise RuntimeError("strict Eastmoney BSE filter returned no securities")

    with open(out / "bse_securities.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["code", "name", "list_date"])
        for code, item in sorted(securities.items()):
            writer.writerow([code, item.get("f14", ""), item.get("f26", "")])

    daily_path = out / "bse_daily.csv.gz"
    daily_rows = success = 0
    errors = []
    first_date = last_date = None
    fields = ["date", "code", "open", "close", "high", "low", "volume",
              "amount", "amplitude", "pct_change", "change", "turnover", "market_cap"]
    with gzip.open(daily_path, "wt", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        for index, (code, item) in enumerate(sorted(securities.items()), start=1):
            try:
                klines = fetch_kline(code, args.end_date)
                for line in klines:
                    parts = line.split(",")
                    writer.writerow([parts[0], code] + parts[1:])
                    daily_rows += 1
                    d = parts[0]
                    first_date = min(first_date, d) if first_date else d
                    last_date = max(last_date, d) if last_date else d
                success += 1
            except Exception as exc:
                errors.append({"code": code, "name": item.get("f14", ""), "error": str(exc)})
            if index % 25 == 0:
                print(json.dumps({"processed": index, "total": len(securities),
                                  "daily_rows": daily_rows, "errors": len(errors)}), flush=True)
            time.sleep(0.18)

    report = {
        "source": "Eastmoney public quote API",
        "universe_filter": list_report,
        "bse_security_count": len(securities),
        "daily_securities_success": success,
        "daily_securities_failed": len(errors),
        "daily_rows": daily_rows,
        "daily_first_date": first_date,
        "daily_last_date": last_date,
        "daily_errors": errors,
        "coverage_complete": (not list_report["page_errors"]
                              and list_report["unique_rows"] == list_report["reported_total"]
                              and success == len(securities) and not errors),
        "historical_delisted_bse_coverage": False,
        "warning": "This is the current BSE universe only. Historical BSE delisted securities are not yet covered."
    }
    (out / "bse_probe_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
