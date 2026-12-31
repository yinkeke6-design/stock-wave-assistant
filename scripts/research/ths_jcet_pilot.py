#!/usr/bin/env python3
"""Small, auditable THS API pilot for JCET (600584.SH).

This is a bounded sampling run, not a full historical backfill. It never prints
credentials or raw response bodies. Raw announcement detail is not archived
here; only response metadata and structured fields are summarized.
"""
from __future__ import annotations
import json, os, sys, time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://fuyao.aicubes.cn"
CODE = "600584.SH"
TARGET_YEARS = [2013, 2014, 2018, 2020, 2023, 2026]
MAX_PAGES = int(os.getenv("THS_MAX_NOTICE_PAGES", "300"))
DETAILS_PER_YEAR = 2
TOKEN = os.environ.get("HITHINK_FINANCE_API_KEY", "").strip()
if not TOKEN:
    raise SystemExit("Missing HITHINK_FINANCE_API_KEY secret; value is never printed.")

def call(path: str, params: dict) -> dict:
    url = BASE + path + "?" + urlencode(params)
    req = Request(url, headers={"X-api-key": TOKEN, "Accept": "application/json", "User-Agent": "LongXing-Research-Pilot/1.0"})
    try:
        with urlopen(req, timeout=35) as resp:
            status = resp.status
            payload = json.loads(resp.read().decode("utf-8"))
    except HTTPError as e:
        return {"_http_status": e.code, "_transport_error": "http_error"}
    except (URLError, TimeoutError, OSError, ValueError):
        return {"_http_status": None, "_transport_error": "network_or_decode_error"}
    payload["_http_status"] = status
    return payload

def safe_call(path: str, params: dict) -> dict:
    result = call(path, params)
    return result

def main() -> None:
    now = datetime.now(timezone.utc)
    report = {
        "schema_version": "ths-jcet-pilot-v1",
        "security": {"thscode": CODE, "name": "长电科技"},
        "run_at_utc": now.isoformat(),
        "source": "同花顺 Financial-API REST",
        "status": "RUNNING",
        "limits": {"max_notice_pages": MAX_PAGES, "details_per_year": DETAILS_PER_YEAR},
        "announcement": {"pages": 0, "records_seen": 0, "years_seen": {}, "samples": [], "empty_page_reached": False, "reached_2013": False, "errors": []},
        "detail": {"attempted": 0, "success": 0, "failures": []},
        "historical_daily": {},
        "financials": {},
        "checks": [],
        "disclaimer": "P0 stratified API coverage probe only; not a complete archive and not strategy validation."
    }
    # Walk the opaque cursor exactly as returned. Do not cast ctime/time to float.
    cursor = "0"
    selected = {y: [] for y in TARGET_YEARS}
    seen_seq = set()
    for page in range(MAX_PAGES):
        payload = safe_call("/api/news/notice/list", {"thscode": CODE, "ctime": cursor, "limit": 100, "classify": "all"})
        report["announcement"]["pages"] += 1
        if payload.get("_transport_error") or payload.get("_http_status") != 200 or payload.get("code") != 0:
            report["announcement"]["errors"].append({"page": page + 1, "http_status": payload.get("_http_status"), "code": payload.get("code"), "message": str(payload.get("message", payload.get("_transport_error", "")))[:160]})
            break
        data = payload.get("data") or {}
        items = data.get("items") or []
        if not items:
            report["announcement"]["empty_page_reached"] = True
            break
        report["announcement"]["records_seen"] += len(items)
        page_dates = []
        for item in items:
            date = str(item.get("date") or "")
            year = int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None
            if year:
                page_dates.append(year)
                report["announcement"]["years_seen"][str(year)] = report["announcement"]["years_seen"].get(str(year), 0) + 1
                if year in selected and len(selected[year]) < DETAILS_PER_YEAR:
                    seq = str(item.get("seq") or "")
                    if seq and seq not in seen_seq:
                        selected[year].append({"seq": seq, "date": date, "title": str(item.get("title") or "")[:300], "pc_url": item.get("pc_url")})
                        seen_seq.add(seq)
        if page_dates and min(page_dates) <= 2013:
            report["announcement"]["reached_2013"] = True
            break
        next_cursor = data.get("next_ctime")
        if not next_cursor or str(next_cursor) == cursor:
            report["announcement"]["errors"].append({"page": page + 1, "error": "cursor_missing_or_not_advancing"})
            break
        cursor = str(next_cursor)
        time.sleep(0.35)
    report["announcement"]["samples"] = [
        {"year": year, "sample_count": len(rows), "items": rows}
        for year, rows in selected.items()
    ]

    # Fetch structured detail for up to two records per sampled year.
    for year, rows in selected.items():
        for row in rows:
            detail = safe_call("/api/news/notice/detail", {"seq": row["seq"]})
            report["detail"]["attempted"] += 1
            if detail.get("_http_status") == 200 and detail.get("code") == 0 and isinstance(detail.get("data"), dict):
                d = detail["data"]
                row["detail"] = {
                    "success": True, "seq_matches": str(d.get("seq")) == row["seq"],
                    "title": str(d.get("title") or "")[:300],
                    "report_period": d.get("report_period"),
                    "summary_present": bool(d.get("summary")),
                    "summary_item_count": len((d.get("summary") or {}).get("items") or []) if isinstance(d.get("summary"), dict) else 0,
                    "monthly_interpretation_present": bool(d.get("monthly_report_interpretation"))
                }
                report["detail"]["success"] += 1
            else:
                row["detail"] = {"success": False, "http_status": detail.get("_http_status"), "code": detail.get("code"), "message": str(detail.get("message", detail.get("_transport_error", "")))[:160]}
                report["detail"]["failures"].append({"year": year, "seq": row["seq"], **row["detail"]})
            time.sleep(0.25)

    # Historical daily K-line, two non-overlapping windows to respect <=10-year cap.
    def ms(date: str) -> int:
        return int(datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone(timedelta(hours=8))).timestamp() * 1000)
    windows = [("2013-01-01", "2022-12-31"), ("2023-01-01", now.strftime("%Y-%m-%d"))]
    for start, end in windows:
        key = start[:4] + "_" + end[:4]
        payload = safe_call("/api/a-share/prices/historical", {
            "thscode": CODE, "interval": "1d", "start": ms(start), "end": ms(end), "adjust": "none"
        })
        if payload.get("_http_status") == 200 and payload.get("code") == 0:
            bars = (payload.get("data") or {}).get("item") or []
            dates = [x.get("date_ms") for x in bars if isinstance(x, dict) and x.get("date_ms") is not None]
            report["historical_daily"][key] = {
                "success": True, "bar_count": len(bars),
                "first_bar_utc": datetime.fromtimestamp(min(dates)/1000, timezone.utc).isoformat() if dates else None,
                "last_bar_utc": datetime.fromtimestamp(max(dates)/1000, timezone.utc).isoformat() if dates else None,
                "adjust": "none"
            }
        else:
            report["historical_daily"][key] = {"success": False, "http_status": payload.get("_http_status"), "code": payload.get("code"), "message": str(payload.get("message", payload.get("_transport_error", "")))[:160]}
        time.sleep(0.4)

    # Recent 20 annual + quarterly statements; API output includes report period.
    for period in ("annual", "quarterly"):
        payload = safe_call("/api/a-share/financials/income-statements", {"thscode": CODE, "period": period, "limit": 20})
        if payload.get("_http_status") == 200 and payload.get("code") == 0:
            rows = (payload.get("data") or {}).get("item") or []
            report["financials"][period] = {
                "success": True, "record_count": len(rows),
                "periods": [{"fiscal_year": x.get("fiscal_year"), "fiscal_period": x.get("fiscal_period"), "report_date_ms": x.get("report_date_ms"), "operating_income_present": x.get("operating_income") is not None, "parent_net_profit_present": x.get("parent_holder_net_profit") is not None} for x in rows]
            }
        else:
            report["financials"][period] = {"success": False, "http_status": payload.get("_http_status"), "code": payload.get("code"), "message": str(payload.get("message", payload.get("_transport_error", "")))[:160]}
        time.sleep(0.4)

    checks = [
        ("announcement_api", report["announcement"]["pages"] > 0 and not report["announcement"]["errors"]),
        ("announcement_2013_reached", report["announcement"]["reached_2013"]),
        ("detail_api", report["detail"]["attempted"] > 0 and report["detail"]["success"] > 0),
        ("historical_daily_api", any(x.get("success") for x in report["historical_daily"].values())),
        ("financial_api", any(x.get("success") for x in report["financials"].values()))
    ]
    report["checks"] = [{"name": name, "passed": bool(ok)} for name, ok in checks]
    report["status"] = "SAMPLE_OK" if all(ok for _, ok in checks) else "PARTIAL_OR_BLOCKED"
    report["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    out = Path("artifacts/ths-jcet-pilot")
    out.mkdir(parents=True, exist_ok=True)
    (out / "600584-pilot-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "status": report["status"], "notice_pages": report["announcement"]["pages"],
        "notice_records_seen": report["announcement"]["records_seen"],
        "notice_reached_2013": report["announcement"]["reached_2013"],
        "detail_success": report["detail"]["success"], "detail_attempted": report["detail"]["attempted"],
        "historical_daily": report["historical_daily"], "financials": report["financials"],
        "checks": report["checks"]
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if report["status"] != "SAMPLE_OK":
        sys.exit(2)

if __name__ == "__main__":
    main()
