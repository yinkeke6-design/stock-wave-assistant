"""Authoritative BaoStock exchange trading calendar with strict completeness checks."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def normalize_trade_calendar_rows(rows: Iterable[Dict[str, Any]], start_date: str, end_date: str) -> Dict[str, Any]:
    """Require one valid BaoStock row for every calendar date; never infer weekdays."""
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ValueError("end_date precedes start_date")
    by_date: Dict[str, int] = {}
    invalid = duplicates = 0
    for row in rows:
        raw_date = str(row.get("calendar_date") or row.get("CALENDAR_DATE") or "")[:10]
        raw_flag = row.get("is_trading_day", row.get("IS_TRADING_DAY"))
        try:
            parsed = date.fromisoformat(raw_date)
            flag = int(str(raw_flag).strip())
        except (TypeError, ValueError):
            invalid += 1
            continue
        if flag not in (0, 1) or parsed < start or parsed > end:
            invalid += 1
            continue
        if raw_date in by_date:
            duplicates += 1
            continue
        by_date[raw_date] = flag
    expected = (end - start).days + 1
    missing = []
    cursor = start
    while cursor <= end:
        if cursor.isoformat() not in by_date:
            missing.append(cursor.isoformat())
        cursor += timedelta(days=1)
    sessions = sorted(k for k, v in by_date.items() if v == 1)
    complete = len(by_date) == expected and not missing and invalid == 0 and duplicates == 0
    return {
        "status": "AVAILABLE" if complete and sessions else "PARTIAL",
        "source": "BaoStock query_trade_dates",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "calendar_days_expected": expected,
        "calendar_days_received": len(by_date),
        "trading_sessions": sessions if complete else [],
        "trading_session_count": len(sessions) if complete else None,
        "missing_dates_sample": missing[:10],
        "invalid_rows": invalid,
        "duplicate_dates": duplicates,
        "coverage_complete": complete,
    }


def query_baostock_trade_calendar(start_date: str, end_date: str) -> Dict[str, Any]:
    """Fetch BaoStock's exchange calendar; any source/coverage error stays unavailable."""
    try:
        import baostock as bs
    except Exception as exc:
        return {"status": "NOT_AVAILABLE", "source": "BaoStock query_trade_dates", "error": f"import_error: {exc}"}
    logged_in = False
    try:
        login = bs.login()
        if getattr(login, "error_code", "0") != "0":
            return {"status": "NOT_AVAILABLE", "source": "BaoStock query_trade_dates", "error": getattr(login, "error_msg", "login_failed")}
        logged_in = True
        rs = bs.query_trade_dates(start_date=start_date, end_date=end_date)
        if getattr(rs, "error_code", "0") != "0":
            return {"status": "NOT_AVAILABLE", "source": "BaoStock query_trade_dates", "error": getattr(rs, "error_msg", "query_failed")}
        rows = []
        while rs.next():
            values = rs.get_row_data()
            rows.append({"calendar_date": values[0], "is_trading_day": values[1]})
        return normalize_trade_calendar_rows(rows, start_date, end_date)
    except Exception as exc:
        return {"status": "NOT_AVAILABLE", "source": "BaoStock query_trade_dates", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if logged_in:
            try:
                bs.logout()
            except Exception:
                pass


def load_trade_calendar_window(asof_date: str, cache_dir: Optional[Path] = None, calendar_days: int = 730) -> Dict[str, Any]:
    """Load 730 calendar days ending before as-of; same-day LHB is excluded by PIT policy."""
    asof = date.fromisoformat(asof_date)
    end = asof - timedelta(days=1)
    start = end - timedelta(days=calendar_days - 1)
    directory = cache_dir or Path("/tmp/mainwave-cache")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"baostock-trading-calendar-{start.isoformat()}-{end.isoformat()}.json"
    result = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("status") == "AVAILABLE" and cached.get("coverage_complete"):
                result = cached
        except Exception:
            result = None
    if result is None:
        result = query_baostock_trade_calendar(start.isoformat(), end.isoformat())
        if result.get("status") == "AVAILABLE":
            path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if result.get("status") != "AVAILABLE":
        return {**result, "sessions_before_asof": [], "calendar_window_status": result.get("status", "NOT_AVAILABLE")}
    sessions = result["trading_sessions"]
    return {
        **result,
        "sessions_before_asof": sessions,
        "calendar_window_status": "AVAILABLE",
        "last_session_before_asof": sessions[-1] if sessions else None,
    }


def summarize_lhb_trading_session_windows(rows: List[Dict[str, Any]], sessions: List[str]) -> Dict[str, Any]:
    """Count raw LHB rows in the last 20/60/120/180 verified sessions; never aggregate rows."""
    if not sessions:
        return {"status": "NOT_AVAILABLE", "reason": "NO_VERIFIED_TRADING_CALENDAR"}
    result: Dict[str, Any] = {
        "status": "AVAILABLE",
        "calendar_source": "BaoStock query_trade_dates",
        "calendar_session_count": len(sessions),
        "same_day_excluded": True,
    }
    for count in (20, 60, 120, 180):
        if len(sessions) < count:
            result[f"raw_record_count_last_{count}_trading_sessions"] = None
            result[f"window_start_{count}_trading_sessions"] = None
            result[f"window_status_{count}_trading_sessions"] = "INSUFFICIENT_CALENDAR_HISTORY"
            continue
        window = set(sessions[-count:])
        result[f"raw_record_count_last_{count}_trading_sessions"] = sum(
            1 for row in rows if str(row.get("trade_date") or "")[:10] in window
        )
        result[f"window_start_{count}_trading_sessions"] = sessions[-count]
        result[f"window_status_{count}_trading_sessions"] = "AVAILABLE"
    return result
