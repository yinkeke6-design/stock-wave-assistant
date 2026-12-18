#!/usr/bin/env python3
"""Stratified cross-sectional pre-acceleration evidence pilot using preserved BaoStock data.

This is a retrospective descriptive study, not a launch predictor or trading strategy.
It computes causal technical snapshots only at fixed pre-event offsets to avoid the
quadratic cost of a full daily stage-machine scan for every sampled security.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any, Dict, Iterable, List, Optional

from mainwave.data_standard import (
    DEFAULT_BAOSTOCK_DIR,
    DEFAULT_CACHE_DIR,
    load_securities_master,
)
from mainwave.market_engine import (
    build_market_index_and_extract,
    load_stock_bars,
)
from mainwave.technical_paths import compute_technical_path_evidence
from scan_mainwave_history import detect_price_acceleration_episodes

WINDOWS = (20, 40, 60)
OUTCOME_HORIZONS = (20, 40, 60)


def select_stratified_codes(
    records: Dict[str, Dict[str, Any]], limit: int = 120
) -> List[str]:
    """Deterministic exchange/code-prefix stratified sample across IPO vintages.

    Does not filter on current listing status, so delisted records remain eligible
    when historical OHLCV is present. This is a pilot sample, not the full universe.
    """
    if limit <= 0:
        return []
    groups: Dict[str, List[tuple]] = defaultdict(list)
    for raw_code, row in records.items():
        code = str(raw_code or "").strip().lower()
        ipo = str((row or {}).get("ipoDate") or "").strip()[:10]
        if not code or "." not in code or not ipo:
            continue
        groups[code[:6]].append((ipo, code))
    for values in groups.values():
        values.sort()

    prefixes = sorted(groups)
    if not prefixes:
        return []
    selected: List[str] = []
    selected_set = set()
    base_quota = max(1, limit // len(prefixes))
    remainder = limit % len(prefixes)

    for group_index, prefix in enumerate(prefixes):
        values = groups[prefix]
        quota = min(len(values), base_quota + (1 if group_index < remainder else 0))
        if quota == 1:
            picks = [values[len(values) // 2][1]]
        else:
            positions = {
                round(i * (len(values) - 1) / (quota - 1))
                for i in range(quota)
            }
            picks = [values[i][1] for i in sorted(positions)]
        for code in picks:
            if code not in selected_set and len(selected) < limit:
                selected.append(code)
                selected_set.add(code)

    # Fill any unused quota by round-robin sampling of remaining group members.
    cursors = {prefix: 0 for prefix in prefixes}
    while len(selected) < limit:
        added = False
        for prefix in prefixes:
            values = groups[prefix]
            while cursors[prefix] < len(values) and values[cursors[prefix]][1] in selected_set:
                cursors[prefix] += 1
            if cursors[prefix] < len(values):
                code = values[cursors[prefix]][1]
                cursors[prefix] += 1
                selected.append(code)
                selected_set.add(code)
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break

    # Always include the user's historical reference stock when available.
    if "sh.600584" in {
        str(code).strip().lower() for code in records
    } and "sh.600584" not in selected_set:
        if len(selected) >= limit:
            selected[-1] = "sh.600584"
        else:
            selected.append("sh.600584")
    return selected


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _forward_return(bars: List[Dict[str, Any]], index: int, horizon: int) -> Optional[float]:
    if index + horizon >= len(bars):
        return None
    current = _number(bars[index].get("adj_close"))
    future = _number(bars[index + horizon].get("adj_close"))
    if current is None or future is None or current <= 0:
        return None
    return round((future / current - 1.0) * 100.0, 4)


def audit_stock(code: str, raw_bars: List[Dict[str, Any]]) -> Dict[str, Any]:
    bars = [
        row for row in raw_bars
        if str(row.get("tradestatus", "1")).strip() == "1"
        and (_number(row.get("adj_close")) or 0) > 0
    ]
    bars.sort(key=lambda row: str(row.get("date") or ""))
    rows: List[Dict[str, Any]] = []
    for index, bar in enumerate(bars):
        close = _number(bar.get("adj_close"))
        prior = _number(bars[index - 60].get("adj_close")) if index >= 60 else None
        ret60 = (
            round((close / prior - 1.0) * 100.0, 4)
            if close is not None and prior is not None and prior > 0 else None
        )
        rows.append({
            "date": str(bar.get("date") or "")[:10],
            "close": close,
            "ret60_pct": ret60,
        })

    episodes = detect_price_acceleration_episodes(rows, threshold_pct=30.0, max_gap_sessions=20)
    index_by_date = {row["date"]: i for i, row in enumerate(rows)}
    event_records = []
    for episode in episodes:
        start_index = index_by_date.get(episode["signal_start_date"])
        if start_index is None:
            continue
        snapshots = {}
        for window in WINDOWS:
            snapshot_index = start_index - window
            if snapshot_index < 0:
                snapshots[str(window)] = {
                    "status": "INSUFFICIENT_PRIOR_SESSIONS",
                    "snapshot_date": None,
                    "features": None,
                    "forward_close_returns_pct": None,
                }
                continue

            snapshot_bar = bars[snapshot_index]
            # The technical calculator receives no bar after the snapshot date.
            # A 501-session tail preserves the maximum 500-session base window.
            prefix = bars[max(0, snapshot_index - 500):snapshot_index + 1]
            evidence = compute_technical_path_evidence(prefix, rows[snapshot_index]["date"])
            snapshots[str(window)] = {
                "status": "AVAILABLE",
                "sessions_before_first_threshold_date": window,
                "snapshot_date": rows[snapshot_index]["date"],
                "features": {
                    "technical_path_evidence": evidence,
                    "snapshot_close": rows[snapshot_index]["close"],
                },
                "forward_close_returns_pct": {
                    str(h): _forward_return(bars, snapshot_index, h)
                    for h in OUTCOME_HORIZONS
                },
            }
        event_records.append({
            "candidate_id": episode["candidate_id"],
            "retrospective_episode_label": episode,
            "pre_event_snapshots": snapshots,
        })

    return {
        "code": code,
        "tradable_sessions": len(bars),
        "scan_start": bars[0].get("date") if bars else None,
        "scan_end": bars[-1].get("date") if bars else None,
        "event_count": len(event_records),
        "events": event_records,
    }


def _metric(evidence: Dict[str, Any], section: str, key: str) -> Optional[float]:
    return _number(((evidence.get(section) or {}).get(key)))


def summarize_pilot(stock_reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {}
    for window in WINDOWS:
        snapshots = []
        for stock in stock_reports:
            for event in stock.get("events", []):
                snap = (event.get("pre_event_snapshots") or {}).get(str(window)) or {}
                if snap.get("status") == "AVAILABLE":
                    snapshots.append(snap)
        evidence = [
            (snap.get("features") or {}).get("technical_path_evidence") or {}
            for snap in snapshots
        ]
        vol = [_metric(e, "volatility", "recent_to_prior_volatility_ratio") for e in evidence]
        low = [_metric(e, "downside_exhaustion", "recent_20d_low_vs_prior_60d_low_pct") for e in evidence]
        ma20 = [_metric(e, "trend_recovery", "close_vs_ma20_pct") for e in evidence]
        breakout = [_metric(e, "breakout", "close_vs_prior_60d_high_pct") for e in evidence]
        vol = [v for v in vol if v is not None]
        low = [v for v in low if v is not None]
        ma20 = [v for v in ma20 if v is not None]
        breakout = [v for v in breakout if v is not None]
        amount_ratios = []
        turnover_ratios = []
        for e in evidence:
            for band in (e.get("consolidation_duration_sensitivity") or {}).values():
                if (band.get("sessions") or 0) >= 60:
                    amount_ratios.append(_number(band.get("amount_late_vs_early_ratio")))
                    turnover_ratios.append(_number(band.get("turnover_late_vs_early_ratio")))
        amount_ratios = [v for v in amount_ratios if v is not None]
        turnover_ratios = [v for v in turnover_ratios if v is not None]
        outcomes = {
            str(h): [
                snap.get("forward_close_returns_pct", {}).get(str(h))
                for snap in snapshots
                if snap.get("forward_close_returns_pct", {}).get(str(h)) is not None
            ]
            for h in OUTCOME_HORIZONS
        }
        summary[str(window)] = {
            "event_snapshots_available": len(snapshots),
            "volatility_ratio": {
                "available": len(vol),
                "median": round(median(vol), 4) if vol else None,
                "contracting_count": sum(v < 1.0 for v in vol),
                "contracting_rate_pct": round(sum(v < 1.0 for v in vol) / len(vol) * 100, 2) if vol else None,
            },
            "recent_low_vs_prior_low_pct": {
                "available": len(low),
                "median": round(median(low), 4) if low else None,
                "higher_low_count": sum(v > 1.0 for v in low),
            },
            "close_vs_ma20_pct": {
                "available": len(ma20),
                "median": round(median(ma20), 4) if ma20 else None,
                "above_ma20_count": sum(v > 0 for v in ma20),
            },
            "close_vs_prior_60d_high_pct": {
                "available": len(breakout),
                "median": round(median(breakout), 4) if breakout else None,
                "above_prior_high_count": sum(v > 0 for v in breakout),
            },
            "amount_late_vs_early_ratio": {
                "available": len(amount_ratios),
                "median": round(median(amount_ratios), 4) if amount_ratios else None,
                "quieter_count": sum(v < 1.0 for v in amount_ratios),
            },
            "turnover_late_vs_early_ratio": {
                "available": len(turnover_ratios),
                "median": round(median(turnover_ratios), 4) if turnover_ratios else None,
                "quieter_count": sum(v < 1.0 for v in turnover_ratios),
            },
            "forward_close_return_pct": {
                h: {
                    "available": len(values),
                    "median": round(median(values), 4) if values else None,
                    "positive_rate_pct": round(sum(v > 0 for v in values) / len(values) * 100, 2) if values else None,
                }
                for h, values in outcomes.items()
            },
            "interpretation": "Retrospective event-cohort description only; no control cohort, no predictive claim, no trade fills.",
        }
    return summary


def run_pilot(limit: int, output: Path) -> Dict[str, Any]:
    master = load_securities_master(DEFAULT_BAOSTOCK_DIR)
    if master.get("status") != "AVAILABLE":
        raise RuntimeError(f"BaoStock securities master unavailable: {master}")
    codes = select_stratified_codes(master["records"], limit)
    extraction = build_market_index_and_extract(
        codes, baostock_dir=DEFAULT_BAOSTOCK_DIR, cache_dir=DEFAULT_CACHE_DIR
    )
    if extraction.get("target_extraction_status") != "AVAILABLE":
        raise RuntimeError(f"Pilot stock extraction incomplete: {extraction}")
    reports = []
    for code in codes:
        bars = load_stock_bars(code, baostock_dir=DEFAULT_BAOSTOCK_DIR, cache_dir=DEFAULT_CACHE_DIR)
        reports.append(audit_stock(code, bars))

    result = {
        "schema_version": "mainwave-cross-sectional-event-pilot-v1",
        "research_only": True,
        "universe_design": {
            "sample_limit": limit,
            "sampled_codes": codes,
            "sampled_stock_count": len(codes),
            "stratification": "exchange/code-prefix groups with IPO-date quantile sampling; listing status not filtered",
            "securities_master_count": master.get("total_securities"),
            "extraction_status": extraction.get("target_extraction_status"),
            "stocks_already_cached": extraction.get("stocks_already_cached"),
            "stocks_newly_extracted": extraction.get("stocks_newly_extracted"),
        },
        "stock_reports": reports,
        "aggregate_pre_event_snapshots": summarize_pilot(reports),
        "limitations": [
            "Stratified pilot sample only; not the complete 5,568-security universe.",
            "Acceleration episodes are retrospective 60-session return clusters, not exact launch dates.",
            "No cross-sectional control cohort or market-regime/covariate matching in this pilot.",
            "Snapshot technical features use only bars available on or before each snapshot date.",
            "Forward outcomes are close-to-close labels, not T+1 fills; no costs, slippage, drawdown or delisting liquidation simulation.",
            "Policy, industry supply-demand, company fundamentals, institutional flow and LHB evidence are not included.",
            "This report is descriptive research, not a predictive validation or profitability claim.",
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "sampled_stock_count": len(codes),
        "stocks_with_history": sum(bool(r["tradable_sessions"]) for r in reports),
        "event_count": sum(r["event_count"] for r in reports),
        "snapshots_by_window": {
            key: value["event_snapshots_available"]
            for key, value in result["aggregate_pre_event_snapshots"].items()
        },
    }, ensure_ascii=False))
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=120)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    run_pilot(args.limit, Path(args.output))


if __name__ == "__main__":
    main()
