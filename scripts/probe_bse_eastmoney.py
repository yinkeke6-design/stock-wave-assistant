#!/usr/bin/env python3
"""Probe Eastmoney's Beijing Stock Exchange universe and one daily K-line."""
import argparse
import csv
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
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}

def fetch_json(url, params, attempts=6):
    last_error = None
    hosts = BASE_FALLBACKS if url == BASE else [url]
    for attempt in range(attempts):
        host = hosts[attempt % len(hosts)]
        request_url = host + "?" + urlencode(params)
        try:
            request = Request(request_url, headers=HEADERS)
            with urlopen(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, socket.timeout) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 12))
    raise RuntimeError(f"request failed after {attempts} attempts across {len(hosts)} hosts: {last_error}")

def rows_from(payload):
    data = payload.get("data") or {}
    diff = data.get("diff") or []
    rows = list(diff.values()) if isinstance(diff, dict) else list(diff)
    return data, rows

def fetch_filter(filter_value):
    params = {
        "pn": "1", "pz": "500", "po": "1", "np": "1",
        "fltt": "2", "invt": "2", "fid": "f3",
        "fs": filter_value, "fields": "f12,f14", "ut": "7eea3edcaed734bea9cbfc24409ed989",
    }
    first = fetch_json(BASE, params)
    data, rows = rows_from(first)
    reported_total = int(data.get("total") or len(rows))
    page_size = max(len(rows), 1)
    page_count = max((reported_total + page_size - 1) // page_size, 1)
    all_rows = list(rows)
    page_errors = []
    pages_fetched = 1 if rows else 0
    for page in range(2, page_count + 1):
        params["pn"] = str(page)
        time.sleep(1.2)
        try:
            _, page_rows = rows_from(fetch_json(BASE, params))
            all_rows.extend(page_rows)
            pages_fetched += 1
        except Exception as exc:
            page_errors.append({"page": page, "error": str(exc)})
            break
    unique = {str(x.get("f12", "")): x for x in all_rows if x.get("f12")}
    return unique, {"filter": filter_value, "reported_total": reported_total,
                    "pages_expected": page_count, "pages_fetched": pages_fetched,
                    "rows_returned": len(all_rows), "page_errors": page_errors}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="bse-probe")
    parser.add_argument("--end-date", default="20261209")
    args = parser.parse_args()
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    union, filter_reports = {}, []
    filter_errors = []
    filters = ("m:0+t:81+s:2048", "m:0+t:81")
    for filter_value in filters:
        try:
            rows, report = fetch_filter(filter_value)
            filter_reports.append(report)
            union.update(rows)
        except Exception as exc:
            filter_errors.append({"filter": filter_value, "error": str(exc)})
            if not union:
                raise
    securities = sorted(union.values(), key=lambda x: str(x.get("f12", "")))
    securities = [x for x in securities if str(x.get("f12", "")).startswith(("4", "8", "9"))]
    if not securities:
        raise RuntimeError("Eastmoney BSE list queries returned no Beijing-code securities")

    with open(out / "bse_securities.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["code", "name"])
        for item in securities:
            writer.writerow([item.get("f12", ""), item.get("f14", "")])

    sample_code = next((str(x.get("f12", "")) for x in securities
                        if str(x.get("f12", "")).startswith("920")),
                       str(securities[0].get("f12", "")))
    sample_item = next(x for x in securities if str(x.get("f12", "")) == sample_code)
    kparams = {
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
        "klt": "101", "fqt": "0",
        "secid": "0." + sample_code,
        "beg": "20210101", "end": args.end_date,
    }
    klines_payload = fetch_json(KLINE, kparams)
    kdata = klines_payload.get("data") or {}
    klines = kdata.get("klines") or []
    market_id = "0"
    if not klines:
        kparams["secid"] = "1." + sample_code
        klines_payload = fetch_json(KLINE, kparams)
        kdata = klines_payload.get("data") or {}
        klines = kdata.get("klines") or []
        market_id = "1"
    if not klines:
        raise RuntimeError(f"BSE sample {sample_code} found in list but K-line query returned no rows")

    columns = ["date", "open", "close", "high", "low", "volume", "amount",
               "amplitude", "pct_change", "change", "turnover", "market_cap"]
    with open(out / "bse_daily_sample.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for line in klines:
            writer.writerow(line.split(","))

    report = {
        "source": "Eastmoney public quote API",
        "filter_reports": filter_reports,
        "filter_errors": filter_errors,
        "bse_security_count_union": len(securities),
        "sample_code": sample_code,
        "sample_name": sample_item.get("f14", ""),
        "kline_market_id": market_id,
        "sample_daily_rows": len(klines),
        "sample_first_date": klines[0].split(",")[0],
        "sample_last_date": klines[-1].split(",")[0],
        "coverage_complete": not filter_errors and all(not x.get("page_errors") and x["rows_returned"] >= x["reported_total"] for x in filter_reports),
        "warning": "Current BSE list probe only; historical delisted BSE coverage still needs separate validation. Check coverage_complete before using this as a full BSE universe."
    }
    (out / "bse_probe_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
