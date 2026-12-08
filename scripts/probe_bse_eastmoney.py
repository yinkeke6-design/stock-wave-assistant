#!/usr/bin/env python3
"""Probe Eastmoney's Beijing Stock Exchange universe and one daily K-line.

Uses only Python's standard library so this can run beside the BaoStock audit.
The probe is intentionally strict: an empty response is not treated as coverage.
"""
import argparse
import csv
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://push2.eastmoney.com/api/qt/clist/get"
KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}

def fetch_json(url, params):
    request = Request(url + "?" + urlencode(params), headers=HEADERS)
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="bse-probe")
    parser.add_argument("--end-date", default="20261209")
    args = parser.parse_args()
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    params = {
        "pn": "1", "pz": "5000", "po": "1", "np": "1",
        "fltt": "2", "invt": "2", "fid": "f3",
        "fs": "m:0+t:81+s:2048", "fields": "f12,f14",
    }
    payload = fetch_json(BASE, params)
    data = payload.get("data") or {}
    diff = data.get("diff") or []
    if isinstance(diff, dict):
        securities = list(diff.values())
    else:
        securities = list(diff)
    if not securities:
        raise RuntimeError("Eastmoney BSE list query returned no securities; do not infer BSE coverage")

    with open(out / "bse_securities.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["code", "name"])
        for item in securities:
            writer.writerow([item.get("f12", ""), item.get("f14", "")])

    sample_code = str(securities[0].get("f12", ""))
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
        "filter": params["fs"],
        "bse_security_count": len(securities),
        "sample_code": sample_code,
        "sample_name": securities[0].get("f14", ""),
        "kline_market_id": market_id,
        "sample_daily_rows": len(klines),
        "sample_first_date": klines[0].split(",")[0],
        "sample_last_date": klines[-1].split(",")[0],
        "warning": "Current BSE list probe only; historical delisted BSE coverage still needs separate validation."
    }
    (out / "bse_probe_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
