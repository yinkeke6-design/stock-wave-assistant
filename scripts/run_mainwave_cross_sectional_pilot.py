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
from statistics import median, pstdev
from datetime import date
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


def audit_stock(code: str, raw_bars: List[Dict[str, Any]], ipo_date: Optional[str] = None) -> Dict[str, Any]:
    bars = [
        row for row in raw_bars
        if str(row.get("tradestatus") or "").strip() == "1"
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
        prior20 = _number(bars[index - 20].get("adj_close")) if index >= 20 else None
        ret20 = (
            round((close / prior20 - 1.0) * 100.0, 4)
            if close is not None and prior20 is not None and prior20 > 0 else None
        )
        daily_returns = []
        if index >= 60:
            for j in range(index - 59, index + 1):
                p0 = _number(bars[j - 1].get("adj_close"))
                p1 = _number(bars[j].get("adj_close"))
                if p0 is not None and p1 is not None and p0 > 0:
                    daily_returns.append((p1 / p0 - 1.0) * 100.0)
        vol60 = round(pstdev(daily_returns), 4) if len(daily_returns) == 60 else None
        age_days = None
        try:
            ipo = date.fromisoformat(str(ipo_date)[:10])
            asof = date.fromisoformat(str(bar.get("date") or "")[:10])
            age_days = (asof - ipo).days
            if age_days < 0:
                age_days = None
        except (TypeError, ValueError):
            pass
        rows.append({
            "date": str(bar.get("date") or "")[:10],
            "close": close,
            "ret60_pct": ret60,
            "ret20_pct": ret20,
            "volatility60_pct": vol60,
            "listing_age_days": age_days,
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
                    "snapshot_ret60_pct": rows[snapshot_index]["ret60_pct"],
                    "snapshot_ret20_pct": rows[snapshot_index]["ret20_pct"],
                    "snapshot_volatility60_pct": rows[snapshot_index]["volatility60_pct"],
                    "snapshot_listing_age_days": rows[snapshot_index]["listing_age_days"],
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

    daily_observations = []
    for index, row in enumerate(rows):
        daily_observations.append({
            "date": row["date"],
            "ret60_pct": row["ret60_pct"],
            "ret20_pct": row["ret20_pct"],
            "volatility60_pct": row["volatility60_pct"],
            "listing_age_days": row["listing_age_days"],
            "forward_close_returns_pct": {
                str(h): _forward_return(bars, index, h)
                for h in OUTCOME_HORIZONS
            },
        })

    return {
        "code": code,
        "tradable_sessions": len(bars),
        "scan_start": bars[0].get("date") if bars else None,
        "scan_end": bars[-1].get("date") if bars else None,
        "event_count": len(event_records),
        "events": event_records,
        # Internal-only cross-sectional matching input; removed before JSON output.
        "daily_observations": daily_observations,
    }


def _metric(evidence: Dict[str, Any], section: str, key: str) -> Optional[float]:
    return _number(((evidence.get(section) or {}).get(key)))


def summarize_pilot(
    stock_reports: List[Dict[str, Any]], pre_threshold_only: bool = False
) -> Dict[str, Any]:
    summary: Dict[str, Any] = {}
    for window in WINDOWS:
        snapshots = []
        for stock in stock_reports:
            for event in stock.get("events", []):
                snap = (event.get("pre_event_snapshots") or {}).get(str(window)) or {}
                if snap.get("status") == "AVAILABLE":
                    if pre_threshold_only:
                        prior_ret = _number(
                            ((snap.get("features") or {}).get("snapshot_ret60_pct"))
                        )
                        if prior_ret is None or prior_ret >= 30.0:
                            continue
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
            "interpretation": "Descriptive statistics for all retrospective event snapshots, including snapshots already at/after the 30% threshold; not a pre-event prediction test and not a trade simulation.",
        }
    return summary



def technical_feature_vector(evidence: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Compact point-in-time feature vector; null means unavailable, never zero."""
    bands = [b for b in (evidence.get("consolidation_duration_sensitivity") or {}).values() if (b.get("sessions") or 0) >= 60]
    amount = [_number(b.get("amount_late_vs_early_ratio")) for b in bands]
    turnover = [_number(b.get("turnover_late_vs_early_ratio")) for b in bands]
    amount = [v for v in amount if v is not None]
    turnover = [v for v in turnover if v is not None]
    return {
        "volatility_ratio": _metric(evidence, "volatility", "recent_to_prior_volatility_ratio"),
        "higher_low_pct": _metric(evidence, "downside_exhaustion", "recent_20d_low_vs_prior_60d_low_pct"),
        "close_vs_ma20_pct": _metric(evidence, "trend_recovery", "close_vs_ma20_pct"),
        "close_vs_prior_60d_high_pct": _metric(evidence, "breakout", "close_vs_prior_60d_high_pct"),
        "amount_late_vs_early_ratio": median(amount) if amount else None,
        "turnover_late_vs_early_ratio": median(turnover) if turnover else None,
    }


def summarize_feature_vectors(vectors: List[Dict[str, Optional[float]]]) -> Dict[str, Any]:
    rules = {
        "volatility_ratio": lambda v: v < 1.0,
        "higher_low_pct": lambda v: v > 1.0,
        "close_vs_ma20_pct": lambda v: v > 0,
        "close_vs_prior_60d_high_pct": lambda v: v > 0,
        "amount_late_vs_early_ratio": lambda v: v < 1.0,
        "turnover_late_vs_early_ratio": lambda v: v < 1.0,
    }
    descriptions = {
        "volatility_ratio": "<1.0 (volatility contraction)",
        "higher_low_pct": ">1.0%",
        "close_vs_ma20_pct": ">0%",
        "close_vs_prior_60d_high_pct": ">0% (prior 60-session high breakout)",
        "amount_late_vs_early_ratio": "<1.0",
        "turnover_late_vs_early_ratio": "<1.0",
    }
    result = {}
    for key, favorable in rules.items():
        values = [_number(row.get(key)) for row in vectors]
        values = [v for v in values if v is not None]
        result[key] = {
            "available": len(values),
            "median": round(median(values), 4) if values else None,
            "favorable_count": sum(favorable(v) for v in values),
            "favorable_rate_pct": round(sum(favorable(v) for v in values) / len(values) * 100, 2) if values else None,
            "favorable_rule": descriptions[key],
        }
    return result


def build_same_date_technical_feature_comparison(
    matched: Dict[str, List[Dict[str, Any]]]
) -> Dict[str, Any]:
    """Compare features using only each stock's bars available by the matched date."""
    bars_by_code: Dict[str, List[Dict[str, Any]]] = {}
    index_by_code_date: Dict[tuple, int] = {}
    for rows in matched.values():
        for row in rows:
            for control in row.get("controls", []):
                code = control["code"]
                if code in bars_by_code:
                    continue
                raw = load_stock_bars(code, baostock_dir=DEFAULT_BAOSTOCK_DIR, cache_dir=DEFAULT_CACHE_DIR)
                bars = [b for b in raw if str(b.get("tradestatus") or "").strip() == "1" and (_number(b.get("adj_close")) or 0) > 0]
                bars.sort(key=lambda b: str(b.get("date") or ""))
                bars_by_code[code] = bars
                for i, bar in enumerate(bars):
                    index_by_code_date[(code, str(bar.get("date") or "")[:10])] = i

    output = {}
    for window, rows in matched.items():
        event_vectors, control_vectors = [], []
        missing = 0
        for row in rows:
            if row.get("event_technical_features"):
                event_vectors.append(row["event_technical_features"])
            for control in row.get("controls", []):
                code, date = control["code"], row["snapshot_date"]
                idx = index_by_code_date.get((code, date))
                bars = bars_by_code.get(code, [])
                if idx is None:
                    missing += 1
                    continue
                prefix = bars[max(0, idx - 500):idx + 1]
                evidence = compute_technical_path_evidence(prefix, date)
                control_vectors.append(technical_feature_vector(evidence))
        output[window] = {
            "event_group": summarize_feature_vectors(event_vectors),
            "same_date_matched_controls": summarize_feature_vectors(control_vectors),
            "event_snapshot_count": len(event_vectors),
            "control_snapshot_count": len(control_vectors),
            "control_feature_unavailable_count": missing,
            "feature_rules": "Computed strictly from bars dated on or before the exact snapshot date; missing fields excluded from denominators.",
        }
    return output



def build_same_date_controls(
    stock_reports: List[Dict[str, Any]], max_controls: int = 3
) -> Dict[str, Any]:
    """Outcome-blind same-session controls matched on prior 60-session return.

    A control must have an observation on the exact event snapshot date, a valid
    prior 60-session return below the 30% event threshold, and sufficient history.
    Selection uses only the prior return distance and deterministic code ordering;
    forward returns are read only after controls have been selected.
    """
    by_date: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for stock in stock_reports:
        for obs in stock.get("daily_observations", []):
            if obs.get("ret60_pct") is not None:
                by_date[obs["date"]].append({
                    "code": stock["code"],
                    "ret60_pct": obs["ret60_pct"],
                    "ret20_pct": _number(obs.get("ret20_pct")),
                    "volatility60_pct": _number(obs.get("volatility60_pct")),
                    "listing_age_days": _number(obs.get("listing_age_days")),
                    "forward_close_returns_pct": obs.get("forward_close_returns_pct", {}),
                })

    paired: Dict[str, List[Dict[str, Any]]] = {str(w): [] for w in WINDOWS}
    snapshot_counts = {
        str(w): {
            "available": 0,
            "below_event_threshold": 0,
            "already_at_or_above_event_threshold": 0,
            "no_same_date_controls": 0,
        }
        for w in WINDOWS
    }
    for stock in stock_reports:
        for event in stock.get("events", []):
            for window in WINDOWS:
                snap = (event.get("pre_event_snapshots") or {}).get(str(window)) or {}
                if snap.get("status") != "AVAILABLE":
                    continue
                date = snap.get("snapshot_date")
                target_ret = _number(
                    ((snap.get("features") or {}).get("snapshot_ret60_pct"))
                )
                if not date or target_ret is None:
                    continue
                counts = snapshot_counts[str(window)]
                counts["available"] += 1
                # A snapshot already at the retrospective event threshold is not
                # genuinely pre-acceleration and must not enter the predictor test.
                if target_ret >= 30.0:
                    counts["already_at_or_above_event_threshold"] += 1
                    continue
                counts["below_event_threshold"] += 1
                eligible = [
                    candidate for candidate in by_date.get(date, [])
                    if candidate["code"] != stock["code"]
                    and candidate["ret60_pct"] < 30.0
                ]
                target_features = {
                    "ret60_pct": target_ret,
                    "ret20_pct": _number(((snap.get("features") or {}).get("snapshot_ret20_pct"))),
                    "volatility60_pct": _number(((snap.get("features") or {}).get("snapshot_volatility60_pct"))),
                    "listing_age_log": (
                        math.log1p(_number(((snap.get("features") or {}).get("snapshot_listing_age_days"))))
                        if _number(((snap.get("features") or {}).get("snapshot_listing_age_days"))) is not None
                        and _number(((snap.get("features") or {}).get("snapshot_listing_age_days"))) >= 0
                        else None
                    ),
                }
                candidate_features = []
                for candidate in eligible:
                    values = {
                        "ret60_pct": candidate["ret60_pct"],
                        "ret20_pct": candidate.get("ret20_pct"),
                        "volatility60_pct": candidate.get("volatility60_pct"),
                        "listing_age_log": (
                            math.log1p(candidate["listing_age_days"])
                            if candidate.get("listing_age_days") is not None
                            and candidate["listing_age_days"] >= 0 else None
                        ),
                    }
                    candidate_features.append((candidate, values))
                floors = {
                    "ret60_pct": 5.0,
                    "ret20_pct": 5.0,
                    "volatility60_pct": 1.0,
                    "listing_age_log": 0.35,
                }
                scales = {}
                for key, floor in floors.items():
                    vals = [values[key] for _, values in candidate_features if values.get(key) is not None]
                    if vals:
                        center = median(vals)
                        mad = median([abs(value - center) for value in vals])
                        scales[key] = max(1.4826 * mad, floor)
                scored = []
                for candidate, values in candidate_features:
                    distances = [
                        abs(values[key] - target_features[key]) / scales[key]
                        for key in scales
                        if values.get(key) is not None and target_features.get(key) is not None
                    ]
                    # At least the same-session 60-session return must match. If
                    # auxiliary fields are missing in a test/legacy input, this is
                    # explicitly recorded as a one-dimensional fallback.
                    if not distances:
                        continue
                    distance = math.sqrt(sum(value * value for value in distances) / len(distances))
                    scored.append((distance, -len(distances), candidate["code"], candidate, len(distances)))
                scored.sort(key=lambda item: (item[0], item[1], item[2]))
                chosen = [
                    (candidate, distance, dimensions)
                    for distance, _, _, candidate, dimensions in scored[:max_controls]
                ]
                if not chosen:
                    counts["no_same_date_controls"] += 1
                    continue
                paired[str(window)].append({
                    "event_code": stock["code"],
                    "event_candidate_id": event.get("candidate_id"),
                    "snapshot_date": date,
                    "event_prior_ret60_pct": target_ret,
                    "event_forward_returns_pct": snap.get("forward_close_returns_pct") or {},
                    "event_technical_features": technical_feature_vector(
                        ((snap.get("features") or {}).get("technical_path_evidence") or {})
                    ),
                    "controls": [
                        {
                            "code": item["code"],
                            "prior_ret60_pct": item["ret60_pct"],
                            "matching_distance": round(distance, 4),
                            "matching_dimensions": dimensions,
                            "matching_features": {
                                "ret20_pct": item.get("ret20_pct"),
                                "volatility60_pct": item.get("volatility60_pct"),
                                "listing_age_days": item.get("listing_age_days"),
                            },
                            "forward_close_returns_pct": item["forward_close_returns_pct"],
                        }
                        for item, distance, dimensions in chosen
                    ],
                })

    summary = {}
    for window, rows in paired.items():
        horizons = {}
        for horizon in OUTCOME_HORIZONS:
            event_values, control_values, paired_diffs = [], [], []
            event_positive, control_positive = 0, 0
            for row in rows:
                event_value = _number((row.get("event_forward_returns_pct") or {}).get(str(horizon)))
                control_values_for_pair = [
                    _number((c.get("forward_close_returns_pct") or {}).get(str(horizon)))
                    for c in row["controls"]
                ]
                control_values_for_pair = [v for v in control_values_for_pair if v is not None]
                if event_value is None or not control_values_for_pair:
                    continue
                control_median = median(control_values_for_pair)
                event_values.append(event_value)
                control_values.append(control_median)
                paired_diffs.append(event_value - control_median)
                event_positive += event_value > 0
                control_positive += control_median > 0
            horizons[str(horizon)] = {
                "matched_event_snapshots": len(event_values),
                "event_forward_median_pct": round(median(event_values), 4) if event_values else None,
                "control_forward_median_pct": round(median(control_values), 4) if control_values else None,
                "paired_event_minus_control_median_pct": round(median(paired_diffs), 4) if paired_diffs else None,
                "event_positive_rate_pct": round(event_positive / len(event_values) * 100, 2) if event_values else None,
                "control_positive_rate_pct": round(control_positive / len(control_values) * 100, 2) if control_values else None,
            }
        control_uses = [
            (control["code"], row["snapshot_date"])
            for row in rows
            for control in row["controls"]
        ]
        unique_control_stock_dates = set(control_uses)
        control_counts = [len(row["controls"]) for row in rows]
        summary[window] = {
            "snapshot_eligibility": snapshot_counts[window],
            "matched_event_snapshots": len(rows),
            "matched_events_with_three_controls": sum(count >= 3 for count in control_counts),
            "controls_per_event": {
                "min": min(control_counts) if control_counts else 0,
                "median": round(median(control_counts), 2) if control_counts else 0,
                "max": max(control_counts) if control_counts else 0,
            },
            "unique_control_stock_count": len({code for code, _ in control_uses}),
            "unique_control_stock_date_pairs": len(unique_control_stock_dates),
            "reused_control_stock_date_uses": len(control_uses) - len(unique_control_stock_dates),
            "outcomes": horizons,
            "selection_rule": "exact same trading date; exclude target stock and controls already at/above the 30% prior-60-session retrospective threshold; rank controls by robust-scaled distance on prior 60-session return, prior 20-session return, prior 60-session realized volatility and log listing age where available; missing dimensions are omitted rather than imputed; deterministic code tie-break; no forward outcome used in selection",
        }
    # Keep the event-level pairs available to the feature comparison stage.
    # The caller removes this internal payload before writing the public report.
    summary["_matched_rows"] = paired
    return summary



def summarize_stock_balanced_matched_outcomes(
    matched: Dict[str, List[Dict[str, Any]]]
) -> Dict[str, Any]:
    """Give each event stock and each control stock equal weight.

    Within each stock, repeated event/control appearances are reduced to a
    median first. The paired difference is also reduced within event stock.
    """
    result: Dict[str, Any] = {}
    for window, rows in matched.items():
        event_by_horizon: Dict[str, Dict[str, List[float]]] = {
            str(h): defaultdict(list) for h in OUTCOME_HORIZONS
        }
        control_by_horizon: Dict[str, Dict[str, List[float]]] = {
            str(h): defaultdict(list) for h in OUTCOME_HORIZONS
        }
        paired_diff_by_horizon: Dict[str, Dict[str, List[float]]] = {
            str(h): defaultdict(list) for h in OUTCOME_HORIZONS
        }
        for row in rows:
            event_code = str(row.get("event_code") or "")
            if not event_code:
                continue
            for horizon in OUTCOME_HORIZONS:
                key = str(horizon)
                event_value = _number(
                    (row.get("event_forward_returns_pct") or {}).get(key)
                )
                control_values = []
                for control in row.get("controls") or []:
                    control_code = str(control.get("code") or "")
                    value = _number(
                        (control.get("forward_close_returns_pct") or {}).get(key)
                    )
                    if control_code and value is not None:
                        control_by_horizon[key][control_code].append(value)
                        control_values.append(value)
                if event_value is not None:
                    event_by_horizon[key][event_code].append(event_value)
                    if control_values:
                        paired_diff_by_horizon[key][event_code].append(
                            event_value - median(control_values)
                        )

        horizon_result = {}
        for horizon in map(str, OUTCOME_HORIZONS):
            def stock_summary(by_stock: Dict[str, List[float]]) -> Dict[str, Any]:
                stock_medians = {
                    code: median(values) for code, values in by_stock.items() if values
                }
                values = list(stock_medians.values())
                return {
                    "stocks": len(values),
                    "median_of_stock_medians": round(median(values), 4) if values else None,
                    "positive_stock_rate_pct": round(
                        sum(value > 0 for value in values) / len(values) * 100.0, 2
                    ) if values else None,
                }

            horizon_result[horizon] = {
                "event_stocks_equal_weight": stock_summary(event_by_horizon[horizon]),
                "control_stocks_equal_weight": stock_summary(control_by_horizon[horizon]),
                "paired_event_minus_control_equal_weight": stock_summary(
                    paired_diff_by_horizon[horizon]
                ),
            }
        result[window] = {
            "matched_event_snapshots": len(rows),
            "outcomes": horizon_result,
            "aggregation_rule": (
                "Median repeated observations within each stock first, then equal-weight "
                "stocks; paired differences are first reduced within event stock."
            ),
        }
    return result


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
        ipo_date = (master["records"].get(code) or {}).get("ipoDate")
        reports.append(audit_stock(code, bars, ipo_date=ipo_date))

    # Build exact-date matched controls while daily histories are still in memory.
    same_date_controls = build_same_date_controls(reports)
    matched_rows = same_date_controls.pop("_matched_rows")
    same_date_technical_features = build_same_date_technical_feature_comparison(matched_rows)
    for report in reports:
        report.pop("daily_observations", None)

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
        "aggregate_strictly_pre_threshold_snapshots": summarize_pilot(
            reports, pre_threshold_only=True
        ),
        "same_date_matched_control_analysis": same_date_controls,
        "same_date_matched_control_stock_balanced_analysis": summarize_stock_balanced_matched_outcomes(matched_rows),
        "same_date_matched_technical_feature_comparison": same_date_technical_features,
        "limitations": [
            "Stratified pilot sample only; not the complete 5,568-security universe.",
            "Acceleration episodes are retrospective 60-session return clusters, not exact launch dates.",
            "Same-date controls are matched on prior 60-session and 20-session returns, 60-session realized volatility and listing age where available; industry and market-cap matching remain unavailable in this pilot.",
            "Same-date control comparisons are observational and may contain repeated control stocks across event snapshots.",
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
