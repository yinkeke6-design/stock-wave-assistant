#!/usr/bin/env python3
"""Changdian 2014-06-26 policy event: issuer-vs-peer price-path study.

This is a descriptive event study, not a causal attribution or trading strategy.
Pre-event features stop at the previous stock-tradable close. Forward horizons are
anchored to the exchange calendar; a suspended T+1 session delays entry and is
reported explicitly. Daily OHLC cannot prove an executable auction/limit-queue fill.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional

from mainwave.data_standard import DEFAULT_BAOSTOCK_DIR, DEFAULT_CACHE_DIR
from mainwave.market_engine import build_market_index_and_extract, load_stock_bars
from mainwave.trading_calendar import query_baostock_trade_calendar

EVENT_DATE = "2014-06-26"
SECURITIES = {
    "sh.600584": "长电科技",
    "sz.002156": "通富微电",
    "sz.002185": "华天科技",
    "sh.603005": "晶方科技",
}
HORIZONS = (20, 40, 60)
MIN_PEERS_FOR_STABLE_COMPARISON = 3


def _number(row: Dict[str, Any], key: str) -> Optional[float]:
    value = row.get(key)
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _return_pct(start: Optional[float], end: Optional[float]) -> Optional[float]:
    if start is None or end is None or start <= 0:
        return None
    return round((end / start - 1.0) * 100.0, 4)


def analyze_security_path(
    code: str,
    name: str,
    bars: List[Dict[str, Any]],
    *,
    event_date: str = EVENT_DATE,
    horizons: tuple[int, ...] = HORIZONS,
    trading_calendar: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ordered = sorted(bars, key=lambda x: str(x.get("date") or ""))
    calendar = sorted(set(trading_calendar or [
        str(row.get("date") or "")[:10] for row in ordered
        if str(row.get("date") or "")[:10]
    ]))
    dates = [str(x.get("date") or "")[:10] for x in ordered]
    if len(dates) != len(set(dates)):
        raise ValueError(f"Duplicate trading dates for {code}")
    tradable = [
        row for row in ordered
        if str(row.get("tradestatus") or "").strip() == "1"
        and _number(row, "adj_close") is not None
    ]
    tdates = [str(x["date"])[:10] for x in tradable]
    if event_date not in tdates:
        return {
            "code": code, "name": name, "status": "EVENT_DATE_NOT_TRADABLE",
            "event_date": event_date, "tradable_bars": len(tradable),
        }
    idx = tdates.index(event_date)
    event_bar = tradable[idx]
    prior = tradable[idx - 1] if idx >= 1 else None
    pre_momentum: Dict[str, Any] = {}
    for window in (20, 60):
        base_idx = idx - window
        base = tradable[base_idx] if base_idx >= 0 else None
        pre_momentum[str(window)] = {
            "status": "AVAILABLE" if base and prior else "INSUFFICIENT_HISTORY",
            "start_date": base.get("date") if base else None,
            "end_date": prior.get("date") if prior else None,
            "close_to_close_pct": _return_pct(
                _number(base, "adj_close") if base else None,
                _number(prior, "adj_close") if prior else None,
            ),
        }
    event_close = _number(event_bar, "adj_close")
    prior_close = _number(prior, "adj_close") if prior else None
    event_day = {
        "prior_close_to_event_close_pct": _return_pct(prior_close, event_close),
        "event_close": event_close,
        "event_date": event_date,
    }
    calendar_event_idx = calendar.index(event_date) if event_date in calendar else -1
    scheduled_t1_date = (
        calendar[calendar_event_idx + 1]
        if calendar_event_idx >= 0 and calendar_event_idx + 1 < len(calendar) else None
    )
    scheduled_t1 = {"date": scheduled_t1_date} if scheduled_t1_date else None
    entry = next(
        (
            row for row in ordered
            if scheduled_t1_date
            and str(row.get("date") or "")[:10] >= scheduled_t1_date
            and str(row.get("tradestatus") or "").strip() == "1"
        ),
        None,
    )
    delayed_sessions = 0
    if entry and scheduled_t1_date:
        entry_date = str(entry.get("date") or "")[:10]
        delayed_sessions = sum(
            1 for day in calendar
            if scheduled_t1_date <= day < entry_date
        )
    t1: Dict[str, Any] = {
        "status": "AVAILABLE" if entry else "NO_T1_TRADABLE_BAR",
        "scheduled_t1_date": scheduled_t1.get("date") if scheduled_t1 else None,
        "fillability_status": "NOT_VERIFIED_NO_AUCTION_OR_LIMIT_QUEUE_DATA",
        "return_interpretation": "PRICE_PATH_PROXY_NOT_PROVEN_EXECUTABLE_FILL",
    }
    if entry:
        entry_open = _number(entry, "adj_open")
        delayed = bool(delayed_sessions)
        t1.update({
            "status": (
                "ENTRY_OPEN_UNAVAILABLE" if entry_open is None
                else "DELAYED_ENTRY_AFTER_SUSPENSION" if delayed
                else "AVAILABLE_PRICE_PATH_ONLY"
            ),
            "entry_date": entry.get("date"),
            "entry_delay_sessions": delayed_sessions,
            "entry_adj_open": entry_open,
            "event_close_to_t1_open_gap_pct": _return_pct(event_close, entry_open),
            "horizons": {},
        })
        entry_calendar_idx = (
            calendar.index(str(entry.get("date") or "")[:10])
            if str(entry.get("date") or "")[:10] in calendar else -1
        )
        for horizon in horizons:
            scheduled_exit_idx = (
                entry_calendar_idx + horizon
                if entry_calendar_idx >= 0 else len(calendar)
            )
            scheduled_exit_date = (
                calendar[scheduled_exit_idx]
                if scheduled_exit_idx < len(calendar) else None
            )
            scheduled_exit = {"date": scheduled_exit_date} if scheduled_exit_date else None
            exit_bar = next(
                (
                    row for row in ordered
                    if scheduled_exit_date
                    and str(row.get("date") or "")[:10] >= scheduled_exit_date
                    and str(row.get("tradestatus") or "").strip() == "1"
                    and _number(row, "adj_close") is not None
                ),
                None,
            )
            exit_close = _number(exit_bar, "adj_close") if exit_bar else None
            if entry_open is None:
                status = "ENTRY_OPEN_UNAVAILABLE"
            elif scheduled_exit is None:
                status = "INSUFFICIENT_FORWARD_HISTORY"
            elif exit_bar is None:
                status = "NO_TRADABLE_EXIT_AFTER_HORIZON"
            elif exit_close is None:
                status = "EXIT_CLOSE_UNAVAILABLE"
            elif str(exit_bar.get("date") or "")[:10] != str(scheduled_exit.get("date") or "")[:10]:
                status = "DELAYED_EXIT_AFTER_SUSPENSION"
            else:
                status = "AVAILABLE_PRICE_PATH_ONLY"
            t1["horizons"][str(horizon)] = {
                "status": status,
                "scheduled_exit_date": scheduled_exit.get("date") if scheduled_exit else None,
                "exit_date": exit_bar.get("date") if exit_bar else None,
                "open_to_close_return_pct": _return_pct(entry_open, exit_close),
            }
    post_close: Dict[str, Any] = {}
    for horizon in (5, 20, 40, 60):
        target_idx = calendar_event_idx + horizon if calendar_event_idx >= 0 else len(calendar)
        target_date = calendar[target_idx] if target_idx < len(calendar) else None
        out_bar = next(
            (
                row for row in ordered
                if target_date
                and str(row.get("date") or "")[:10] >= target_date
                and str(row.get("tradestatus") or "").strip() == "1"
                and _number(row, "adj_close") is not None
            ),
            None,
        )
        post_close[str(horizon)] = {
            "status": (
                "AVAILABLE_PRICE_PATH_ONLY" if out_bar and target_date
                and str(out_bar.get("date") or "")[:10] == target_date
                else "DELAYED_AFTER_SUSPENSION" if out_bar
                else "INSUFFICIENT_FORWARD_HISTORY"
            ),
            "scheduled_date": target_date,
            "date": out_bar.get("date") if out_bar else None,
            "event_close_to_future_close_pct": _return_pct(
                event_close, _number(out_bar, "adj_close") if out_bar else None
            ),
        }
    return {
        "code": code, "name": name, "status": "AVAILABLE",
        "event_date": event_date, "event_date_index": idx,
        "pre_event_momentum": pre_momentum,
        "event_day": event_day,
        "post_event_close_returns": post_close,
        "t1_open_execution": t1,
    }


def build_report(
    bars_by_code: Dict[str, List[Dict[str, Any]]],
    *,
    event_date: str = EVENT_DATE,
    trading_calendar: Optional[List[str]] = None,
    calendar_source: str = "STUDY_SECURITY_DATE_UNION_UNVERIFIED",
) -> Dict[str, Any]:
    if trading_calendar is None:
        trading_calendar = sorted({
            str(row.get("date") or "")[:10]
            for rows in bars_by_code.values()
            for row in rows
            if str(row.get("date") or "")[:10]
        })
    else:
        trading_calendar = sorted(set(str(day)[:10] for day in trading_calendar))
    securities = {
        code: analyze_security_path(
            code, name, bars_by_code.get(code, []), event_date=event_date,
            trading_calendar=trading_calendar,
        )
        for code, name in SECURITIES.items()
    }
    peer_codes = [code for code in SECURITIES if code != "sh.600584"]
    focal = securities["sh.600584"]
    peer_relative: Dict[str, Any] = {}
    for window in ("20", "60"):
        values = [
            securities[c].get("pre_event_momentum", {}).get(window, {}).get("close_to_close_pct")
            for c in peer_codes
        ]
        values = [v for v in values if v is not None]
        focal_value = focal.get("pre_event_momentum", {}).get(window, {}).get("close_to_close_pct")
        peer_relative[window] = {
            "changdian_pre_event_return_pct": focal_value,
            "peer_median_pre_event_return_pct": round(median(values), 4) if values else None,
            "changdian_minus_peer_median_pct": round(focal_value - median(values), 4)
            if focal_value is not None and values else None,
            "peer_count": len(values),
            "minimum_peer_count": MIN_PEERS_FOR_STABLE_COMPARISON,
            "comparison_status": (
                "COMPARABLE_SAMPLE" if len(values) >= MIN_PEERS_FOR_STABLE_COMPARISON
                else "PROVISIONAL_SMALL_PEER_SAMPLE"
            ),
        }
    for horizon in ("20", "40", "60"):
        values = [
            securities[c].get("t1_open_execution", {}).get("horizons", {}).get(horizon, {}).get("open_to_close_return_pct")
            for c in peer_codes
        ]
        values = [v for v in values if v is not None]
        focal_value = focal.get("t1_open_execution", {}).get("horizons", {}).get(horizon, {}).get("open_to_close_return_pct")
        peer_relative[f"t1_{horizon}d"] = {
            "changdian_return_pct": focal_value,
            "peer_median_return_pct": round(median(values), 4) if values else None,
            "excess_vs_peer_median_pct": round(focal_value - median(values), 4)
            if focal_value is not None and values else None,
            "peer_count": len(values),
        }
    return {
        "schema_version": "changdian-policy-peer-event-study-v1",
        "research_only": True,
        "event": {
            "event_id": "EVENT-20140626-IC-GUIDELINE",
            "event_date": event_date,
            "public_time_local": "2014-06-26 10:16",
            "description": "工信部正式公布《国家集成电路产业发展推进纲要》",
            "source_url": "https://www.cac.gov.cn/2014-06/26/c_1111325916.htm",
            "asof_rule": "pre-event momentum uses closes through the prior stock-tradable session; forward horizons use the shared market calendar and count the entry session plus H subsequent sessions; delayed suspension exits are explicitly flagged",
        },
        "securities": securities,
        "relative_strength": peer_relative,
        "trading_calendar": {
            "source": calendar_source,
            "session_count": len(trading_calendar),
            "coverage_status": (
                "VERIFIED_COMPLETE" if calendar_source == "BaoStock query_trade_dates"
                else "UNVERIFIED_SECURITY_DATE_UNION"
            ),
        },
        "event_time_identification": {
            "public_time_local": "2014-06-26 10:16",
            "daily_ohlc_can_isolate_post_publication_move": False,
            "status": "INTRADAY_DATA_REQUIRED_TO_IDENTIFY_POST_10_16_REACTION",
            "note": "Event-day close return spans the full session and cannot isolate the price move after the 10:16 publication time.",
        },
        "peer_sample_policy": {
            "minimum_peer_count_for_stable_comparison": MIN_PEERS_FOR_STABLE_COMPARISON,
            "available_peer_count_by_event_date": sum(
                1 for code in peer_codes if securities[code].get("status") == "AVAILABLE"
            ),
            "unavailable_peer_codes": [
                code for code in peer_codes if securities[code].get("status") != "AVAILABLE"
            ],
            "rule": "Peer medians with fewer than the minimum peer count remain exploratory and must not be interpreted as stable industry-relative evidence.",
        },
        "limitations": [
            "The shared trading calendar is the union of dates present in the available study securities; dates absent from every included security cannot be recovered from this event-study input.",
            "Only two directly comparable listed peers are included; peer set is not a complete semiconductor packaging universe.",
            "Price co-movement cannot establish that the policy caused the return.",
            "The event-day close-to-close move cannot isolate the post-10:16 announcement reaction without intraday quotes/trades.",
            "No contemporaneous order, customer, product-price, capacity-utilization or earnings-surprise evidence is included here.",
            "Adjusted prices use the causal backAdjustFactor available on each trading date; this study is descriptive and excludes transaction costs.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-date", default=EVENT_DATE)
    parser.add_argument("--baostock-dir", type=Path, default=DEFAULT_BAOSTOCK_DIR)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    codes = list(SECURITIES)
    build_market_index_and_extract(codes, baostock_dir=args.baostock_dir, cache_dir=args.cache_dir)
    bars = {
        code: load_stock_bars(code, baostock_dir=args.baostock_dir, cache_dir=args.cache_dir)
        for code in codes
    }
    event = date.fromisoformat(args.event_date)
    calendar_start = (event - timedelta(days=500)).isoformat()
    calendar_end = (event + timedelta(days=500)).isoformat()
    calendar_result = query_baostock_trade_calendar(calendar_start, calendar_end)
    if calendar_result.get("status") == "AVAILABLE" and calendar_result.get("coverage_complete"):
        calendar_days = calendar_result.get("trading_sessions", [])
        calendar_source = "BaoStock query_trade_dates"
    else:
        calendar_days = None
        calendar_source = "STUDY_SECURITY_DATE_UNION_UNVERIFIED"
    report = build_report(
        bars, event_date=args.event_date,
        trading_calendar=calendar_days, calendar_source=calendar_source,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "event_date": args.event_date,
        "status": report["securities"]["sh.600584"]["status"],
        "relative_strength": report["relative_strength"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
