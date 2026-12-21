#!/usr/bin/env python3
"""Read-only targeted collector for the official Hithink Finance REST API.

Reads HITHINK_FINANCE_API_KEY only from the environment. Never writes credentials.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://fuyao.aicubes.cn"
SHANGHAI = timezone(timedelta(hours=8))


class ApiError(RuntimeError):
    pass


class Client:
    def __init__(self, key: str):
        self.key = key

    def get(self, path: str, params: dict | None = None) -> dict:
        query = urlencode(params or {})
        url = f"{BASE}{path}" + (f"?{query}" if query else "")
        req = Request(url, headers={"X-api-key": self.key, "Accept": "application/json"})
        last = None
        for attempt in range(5):
            try:
                with urlopen(req, timeout=45) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if not isinstance(payload, dict) or payload.get("code") != 0:
                    code = payload.get("code") if isinstance(payload, dict) else "invalid"
                    message = payload.get("message", "invalid response") if isinstance(payload, dict) else "invalid response"
                    raise ApiError(f"{path}: business code={code}; message={message}")
                return payload
            except HTTPError as exc:
                detail = exc.read(1200).decode("utf-8", "replace")
                last = ApiError(f"{path}: HTTP {exc.code}: {detail}")
                if exc.code not in (429, 500, 502, 503, 504):
                    raise last
                retry_after = exc.headers.get("Retry-After")
                delay = min(int(retry_after), 90) if retry_after and retry_after.isdigit() else min(3 * (2 ** attempt), 45)
            except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = ApiError(f"{path}: network/JSON error: {type(exc).__name__}")
                delay = min(3 * (2 ** attempt), 45)
            except ApiError:
                raise
            if attempt < 4:
                print(f"[RETRY] {path} attempt={attempt + 1}; wait={delay}s", flush=True)
                time.sleep(delay)
        raise last or ApiError(f"{path}: request failed")


def write_json(out: Path, name: str, payload: dict) -> None:
    target = out / f"{name}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=SHANGHAI).timestamp() * 1000)


def date_chunks(start: date, end: date):
    cursor = start
    while cursor <= end:
        stop = min(end, cursor + timedelta(days=3652))
        yield cursor, stop
        cursor = stop + timedelta(days=1)


def quarter_reports(end_day: date, count: int = 8) -> list[str]:
    year, month = end_day.year, end_day.month
    q = 3 if month >= 10 else 2 if month >= 7 else 1 if month >= 4 else 4
    if month < 4:
        year -= 1
    result = []
    for _ in range(count):
        result.append(f"{year}-{q}")
        q -= 1
        if q == 0:
            q, year = 4, year - 1
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="600584.SH")
    parser.add_argument("--history-start", default="2013-01-01")
    parser.add_argument("--output", default="ths-output")
    args = parser.parse_args()
    key = os.environ.get("HITHINK_FINANCE_API_KEY", "").strip()
    if not key:
        raise SystemExit("Missing HITHINK_FINANCE_API_KEY Actions secret.")
    symbol = args.symbol.strip().upper()
    if len(symbol) != 9 or not symbol[:6].isdigit() or not symbol.endswith((".SH", ".SZ", ".BJ")):
        raise SystemExit("--symbol must be a full thscode such as 600584.SH")
    start = date.fromisoformat(args.history_start)
    end = date.today()
    if start > end:
        raise SystemExit("--history-start cannot be in the future")

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    client = Client(key)
    summary = {
        "provider": "Hithink Finance official REST API",
        "symbol": symbol,
        "history_start": start.isoformat(),
        "history_end": end.isoformat(),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "datasets": {},
        "warnings": [
            "This is a targeted API probe, not a full-market historical dataset.",
            "report_date_ms is a disclosure-date field, but does not by itself prove historical point-in-time revisions are preserved.",
            "Historical K-line windows are limited to 10 years; raw prices and corporate-action events are retained separately.",
            "The ticker directory is a current snapshot, not a historical constituent universe.",
            "Historical price-limit/ST/board status and delisted-security completeness require separate audits."
        ]
    }

    def capture(name: str, path: str, params: dict | None = None, required: bool = True) -> dict | None:
        try:
            payload = client.get(path, params)
            write_json(out, name, payload)
            data = payload.get("data") or {}
            count = len(data.get("item", [])) if isinstance(data, dict) and isinstance(data.get("item"), list) else None
            summary["datasets"][name] = {
                "ok": True, "api_path": path, "business_code": payload.get("code"),
                "request_id": payload.get("request_id"), "item_count": count
            }
            print(f"[OK] {name}: item_count={count}", flush=True)
            time.sleep(0.35)
            return payload
        except Exception as exc:
            summary["datasets"][name] = {
                "ok": False, "api_path": path,
                "error": f"{type(exc).__name__}: {exc}", "required": required
            }
            print(f"[{'FAIL' if required else 'WARN'}] {name}: {type(exc).__name__}: {exc}", flush=True)
            if required:
                raise
            return None

    try:
        # Current security master, paged until a short page.
        all_tickers, offset, limit = [], 0, 10000
        while True:
            page = capture(f"ticker_page_{offset}", "/api/meta/tickers/list",
                           {"asset_type": "a-share", "limit": limit, "offset": offset})
            items = (page.get("data") or {}).get("item") or []
            all_tickers.extend(items)
            if len(items) < limit:
                break
            offset += limit
        write_json(out, "a_share_tickers_all_pages", {"code": 0, "data": {"item": all_tickers}})
        summary["datasets"]["a_share_tickers_all_pages"] = {
            "ok": True, "item_count": len(all_tickers),
            "note": "Current security master snapshot; not a historical constituent universe."
        }

        capture("target_snapshot", "/api/a-share/prices/snapshot", {"thscodes": symbol})
        for idx, (lo, hi) in enumerate(date_chunks(start, end), 1):
            capture(f"daily_raw_{idx:02d}", "/api/a-share/prices/historical", {
                "thscode": symbol, "interval": "1d", "start": ms(lo), "end": ms(hi), "adjust": "none"
            })
        capture("corporate_action_events", "/api/a-share/corporate-actions/adjustment-factors",
                {"thscode": symbol, "from": start.isoformat(), "to": end.isoformat()})

        for name, path in (
            ("income_statements_quarterly", "/api/a-share/financials/income-statements"),
            ("balance_sheets_quarterly", "/api/a-share/financials/balance-sheets"),
            ("cash_flow_statements_quarterly", "/api/a-share/financials/cash-flow-statements"),
        ):
            capture(name, path, {"thscode": symbol, "period": "quarterly", "limit": 20})

        # Indicator reports are optional: a provider may not have every recent quarter loaded.
        for report in quarter_reports(end, 8):
            capture(f"financial_indicators_{report}", "/api/a-share/financials/indicators",
                    {"thscode": symbol, "report": report}, required=False)

        capture("valuation_snapshot", "/api/a-share/valuations/snapshot", {"thscodes": symbol}, required=False)
        capture("trading_calendar_recent_year", "/api/a-share/calendar/trading-days", required=False)
        for tag in ("industry", "cn_concept"):
            capture(f"ths_index_catalog_{tag}", "/api/a-share-index/catalog/ths-index-list",
                    {"tag": tag}, required=False)
        capture("dragon_tiger_latest_available", "/api/a-share/special-data/dragon-tiger-list",
                required=False)

        # Full announcement index for this company. Preserve opaque cursor strings exactly.
        notice_items, cursor, seen_cursors = [], "0", set()
        for page_no in range(1, 101):
            if cursor in seen_cursors:
                summary["datasets"]["company_notices"]["pagination_warning"] = "Repeated cursor; stopped to prevent a loop."
                break
            seen_cursors.add(cursor)
            page = capture(f"company_notice_page_{page_no:03d}", "/api/news/notice/list",
                           {"thscode": symbol, "ctime": cursor, "limit": 100, "classify": "all"},
                           required=False)
            if page is None:
                break
            data = page.get("data") or {}
            items = data.get("items") or []
            notice_items.extend(items)
            next_cursor = data.get("next_ctime")
            if not items or not next_cursor:
                break
            cursor = str(next_cursor)
        write_json(out, "company_notices_all_pages", {"code": 0, "data": {"items": notice_items}})
        summary["datasets"]["company_notices"] = {
            "ok": bool(notice_items), "api_path": "/api/news/notice/list",
            "item_count": len(notice_items),
            "note": "Announcement index only; detail/interpretation is fetched selectively by seq."
        }

        capture("company_news_timeline_first_page", "/api/news/stock/timeline-list",
                {"thscode": symbol, "offset": "first", "size": 100}, required=False)
        capture("a_share_news_flash_first_page", "/api/news/flash/list",
                {"tag_id": 21103, "seq": "0"}, required=False)

    except Exception as exc:
        summary["fatal_error"] = f"{type(exc).__name__}: {exc}"
        write_json(out, "integration_summary", summary)
        print(f"[FAIL] {summary['fatal_error']}", file=sys.stderr, flush=True)
        return 1

    summary["required_datasets_passed"] = all(
        item.get("ok") for item in summary["datasets"].values() if item.get("required", True)
    )
    summary["optional_dataset_failures"] = [
        name for name, item in summary["datasets"].items()
        if item.get("required") is False and not item.get("ok")
    ]
    write_json(out, "integration_summary", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
