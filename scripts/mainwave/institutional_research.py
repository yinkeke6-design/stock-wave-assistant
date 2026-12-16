"""Point-in-time institutional research / investor-relations activity data.

Eastmoney's structured RPT_ORG_SURVEY feed is used as a discovery/index source.
The returned records retain source row grain; this module does not invent activity
counts by summing institution rows. NOTICE_DATE is the public availability date.
"""
from __future__ import annotations

import hashlib
import json
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .data_standard import code_to_digits, norm_code, parse_date, http_request_cached
from .trading_calendar import load_trade_calendar_window


REPORT_NAME = "RPT_ORG_SURVEY"
DEFAULT_LOOKBACK_DAYS = 730
DEFAULT_PAGE_SIZE = 100
DEFAULT_MAX_PAGES = 20


def normalize_institutional_research_rows(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Normalize raw provider rows while enforcing public-disclosure PIT."""
    accepted: List[Dict[str, Any]] = []
    future_notice_blocked = 0
    missing_notice_blocked = 0
    missing_activity_date = 0
    future_activity_date_blocked = 0
    for row in rows:
        notice = parse_date(row.get("NOTICE_DATE") or row.get("NOTICE_DATE_STR") or row.get("ANNOUNCE_DATE"))
        if not notice:
            missing_notice_blocked += 1
            continue
        if notice > asof:
            future_notice_blocked += 1
            continue
        activity = parse_date(
            row.get("RECEIVE_DATE") or row.get("SURVEY_DATE") or row.get("ACTIVITY_DATE")
        )
        if not activity:
            missing_activity_date += 1
        elif activity > asof:
            future_activity_date_blocked += 1
            continue
        institution = str(
            row.get("ORG_NAME") or row.get("ORG_NAME_ABBR") or row.get("INSTITUTION_NAME") or ""
        ).strip()
        org_type = str(row.get("ORG_TYPE") or row.get("ORG_TYPE_NAME") or row.get("INSTITUTION_TYPE") or "").strip()
        content = str(row.get("CONTENT") or row.get("RESEARCH_CONTENT") or row.get("RECEIVE_CONTENT") or "").strip()
        activity_key_fields = (
            str(row.get("ACTIVITY_ID") or row.get("RESEARCH_ID") or "").strip(),
            activity.isoformat() if activity else "",
            notice.isoformat(),
            str(row.get("RECEPTION_WAY") or row.get("RECEIVE_WAY") or "").strip(),
            hashlib.sha256(content.encode("utf-8")).hexdigest()[:16] if content else "",
        )
        accepted.append({
            "activity_date": activity.isoformat() if activity else None,
            "publish_date": notice.isoformat(),
            "institution_name": institution or None,
            "institution_type": org_type or None,
            "activity_id": activity_key_fields[0] or None,
            "provisional_activity_key": "|".join(activity_key_fields[1:]),
            "content": content or None,
            "source_id": REPORT_NAME,
            "info_code": row.get("INFO_CODE"),
            "source_url": (
                row.get("URL") or row.get("INFO_URL") or row.get("ANNOUNCEMENT_URL")
                or (
                    f"https://static.cninfo.com.cn/finalpage/{notice.isoformat()}/{row.get('INFO_CODE')}.PDF"
                    if row.get("INFO_CODE") else None
                )
            ),
        })

    accepted.sort(key=lambda x: (x["publish_date"], x["activity_date"] or ""), reverse=True)
    institutions = sorted({r["institution_name"] for r in accepted if r["institution_name"]})
    activity_dates = sorted({r["activity_date"] for r in accepted if r["activity_date"]}, reverse=True)
    publish_dates = sorted({r["publish_date"] for r in accepted}, reverse=True)
    activity_keys = {
        r["activity_id"] or r["provisional_activity_key"]
        for r in accepted
        if r["activity_id"] or r["provisional_activity_key"].strip("|")
    }
    return {
        "status": "AVAILABLE" if accepted or not rows else "NOT_AVAILABLE",
        "raw_rows_scanned": len(rows),
        "pit_rows_accepted": len(accepted),
        "future_notice_blocked": future_notice_blocked,
        "missing_notice_blocked": missing_notice_blocked,
        "missing_activity_date": missing_activity_date,
        "future_activity_date_blocked": future_activity_date_blocked,
        "distinct_institution_count": len(institutions),
        "distinct_activity_date_count": len(activity_dates),
        "distinct_publish_date_count": len(publish_dates),
        "provisional_activity_group_count": len(activity_keys),
        "activity_grouping_confidence": "PROVISIONAL_PROVIDER_ROW_GRAIN_NOT_YET_VERIFIED",
        "institutions": institutions,
        "activity_dates": activity_dates,
        "latest_publish_date": publish_dates[0] if publish_dates else None,
        "records": accepted,
        "pit_rule": "NOTICE_DATE <= asof_date; unpublished activity is never backfilled to activity_date",
    }


def summarize_institutional_research_sessions(records: List[Dict[str, Any]], sessions_before_asof: List[str]) -> Dict[str, Any]:
    """Count unique research dates and institutions over verified exchange sessions."""
    sessions = sorted({str(x)[:10] for x in sessions_before_asof})
    if not sessions:
        return {"status": "NOT_AVAILABLE", "reason": "NO_VERIFIED_TRADING_SESSIONS"}
    out: Dict[str, Any] = {"status": "AVAILABLE", "window_type": "EXCHANGE_TRADING_SESSIONS"}
    for n in (20, 60, 120):
        if len(sessions) < n:
            out[f"last_{n}_sessions"] = None
            continue
        window_start = sessions[-n]
        window_end = sessions[-1]
        # Research visits can occur on weekends/holidays; the N-session window is
        # the calendar interval bounded by its first and last actual exchange sessions.
        selected = [
            r for r in records
            if r.get("activity_date")
            and window_start <= r["activity_date"] <= window_end
        ]
        out[f"last_{n}_sessions"] = {
            "distinct_activity_dates": len({r["activity_date"] for r in selected if r.get("activity_date")}),
            "distinct_institutions": len({r["institution_name"] for r in selected if r.get("institution_name")}),
            "provider_rows": len(selected),
        }
    return out

def query_institutional_research(
    code: str,
    asof_date: str,
    *,
    cache_dir: Optional[Path] = None,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> Dict[str, Any]:
    """Fetch a bounded PIT window from Eastmoney's structured institutional survey feed."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        raise ValueError(f"Invalid code={code} or asof_date={asof_date}")
    if lookback_days <= 0 or page_size <= 0 or max_pages <= 0:
        raise ValueError("lookback_days, page_size and max_pages must be positive")

    cutoff = asof - timedelta(days=lookback_days)
    digits = code_to_digits(normed)
    filt = urllib.parse.quote(
        f'(SECURITY_CODE="{digits}")(NOTICE_DATE>=\'{cutoff.isoformat()}\')(NOTICE_DATE<=\'{asof.isoformat()}\')'
    )
    rows: List[Dict[str, Any]] = []
    pages_fetched = 0
    pagination_complete = False
    fetch_error = None
    reported_pages = None
    for page in range(1, max_pages + 1):
        url = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            f"?reportName={REPORT_NAME}&columns=ALL&filter={filt}"
            f"&sortColumns=NOTICE_DATE&sortTypes=-1&pageNumber={page}&pageSize={page_size}"
        )
        body, meta = http_request_cached(url, cache_dir=cache_dir)
        if not body or meta.get("status") != 200:
            fetch_error = meta.get("error") or f"http_status_{meta.get('status')}"
            break
        try:
            result = (json.loads(body).get("result") or {})
        except Exception:
            fetch_error = "invalid_json"
            break
        if not isinstance(result, dict) or "data" not in result:
            fetch_error = "unexpected_provider_response_schema"
            break
        page_rows = result.get("data") or []
        reported_pages = int(result.get("pages") or 0) or reported_pages
        if not page_rows:
            pagination_complete = True
            break
        rows.extend(page_rows)
        pages_fetched += 1
        dates = [parse_date(r.get("NOTICE_DATE")) for r in page_rows]
        valid_dates = [d for d in dates if d]
        if valid_dates and min(valid_dates) < cutoff:
            pagination_complete = True
            break
        if reported_pages and page >= reported_pages:
            pagination_complete = True
            break
        if len(page_rows) < page_size:
            pagination_complete = True
            break

    summary = normalize_institutional_research_rows(rows, asof)
    calendar = load_trade_calendar_window(asof.isoformat(), cache_dir=cache_dir)
    if calendar.get("calendar_window_status") == "AVAILABLE":
        summary["trading_session_windows"] = summarize_institutional_research_sessions(
            summary.get("records") or [], calendar.get("sessions_before_asof") or []
        )
    else:
        summary["trading_session_windows"] = {
            "status": "NOT_AVAILABLE",
            "reason": calendar.get("error") or calendar.get("calendar_window_status"),
        }
    summary["trading_calendar_audit"] = {
        key: calendar.get(key) for key in (
            "source", "status", "start_date", "end_date", "calendar_days_expected",
            "calendar_days_received", "trading_session_count", "coverage_complete", "error"
        )
    }
    if not rows and pagination_complete:
        summary["status"] = "AVAILABLE"
    elif not pagination_complete:
        summary["status"] = "PARTIAL" if rows else "NOT_AVAILABLE"
    # Do not expose apparently valid activity counts when the provider page set
    # is truncated or the exchange calendar is incomplete.
    if not pagination_complete:
        summary["trading_session_windows"] = {
            "status": "NOT_AVAILABLE",
            "reason": "PROVIDER_PAGINATION_INCOMPLETE",
        }
    elif calendar.get("calendar_window_status") != "AVAILABLE":
        summary["trading_session_windows"] = {
            "status": "NOT_AVAILABLE",
            "reason": "TRADING_CALENDAR_INCOMPLETE",
        }
    summary.update({
        "provider": "Eastmoney Data Center RPT_ORG_SURVEY",
        "provider_role": "STRUCTURED_DISCOVERY_FEED_OFFICIAL_ANNOUNCEMENT_CROSSCHECK_REQUIRED",
        "code": normed,
        "asof_date": asof.isoformat(),
        "lookback_calendar_days": lookback_days,
        "cutoff_publish_date": cutoff.isoformat(),
        "pages_fetched": pages_fetched,
        "reported_pages": reported_pages,
        "pagination_complete": pagination_complete,
        "page_cap_reached": pages_fetched >= max_pages and not pagination_complete,
        "fetch_error": fetch_error,
        "source_url": "https://www.cninfo.com.cn/",
        "official_source_note": "Use the linked CNINFO issuer disclosure as primary evidence when available; provider records are not treated as official until cross-checked.",
    })
    return summary
