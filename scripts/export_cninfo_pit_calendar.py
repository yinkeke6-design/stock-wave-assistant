#!/usr/bin/env python3
"""Export BaoStock's complete shared mainland calendar to the CNINFO PIT CSV schema.

Important: BaoStock query_trade_dates is treated as a shared mainland-calendar
proxy, NOT as two independently verified official SSE/SZSE calendars. The
provenance label says so explicitly; replace with exchange-specific sources
when available.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from scripts.mainwave.trading_calendar import query_baostock_trade_calendar


def export_calendar(start_date: str, end_date: str, output_csv: str | Path,
                    source_url: str, query: Callable = query_baostock_trade_calendar) -> dict:
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date precedes start_date")
    if not source_url.startswith(("https://", "http://")):
        raise ValueError("source_url must be an explicit http(s) provenance URL")
    result = query(start.isoformat(), end.isoformat())
    if result.get("status") != "AVAILABLE" or result.get("coverage_complete") is not True:
        raise RuntimeError(f"BaoStock calendar unavailable or incomplete: {result}")
    sessions = set(result.get("trading_sessions") or [])
    if not sessions:
        raise RuntimeError("BaoStock calendar returned no trading sessions")
    expected_days = (end - start).days + 1
    rows = []
    cursor = start
    while cursor <= end:
        day = cursor.isoformat()
        flag = "1" if day in sessions else "0"
        for exchange in ("SSE", "SZSE"):
            rows.append({
                "exchange": exchange,
                "calendar_date": day,
                "is_trading_day": flag,
                "source": "BaoStock query_trade_dates; shared mainland calendar proxy; NOT exchange-specific official schedule",
                "source_url": source_url,
            })
        cursor += timedelta(days=1)
    target = Path(output_csv)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "exchange", "calendar_date", "is_trading_day", "source", "source_url"
        ])
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "status": "COMPLETE_VENDOR_SHARED_CALENDAR_PROXY",
        "source": "BaoStock query_trade_dates",
        "exchange_specific_official_calendar": False,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "calendar_days": expected_days,
        "trading_sessions": len(sessions),
        "rows_written": len(rows),
        "output": str(target),
        "limitation": "SSE/SZSE rows repeat one shared BaoStock calendar; not independent exchange verification.",
    }
    print(summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--source-url", required=True,
                        help="Explicit provenance URL for the BaoStock calendar documentation/source")
    parser.add_argument("--output", default="output/cninfo-pit-calendar-proxy.csv")
    args = parser.parse_args()
    export_calendar(args.start, args.end, args.output, args.source_url)


if __name__ == "__main__":
    main()
