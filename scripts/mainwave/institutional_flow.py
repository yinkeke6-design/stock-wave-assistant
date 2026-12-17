"""Real institutional holdings & Dragon-Tiger List (LHB) connector with strict PIT filtering."""

from __future__ import annotations

import json
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .data_standard import code_to_digits, code_to_em_secucode, http_request_cached, norm_code, parse_date, safe_float
from .trading_calendar import load_trade_calendar_window, summarize_lhb_trading_session_windows

INSTITUTIONAL_HOLDER_TYPES = (
    "证券投资基金",
    "全国社保基金",
    "社保基金",
    "保险",
    "QFII",
    "券商",
    "信托",
    "基金",
    "私募",
)

FORBIDDEN_FORWARD_PREFIXES = ("D1_", "D2_", "D3_", "D5_", "D10_", "D20_", "D30_")


def _is_institutional(holder_type: str, holder_name: str) -> bool:
    ht = str(holder_type or "")
    hn = str(holder_name or "")
    if any(k in ht for k in INSTITUTIONAL_HOLDER_TYPES):
        return True
    if any(k in hn for k in ("证券投资基金", "社保基金", "保险股份有限公司", "养老保险", "QFII")):
        return True
    return False


def filter_freeholders_pit(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Pure PIT filter for RPT_F10_EH_FREEHOLDERS (strict END_DATE <= asof AND NOTICE_DATE <= asof)."""
    freeholders_pit: List[Dict[str, Any]] = []
    future_notice_blocked = 0
    future_end_blocked = 0
    missing_notice_blocked = 0

    for r in rows:
        ed = parse_date(r.get("END_DATE"))
        nd = parse_date(r.get("NOTICE_DATE"))
        if not nd:
            missing_notice_blocked += 1
            continue
        if nd > asof:
            future_notice_blocked += 1
            continue
        if not ed or ed > asof:
            future_end_blocked += 1
            continue
        freeholders_pit.append(r)

    if not freeholders_pit:
        return {
            "status": "NOT_AVAILABLE",
            "rows_scanned": len(rows),
            "future_notice_blocked": future_notice_blocked,
            "future_end_blocked": future_end_blocked,
            "missing_notice_blocked": missing_notice_blocked,
        }

    end_dates = sorted({str(r["END_DATE"])[:10] for r in freeholders_pit}, reverse=True)
    latest_ed = end_dates[0]
    latest_group = [r for r in freeholders_pit if str(r["END_DATE"])[:10] == latest_ed]
    inst_holders = []
    inst_ratio_sum = 0.0
    for r in latest_group:
        ht = str(r.get("HOLDER_TYPE") or "")
        hn = str(r.get("HOLDER_NAME") or "")
        ratio = safe_float(r.get("HOLD_RATIO")) or 0.0
        if _is_institutional(ht, hn):
            inst_ratio_sum += ratio
            inst_holders.append({
                "rank": r.get("HOLDER_RANK"),
                "name": hn,
                "type": ht,
                "hold_ratio_pct": round(ratio, 4),
                "hold_num": safe_float(r.get("HOLD_NUM")),
                "change": r.get("HOLDNUM_CHANGE") or r.get("XZ"),
            })

    prev_inst_count = None
    prev_inst_ratio = None
    newly_appeared_top10_institutional_holders: List[str] = []
    no_longer_top10_institutional_holders: List[str] = []
    increased_institutional_holders: List[Dict[str, Any]] = []
    decreased_institutional_holders: List[Dict[str, Any]] = []
    if len(end_dates) > 1:
        prev_group = [r for r in freeholders_pit if str(r["END_DATE"])[:10] == end_dates[1]]
        prev_inst = [
            r for r in prev_group
            if _is_institutional(str(r.get("HOLDER_TYPE") or ""), str(r.get("HOLDER_NAME") or ""))
        ]
        prev_inst_count = len(prev_inst)
        prev_inst_ratio = round(sum(safe_float(r.get("HOLD_RATIO")) or 0.0 for r in prev_inst), 4)
        current_by_name = {x["name"]: x["hold_ratio_pct"] for x in inst_holders if x.get("name")}
        previous_by_name = {
            str(r.get("HOLDER_NAME") or ""): (safe_float(r.get("HOLD_RATIO")) or 0.0)
            for r in prev_inst if r.get("HOLDER_NAME")
        }
        newly_appeared_top10_institutional_holders = sorted(set(current_by_name) - set(previous_by_name))
        no_longer_top10_institutional_holders = sorted(set(previous_by_name) - set(current_by_name))
        for name in sorted(set(current_by_name) & set(previous_by_name)):
            delta = round(current_by_name[name] - previous_by_name[name], 4)
            if delta > 0:
                increased_institutional_holders.append({"name": name, "hold_ratio_change_pct_points": delta})
            elif delta < 0:
                decreased_institutional_holders.append({"name": name, "hold_ratio_change_pct_points": delta})
    institutional_ratio_change = (
        round(inst_ratio_sum - prev_inst_ratio, 4) if prev_inst_ratio is not None else None
    )

    return {
        "status": "AVAILABLE",
        "report_date": latest_ed,
        "notice_date": str(latest_group[0].get("NOTICE_DATE") or "")[:10],
        "rows_scanned": len(rows),
        "future_notice_blocked": future_notice_blocked,
        "future_end_blocked": future_end_blocked,
        "missing_notice_blocked": missing_notice_blocked,
        "top10_total_count": len(latest_group),
        "institutional_count": len(inst_holders),
        "institutional_hold_ratio_pct": round(inst_ratio_sum, 4),
        "prev_report_date": end_dates[1] if len(end_dates) > 1 else None,
        "prev_institutional_count": prev_inst_count,
        "prev_institutional_hold_ratio_pct": prev_inst_ratio,
        "institutional_hold_ratio_change_pct_points": institutional_ratio_change,
        "newly_appeared_top10_institutional_holders": newly_appeared_top10_institutional_holders,
        "no_longer_top10_institutional_holders": no_longer_top10_institutional_holders,
        "increased_institutional_holders": increased_institutional_holders,
        "decreased_institutional_holders": decreased_institutional_holders,
        "institutional_holders": sorted(inst_holders, key=lambda x: x.get("rank") or 99),
    }


def filter_holdernum_pit(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Pure PIT filter for RPT_F10_EH_HOLDERNUM."""
    pit_hn = []
    future_notice_blocked = 0
    future_end_blocked = 0
    missing_notice_blocked = 0

    for r in rows:
        ed = parse_date(r.get("END_DATE"))
        nd = parse_date(r.get("NOTICE_DATE"))
        if not nd:
            missing_notice_blocked += 1
            continue
        if nd > asof:
            future_notice_blocked += 1
            continue
        if not ed or ed > asof:
            future_end_blocked += 1
            continue
        pit_hn.append((ed, nd, r))

    if not pit_hn:
        return {
            "status": "NOT_AVAILABLE",
            "rows_scanned": len(rows),
            "future_notice_blocked": future_notice_blocked,
            "future_end_blocked": future_end_blocked,
            "missing_notice_blocked": missing_notice_blocked,
        }

    pit_hn.sort(key=lambda x: (x[0], x[1]), reverse=True)
    ed, nd, cur = pit_hn[0]
    return {
        "status": "AVAILABLE",
        "report_date": ed.isoformat(),
        "notice_date": nd.isoformat(),
        "rows_scanned": len(rows),
        "future_notice_blocked": future_notice_blocked,
        "future_end_blocked": future_end_blocked,
        "missing_notice_blocked": missing_notice_blocked,
        "holder_total_num": cur.get("HOLDER_TOTAL_NUM"),
        "holder_qoq_chg_pct": safe_float(cur.get("TOTAL_NUM_RATIO")),
        "hold_focus": cur.get("HOLD_FOCUS"),
        "avg_free_shares": safe_float(cur.get("AVG_FREE_SHARES")),
    }


def classify_lhb_reason(explain: Any, explanation: Any = None) -> Dict[str, Any]:
    """Conservatively classify provider reason text; retain originals and allow multi-labels."""
    raw = " ".join(str(x).strip() for x in (explain, explanation) if x not in (None, ""))
    compact = raw.replace(" ", "").replace("，", "、").replace(",", "、")
    rules = (
        ("PRICE_INCREASE_DEVIATION", ("涨幅偏离值", "日价格涨幅", "价格涨幅达到")),
        ("PRICE_DECREASE_DEVIATION", ("跌幅偏离值", "日价格跌幅", "价格跌幅达到")),
        ("CONTINUOUS_ABNORMAL_FLUCTUATION", ("连续三个交易日", "连续三个交易日内", "连续异常波动", "连续涨跌幅偏离")),
        ("TURNOVER_RATE_ABNORMAL", ("换手率", "日换手率")),
        ("AMPLITUDE_ABNORMAL", ("振幅", "日振幅")),
        ("VOLUME_OR_TRADE_VALUE_ABNORMAL", ("成交量", "成交金额", "成交额")),
        ("ST_RISK_WARNING_SECURITY", ("风险警示", "退市整理", "ST股票", "*ST")),
        ("OTHER_DISCLOSURE", ("严重异常波动", "异常波动", "无价格涨跌幅限制")),
    )
    matched = [label for label, terms in rules if any(term in compact for term in terms)]
    if not raw:
        status = "REASON_TEXT_MISSING"
    elif matched:
        status = "CLASSIFIED_FROM_PROVIDER_TEXT"
    else:
        status = "UNCLASSIFIED_PROVIDER_TEXT"
    return {"raw_text": raw or None, "categories": matched or ["UNKNOWN"], "status": status}


def filter_lhb_pit(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """PIT filter for LHB. Without a verified disclosure timestamp, only TRADE_DATE < asof is usable."""
    lhb_pit: List[Dict[str, Any]] = []
    future_trade_blocked = 0
    same_day_trade_blocked = 0
    missing_date_blocked = 0

    for r in rows:
        td = parse_date(r.get("TRADE_DATE"))
        if not td:
            missing_date_blocked += 1
            continue
        if td > asof:
            future_trade_blocked += 1
            continue
        if td == asof:
            same_day_trade_blocked += 1
            continue
        reason = classify_lhb_reason(r.get("EXPLAIN"), r.get("EXPLANATION"))
        rec = {
            "trade_date": td.isoformat(),
            "explain": r.get("EXPLAIN"),
            "explanation": r.get("EXPLANATION"),
            "reason_classification": reason,
            "billboard_buy_amt": safe_float(r.get("BILLBOARD_BUY_AMT")),
            "billboard_sell_amt": safe_float(r.get("BILLBOARD_SELL_AMT")),
            "billboard_net_amt": safe_float(r.get("BILLBOARD_NET_AMT")),
            "deal_net_ratio_pct": safe_float(r.get("DEAL_NET_RATIO")),
        }
        assert not any(k.startswith(FORBIDDEN_FORWARD_PREFIXES) for k in rec), "Forward LHB key leaked"
        lhb_pit.append(rec)

    lhb_pit.sort(key=lambda x: x["trade_date"], reverse=True)
    # Calendar-day counts are diagnostic only. Provider rows are NOT verified
    # unique listing events: multiple seat/detail rows may exist per stock/date.
    cutoff = (asof - timedelta(days=180)).isoformat()
    recent = [x for x in lhb_pit if x["trade_date"] >= cutoff]
    reason_counts: Dict[str, int] = {}
    for item in recent:
        for category in item["reason_classification"]["categories"]:
            reason_counts[category] = reason_counts.get(category, 0) + 1
    return {
        "status": "AVAILABLE" if lhb_pit else "NO_RECORDS_IN_RETURNED_DATA",
        "rows_scanned": len(rows),
        "future_trade_date_blocked": future_trade_blocked,
        "same_day_trade_date_blocked": same_day_trade_blocked,
        "missing_date_blocked": missing_date_blocked,
        "raw_provider_record_count_le_asof": len(lhb_pit),
        "distinct_lhb_trade_dates_le_asof": len({x["trade_date"] for x in lhb_pit}),
        "lookback_window_type": "CALENDAR_DAYS_DIAGNOSTIC_ONLY",
        "lookback_days": 180,
        "raw_provider_record_count_last_180_calendar_days": len(recent),
        "distinct_lhb_trade_dates_last_180_calendar_days": len({x["trade_date"] for x in recent}),
        "reason_category_raw_record_counts_last_180_calendar_days": reason_counts,
        "reason_classification_semantics": "PROVIDER_TEXT_KEYWORD_CLASSIFICATION_NOT_EXCHANGE_CANONICAL_REASON_CODE",
        "independent_listing_event_count": None,
        "positive_net_buy_days_last_180_calendar_days": None,
        "daily_net_buy_amount_last_180_calendar_days": None,
        "daily_net_flow_aggregation_status": "UNVERIFIED_ROW_GRAIN_NO_AGGREGATION",
        "latest_trade_date": lhb_pit[0]["trade_date"] if lhb_pit else None,
        "latest_records": lhb_pit[:5],
        "zero_forward_columns_verified": True,
        "same_day_quarantined_without_disclosure_timestamp": True,
        "no_lhb_record_is_not_negative_capital_evidence": True,
    }


def query_institutional_and_capital_flow(
    code: str,
    asof_date: str,
    *,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fetch PIT Top-10 circulating holders, shareholder concentration, and LHB records <= asof_date."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        raise ValueError(f"Invalid code={code} or asof_date={asof_date}")

    secucode = code_to_em_secucode(normed)
    digits = code_to_digits(normed)

    # 1. Top-10 circulating shareholders (strict END_DATE <= asof AND NOTICE_DATE <= asof)
    flt_fh = urllib.parse.quote(f'(SECUCODE="{secucode}")(END_DATE<=\'{asof.isoformat()}\')')
    url_fh = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get"
        f"?reportName=RPT_F10_EH_FREEHOLDERS&columns=ALL&filter={flt_fh}"
        f"&sortColumns=END_DATE&sortTypes=-1&pageSize=40"
    )
    body_fh, meta_fh = http_request_cached(url_fh, cache_dir=cache_dir)
    rows_fh = ((json.loads(body_fh)).get("result") or {}).get("data") or [] if (body_fh and meta_fh.get("status") == 200) else []
    top10_summary = filter_freeholders_pit(rows_fh, asof)

    # 2. Shareholder count & chip concentration (RPT_F10_EH_HOLDERNUM)
    url_hn = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get"
        f"?reportName=RPT_F10_EH_HOLDERNUM&columns=ALL&filter={flt_fh}"
        f"&sortColumns=END_DATE&sortTypes=-1&pageSize=12"
    )
    body_hn, meta_hn = http_request_cached(url_hn, cache_dir=cache_dir)
    rows_hn = ((json.loads(body_hn)).get("result") or {}).get("data") or [] if (body_hn and meta_hn.get("status") == 200) else []
    holder_num_summary = filter_holdernum_pit(rows_hn, asof)

    # 3. Dragon-Tiger List (RPT_DAILYBILLBOARD_DETAILSNEW) strictly TRADE_DATE <= asof
    flt_lhb = urllib.parse.quote(f'(SECURITY_CODE="{digits}")')
    rows_lhb: List[Dict[str, Any]] = []
    lhb_pages_fetched = 0
    lhb_pagination_complete = False
    lhb_fetch_error = None
    lhb_cutoff = asof - timedelta(days=730)
    for page_number in range(1, 31):
        url_lhb = (
            f"https://datacenter-web.eastmoney.com/api/data/v1/get"
            f"?reportName=RPT_DAILYBILLBOARD_DETAILSNEW&columns=ALL&filter={flt_lhb}"
            f"&sortColumns=TRADE_DATE&sortTypes=-1&pageNumber={page_number}&pageSize=200"
        )
        body_lhb, meta_lhb = http_request_cached(url_lhb, cache_dir=cache_dir)
        if not body_lhb or meta_lhb.get("status") != 200:
            lhb_fetch_error = meta_lhb.get("error") or f"http_status_{meta_lhb.get('status')}"
            break
        try:
            result_lhb = json.loads(body_lhb).get("result") or {}
        except Exception:
            lhb_fetch_error = "invalid_json"
            break
        page_rows = result_lhb.get("data") or []
        if not page_rows:
            lhb_pagination_complete = True
            break
        rows_lhb.extend(page_rows)
        lhb_pages_fetched += 1
        page_dates = [parse_date(row.get("TRADE_DATE")) for row in page_rows]
        valid_page_dates = [d for d in page_dates if d]
        total_pages = int(result_lhb.get("pages") or 0)
        if valid_page_dates and min(valid_page_dates) < lhb_cutoff:
            lhb_pagination_complete = True
            break
        if total_pages and page_number >= total_pages:
            lhb_pagination_complete = True
            break
        if len(page_rows) < 200:
            lhb_pagination_complete = True
            break
    lhb_summary = filter_lhb_pit(rows_lhb, asof)
    calendar = load_trade_calendar_window(asof.isoformat(), cache_dir=cache_dir)
    # Never publish a trading-session count from a truncated LHB page set.
    # Calendar completeness alone is insufficient: both source windows must be complete.
    if not lhb_pagination_complete:
        lhb_summary["trading_session_windows"] = {
            "status": "NOT_AVAILABLE",
            "reason": "LHB_PAGINATION_INCOMPLETE_FOR_180_TRADING_SESSIONS",
        }
    elif calendar.get("calendar_window_status") == "AVAILABLE":
        lhb_summary["trading_session_windows"] = summarize_lhb_trading_session_windows(
            rows_lhb, calendar.get("sessions_before_asof", [])
        )
    else:
        lhb_summary["trading_session_windows"] = {
            "status": "NOT_AVAILABLE",
            "reason": calendar.get("error") or calendar.get("calendar_window_status"),
        }
    lhb_summary["trading_calendar_audit"] = {
        key: calendar.get(key) for key in (
            "source", "status", "start_date", "end_date", "calendar_days_expected",
            "calendar_days_received", "trading_session_count", "coverage_complete",
            "last_session_before_asof", "error"
        )
    }
    if not lhb_pagination_complete:
        lhb_summary["status"] = "PARTIAL" if rows_lhb else "NOT_AVAILABLE"
        lhb_summary["data_availability"] = "INCOMPLETE_SOURCE_PAGINATION"
    elif not rows_lhb:
        # A complete successful query with zero returned rows is not the same
        # as a failed/unavailable provider request, and is not negative flow.
        lhb_summary["status"] = "NO_RECORDS_OBSERVED"
        lhb_summary["data_availability"] = "COMPLETE_QUERY_ZERO_RECORDS"
    else:
        lhb_summary["data_availability"] = "COMPLETE_QUERY_WITH_RECORDS"
    lhb_summary.update({
        "pages_fetched": lhb_pages_fetched,
        "pagination_complete_for_180_calendar_day_window": lhb_pagination_complete,
        "pagination_complete_for_730_calendar_day_window": lhb_pagination_complete,
        "pagination_complete_for_180_trading_session_window": lhb_pagination_complete,
        "pagination_lookback_calendar_days": 730,
        "pagination_error": lhb_fetch_error,
        "page_cap_reached": lhb_pages_fetched >= 30 and not lhb_pagination_complete,
    })

    # Separate verified PIT core evidence from optional, unavailable market-wide
    # feeds. Missing all-fund holdings / Northbound / Level-2 must remain visible,
    # but must not downgrade verified issuer-level PIT disclosures to unavailable.
    top10_core_available = top10_summary.get("status") == "AVAILABLE"
    shareholder_core_available = holder_num_summary.get("status") == "AVAILABLE"
    core_pit_evidence_available = top10_core_available or shareholder_core_available
    lhb_query_complete = lhb_summary.get("data_availability") in (
        "COMPLETE_QUERY_WITH_RECORDS", "COMPLETE_QUERY_ZERO_RECORDS"
    )
    has_any_capital_source = (
        core_pit_evidence_available
        or lhb_summary["status"] in ("AVAILABLE", "PARTIAL", "NO_RECORDS_OBSERVED")
    )
    optional_feed_status = {
        "all_fund_holdings_complete": "NOT_AVAILABLE (quarterly all-fund holdings API not exposed in verified free datacenter tables; RPT_F10_EH_HOLDERS also excluded because NOTICE_DATE is null)",
        "northbound_daily_flow": "NOT_AVAILABLE (Stock Connect launched Nov 2014; per-stock historical net flow discontinued/not in dataset)",
        "intraday_tick_institutional_flow": "NOT_AVAILABLE (requires Level-2 vendor feed)",
    }
    coverage_gaps = [
        name for name, detail in optional_feed_status.items()
        if detail.startswith("NOT_AVAILABLE")
    ]
    return {
        "status": "AVAILABLE" if core_pit_evidence_available else ("PARTIAL" if has_any_capital_source else "NOT_AVAILABLE"),
        "core_pit_evidence_status": "AVAILABLE" if core_pit_evidence_available else "NOT_AVAILABLE",
        "core_pit_evidence_basis": [
            name for name, available in (
                ("PIT_TOP10_FREEHOLDERS", top10_core_available),
                ("PIT_SHAREHOLDER_CONCENTRATION", shareholder_core_available),
            ) if available
        ],
        "lhb_query_completeness": "COMPLETE" if lhb_query_complete else "PARTIAL_OR_UNAVAILABLE",
        "coverage_status": "PARTIAL_OPTIONAL_FEEDS_UNAVAILABLE" if coverage_gaps else "COMPLETE",
        "coverage_note": "AVAILABLE means verified issuer-level PIT holdings/concentration evidence exists; it does not imply complete all-fund, Northbound, or Level-2 flow coverage.",
        "code": normed,
        "asof_date": asof.isoformat(),
        "top10_freeholders_pit": top10_summary,
        "shareholder_concentration_pit": holder_num_summary,
        "dragon_tiger_list_pit": lhb_summary,
        "pit_audit": {
            "top10_notice_le_asof": (
                parse_date(top10_summary.get("notice_date")) <= asof
                if top10_summary.get("notice_date")
                else None
            ),
            "holdernum_notice_le_asof": (
                parse_date(holder_num_summary.get("notice_date")) <= asof
                if holder_num_summary.get("notice_date")
                else None
            ),
            "total_future_notice_blocked": (
                top10_summary.get("future_notice_blocked", 0)
                + holder_num_summary.get("future_notice_blocked", 0)
            ),
            "total_future_lhb_blocked": lhb_summary.get("future_trade_date_blocked", 0),
            "total_same_day_lhb_blocked": lhb_summary.get("same_day_trade_date_blocked", 0),
            "lhb_180_calendar_day_pagination_complete": lhb_summary.get("pagination_complete_for_180_calendar_day_window", False),
            "zero_forward_columns_verified": True,
        },
        "unavailable_subsources": optional_feed_status,
    }
