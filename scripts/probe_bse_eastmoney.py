#!/usr/bin/env python3
"""Collect and audit the current Beijing Stock Exchange universe and daily bars."""
import argparse
import csv
import gzip
import json
import socket
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_FALLBACKS = [
    "https://push2.eastmoney.com/api/qt/clist/get",
    "https://push2delay.eastmoney.com/api/qt/clist/get",
]
KLINE_FALLBACKS = [
    "https://push2his.eastmoney.com/api/qt/stock/kline/get",
    "https://push2.eastmoney.com/api/qt/stock/kline/get",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
FIELDS = ["date", "code", "open", "close", "high", "low", "volume",
          "amount", "amplitude", "pct_change", "change", "turnover", "market_cap"]


def get_json(base_urls, params, attempts=8):
    last_error = None
    for attempt in range(attempts):
        base = base_urls[attempt % len(base_urls)]
        try:
            request = Request(base + "?" + urlencode(params), headers=HEADERS)
            with urlopen(request, timeout=25) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, socket.timeout, ValueError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(1.5 * (2 ** attempt), 20))
    raise RuntimeError(f"request failed after {attempts} attempts: {last_error}")


def rows_from(payload):
    data = payload.get("data") or {}
    diff = data.get("diff") or []
    rows = list(diff.values()) if isinstance(diff, dict) else list(diff)
    return data, rows


def fetch_universe(cache_dir):
    params = {
        "pn": "1", "pz": "100", "po": "1", "np": "1",
        "fltt": "2", "invt": "2", "fid": "f3",
        "fs": "m:0+t:81+s:2048", "fields": "f12,f14,f26",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    page_errors = []
    page_payloads = {}
    def load_page(page):
        cache_path = cache_dir / f"page-{page}.json"
        if cache_path.exists():
            try:
                return json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                cache_path.unlink(missing_ok=True)
        query = dict(params)
        query["pn"] = str(page)
        payload = get_json(BASE_FALLBACKS, query, attempts=12)
        tmp = cache_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_path)
        return payload

    try:
        first_payload = load_page(1)
    except Exception as exc:
        raise RuntimeError(f"BSE universe first page failed: {exc}") from exc
    first_data, first_page = rows_from(first_payload)
    total = int(first_data.get("total") or len(first_page))
    page_size = 100
    pages = max(1, (total + page_size - 1) // page_size)
    page_payloads[1] = first_payload
    all_rows = list(first_page)
    pages_fetched = 1 if first_page else 0

    for page in range(2, pages + 1):
        time.sleep(1.0)
        try:
            payload = load_page(page)
            _, more = rows_from(payload)
            page_payloads[page] = payload
            all_rows.extend(more)
            pages_fetched += 1
            print(json.dumps({"list_page": page, "pages": pages,
                              "rows_received": len(more)}), flush=True)
        except Exception as exc:
            page_errors.append({"page": page, "error": str(exc)})
            print(f"[BSE LIST PAGE ERROR] page={page}: {exc}", flush=True)

    raw_codes = {str(x.get("f12")): x for x in all_rows if x.get("f12")}
    # Strictly retain exchange-coded BSE securities only.
    securities = {code: item for code, item in raw_codes.items()
                  if code.startswith(("4", "8", "9"))}
    report = {
        "filter": params["fs"],
        "reported_total": total,
        "raw_rows_fetched": len(all_rows),
        "raw_unique_rows": len(raw_codes),
        "unique_rows": len(securities),
        "pages_expected": pages,
        "pages_fetched": pages_fetched,
        "missing_pages": sorted(set(range(1, pages + 1)) - set(page_payloads)),
        "page_errors": page_errors,
        # The API total describes all rows returned by the filter, before
        # the additional strict code-prefix check. Do not compare it to the
        # smaller filtered BSE-only universe.
        "list_complete": (not page_errors and pages_fetched == pages
                         and len(all_rows) == total and len(raw_codes) == total),
    }
    return securities, report


def fetch_kline(code, end_date):
    params = {
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
        "klt": "101", "fqt": "0", "secid": "0." + code,
        "beg": "20210101", "end": end_date,
    }
    # Individual securities can be intermittently reset by Eastmoney;\n    # use a longer bounded retry window and keep the per-security checkpoint.\n    payload = get_json(KLINE_FALLBACKS, params, attempts=12)
    data = payload.get("data") or {}
    rows = data.get("klines") or []
    if not rows:
        raise RuntimeError("empty daily K-line response")
    return rows


def load_checkpoint(path, code, requested_end_date):
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        # Older checkpoints had no requested range and may stop at an earlier date.
        # Re-fetch them instead of silently presenting stale bars as current.
        if (payload.get("code") == code
                and payload.get("requested_end_date", "") >= requested_end_date
                and isinstance(payload.get("rows"), list) and payload["rows"]):
            return payload["rows"]
    except Exception:
        pass
    return None


def normalize_kline_row(line, code):
    """Eastmoney may omit f116 market_cap; preserve the row and leave it blank."""
    parts = line.split(",")
    if len(parts) == len(FIELDS) - 2:
        parts.append("")
    if len(parts) != len(FIELDS) - 1:
        raise ValueError(f"unexpected K-line column count: {len(parts)}")
    return [parts[0], code] + parts[1:]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="bse-probe")
    parser.add_argument("--end-date", default="20261209")
    args = parser.parse_args()
    socket.setdefaulttimeout(30)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    checkpoint_dir = out.parent / "bse-checkpoints"
    checkpoint_dir.mkdir(parents=True, exist_ok=True)

    securities, list_report = fetch_universe(out / "bse-list-pages")
    if not securities:
        raise RuntimeError("strict Eastmoney BSE filter returned no securities")

    with open(out / "bse_securities.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["code", "name", "list_date"])
        for code, item in sorted(securities.items()):
            writer.writerow([code, item.get("f14", ""), item.get("f26", "")])

    errors = []
    for index, (code, item) in enumerate(sorted(securities.items()), start=1):
        checkpoint = checkpoint_dir / f"{code}.json"
        cached = load_checkpoint(checkpoint, code, args.end_date)
        if cached is not None:
            if index % 25 == 0:
                print(json.dumps({"processed": index, "total": len(securities),
                                  "checkpointed": True}), flush=True)
            continue
        try:
            klines = fetch_kline(code, args.end_date)
            tmp = checkpoint.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"code": code, "requested_start_date": "20210101",
                                      "requested_end_date": args.end_date, "rows": klines},
                                      ensure_ascii=False), encoding="utf-8")
            tmp.replace(checkpoint)
        except Exception as exc:
            errors.append({"code": code, "name": item.get("f14", ""), "error": str(exc)})
            print(f"[BSE KLINE ERROR] {code}: {exc}", flush=True)
        if index % 10 == 0:
            print(json.dumps({"processed": index, "total": len(securities),
                              "checkpointed": len(list(checkpoint_dir.glob("*.json"))),
                              "errors_this_attempt": len(errors)}), flush=True)
        # Slow down between securities to reduce Eastmoney connection resets/rate limits.
        time.sleep(0.8)

    daily_path = out / "bse_daily.csv.gz"
    daily_rows = success = 0
    successful_codes = set()
    first_date = last_date = None
    with gzip.open(daily_path, "wt", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(FIELDS)
        for code in sorted(securities):
            rows = load_checkpoint(checkpoint_dir / f"{code}.json", code, args.end_date)
            if rows is None:
                continue
            success += 1
            successful_codes.add(code)
            for line in rows:
                parts = line.split(",")
                try:
                    writer.writerow(normalize_kline_row(line, code))
                except ValueError as exc:
                    errors.append({"code": code, "error": str(exc)})
                    continue
                daily_rows += 1
                d = parts[0]
                first_date = min(first_date, d) if first_date else d
                last_date = max(last_date, d) if last_date else d

    failed_codes = sorted(set(securities) - successful_codes)
    for code in failed_codes:
        if not any(x.get("code") == code for x in errors):
            errors.append({"code": code, "name": securities[code].get("f14", ""),
                           "error": "no valid per-security checkpoint"})

    report = {
        "source": "Eastmoney public quote API",
        "universe_filter": list_report,
        "bse_security_count": len(securities),
        "daily_securities_success": success,
        "daily_securities_failed": len(failed_codes),
        "daily_rows": daily_rows,
        "daily_first_date": first_date,
        "daily_last_date": last_date,
        "daily_errors": errors,
        "coverage_complete": (list_report["list_complete"]
                              and success == len(securities) and not failed_codes and not errors),
        "historical_delisted_bse_coverage": False,
        "warning": "This is the current BSE universe only. Historical BSE delisted securities are not yet covered."
    }
    (out / "bse_probe_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if report["coverage_complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
