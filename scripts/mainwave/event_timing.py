"""Point-in-time event/price timing research. Descriptive research only; never a trade signal."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


def _d(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or a <= 0:
        return None
    return round((b / a - 1.0) * 100.0, 4)


def _consistent_price_series(bars: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[float], List[float], str]:
    """Use one OHLC basis for the whole series; never mix adjusted and raw prices."""
    valid = [b for b in bars if _d(b.get("date"))]
    adjusted = all(
        b.get("adj_close") not in (None, "") and b.get("adj_high") not in (None, "")
        and float(b.get("adj_close") or 0) > 0 and float(b.get("adj_high") or 0) > 0
        for b in valid
    ) if valid else False
    raw = all(
        b.get("close") not in (None, "") and b.get("high") not in (None, "")
        and float(b.get("close") or 0) > 0 and float(b.get("high") or 0) > 0
        for b in valid
    ) if valid else False
    basis = "ADJUSTED" if adjusted else ("RAW" if raw else "INCOMPLETE_OHLC")
    if not (adjusted or raw):
        return [], [], [], basis
    ordered = sorted(valid, key=lambda x: str(x["date"])[:10])
    close_key, high_key = ("adj_close", "adj_high") if adjusted else ("close", "high")
    return ordered, [float(b[close_key]) for b in ordered], [float(b[high_key]) for b in ordered], basis


def detect_price_launch_dates(
    bars: Sequence[Dict[str, Any]],
    *,
    lookback: int = 60,
    momentum_window: int = 20,
    min_momentum_pct: float = 15.0,
) -> List[Dict[str, Any]]:
    """Causal launch label: momentum plus breakout, using a consistent OHLC basis."""
    ordered, closes, highs, _basis = _consistent_price_series(bars)
    launches: List[Dict[str, Any]] = []
    min_i = max(lookback, momentum_window)
    last_launch_idx: Optional[int] = None
    for i in range(min_i, len(ordered)):
        prior_close = closes[i - momentum_window]
        momentum = (closes[i] / prior_close - 1.0) * 100.0 if prior_close > 0 else 0.0
        prior_high = max(highs[i - lookback:i])
        if momentum >= min_momentum_pct and closes[i] > prior_high:
            # One episode is emitted; a new episode can arm only after a full
            # momentum window without another qualifying launch session.
            if last_launch_idx is not None and i - last_launch_idx < momentum_window:
                continue
            launches.append({
                "date": str(ordered[i]["date"])[:10],
                "close": closes[i],
                "momentum_20d_pct": round(momentum, 4),
                "breakout_over_prior_60d_high": True,
                "rule": f"ret{momentum_window}>={min_momentum_pct}% and close>prior{lookback}d_high",
            })
            last_launch_idx = i
    return launches


def _nearest_launch_gap(
    event_date: date, dates: Sequence[date], launches: Sequence[Dict[str, Any]], max_distance: int = 60
) -> Optional[Dict[str, Any]]:
    """Return prior and subsequent launch episodes separately; never hide a prior launch."""
    if not dates or not launches:
        return None
    event_idx = next((i for i, d in enumerate(dates) if d >= event_date), -1)
    if event_idx < 0:
        return None
    prior, following = [], []
    for launch in launches:
        ld = _d(launch.get("date"))
        if not ld:
            continue
        li = next((i for i, d in enumerate(dates) if d == ld), None)
        if li is None:
            continue
        gap = li - event_idx
        if gap < 0 and abs(gap) <= max_distance:
            prior.append((abs(gap), gap, launch))
        elif gap >= 0 and gap <= max_distance:
            following.append((gap, gap, launch))
    p = min(prior, key=lambda x: x[0]) if prior else None
    f = min(following, key=lambda x: x[0]) if following else None
    if not p and not f:
        return None
    # Keep legacy nearest fields for compatibility, but expose both directions explicitly.
    candidates = [x for x in (p, f) if x]
    _, gap, launch = min(candidates, key=lambda x: x[0])
    return {
        "launch_date": launch["date"],
        "launch_gap_trading_days": gap,
        "prior_launch_date": p[2]["date"] if p else None,
        "prior_launch_gap_trading_days": p[1] if p else None,
        "next_launch_date": f[2]["date"] if f else None,
        "next_launch_gap_trading_days": f[1] if f else None,
        "launch_rule": launch.get("rule"),
    }

def analyze_event_timing(
    events: Iterable[Dict[str, Any]],
    bars: Sequence[Dict[str, Any]],
    *,
    max_launch_distance: int = 60,
) -> Dict[str, Any]:
    """Align public disclosures to causal price-launch labels; event date is NOT substituted for public date."""
    ordered, closes, highs, price_basis = _consistent_price_series(bars)
    dates = [_d(b["date"]) for b in ordered]
    launches = detect_price_launch_dates(ordered)
    rows: List[Dict[str, Any]] = []
    blocked = {"missing_public_date": 0, "missing_source_url": 0, "public_date_after_price_data": 0, "no_nearby_launch": 0}
    for ev in events:
        public_d = _d(ev.get("public_date") or ev.get("published_date"))
        if not public_d:
            blocked["missing_public_date"] += 1
            continue
        if not ev.get("source_url") and not ev.get("url"):
            blocked["missing_source_url"] += 1
            continue
        if not dates or public_d > dates[-1]:
            blocked["public_date_after_price_data"] += 1
            continue
        gap_info = _nearest_launch_gap(public_d, dates, launches, max_launch_distance)
        if not gap_info:
            blocked["no_nearby_launch"] += 1
            gap_info = {
                "launch_date": None, "launch_gap_trading_days": None,
                "prior_launch_date": None, "prior_launch_gap_trading_days": None,
                "next_launch_date": None, "next_launch_gap_trading_days": None,
                "launch_rule": None,
            }
        event_idx = next((i for i, d in enumerate(dates) if d >= public_d), -1)
        if event_idx < 0:
            blocked["public_date_after_price_data"] += 1
            continue
        pre_returns = {}
        for n in (5, 10, 20, 60):
            pre_returns[f"pre_{n}d_return_pct"] = _pct(closes[event_idx - n], closes[event_idx]) if event_idx >= n else None
        # Share of the 60-session baseline-to-future-peak move already realized by public disclosure.
        share = None
        if event_idx >= 60 and event_idx + 60 < len(ordered):
            baseline = closes[event_idx - 60]
            realized = closes[event_idx]
            future_peak = max(highs[event_idx:event_idx + 61])
            total_gain = _pct(baseline, future_peak)
            pre_gain = _pct(baseline, realized)
            if total_gain is not None and total_gain > 0 and pre_gain is not None:
                share = round(pre_gain / total_gain, 4)
        occurrence_d = _d(ev.get("occurred_date") or ev.get("event_occurred_date"))
        rows.append({
            "code": ev.get("code"),
            "event_type": ev.get("event_type") or ev.get("source_type") or "UNCLASSIFIED",
            "public_date": public_d.isoformat(),
            "occurred_date": occurrence_d.isoformat() if occurrence_d else None,
            "occurrence_to_public_calendar_days": (public_d - occurrence_d).days if occurrence_d else None,
            "title": str(ev.get("title") or "")[:180],
            "source_url": ev.get("source_url") or ev.get("url"),
            "evidence_grade": ev.get("evidence_grade") or ev.get("confidence_level"),
            **gap_info,
            "event_before_launch": gap_info.get("next_launch_gap_trading_days") is not None and gap_info.get("next_launch_gap_trading_days") > 0,
            "event_match_status": "MATCHED_NEARBY_LAUNCH" if gap_info.get("launch_date") else "NO_NEARBY_LAUNCH",
            **pre_returns,
            "pre_event_move_share_of_60d_future_peak": share,
        })
    return {
        "schema_version": "event-timing-1.0",
        "research_only": True,
        "trade_signal": "NONE",
        "launch_definition": "first causal session with 20-session return >=15% and close above prior 60-session high",
        "alignment_rule": "public disclosure date; non-trading dates align to next session; positive gap means disclosure preceded launch",
        "max_launch_distance_trading_days": max_launch_distance,
        "events_input": len(rows) + sum(v for k, v in blocked.items() if k != "no_nearby_launch"),
        "eligible_event_count": len(rows),
        "matched_event_count": sum(1 for row in rows if row.get("event_match_status") != "NO_NEARBY_LAUNCH"),
        "blocked_counts": blocked,
        "price_basis": price_basis,
        "launch_count": len(launches),
        "launches": launches,
        "event_rows": rows,
    }


def summarize_event_timing(reports: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize forward and backward launch timing separately to avoid nearest-event sign bias."""
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for report in reports:
        for row in report.get("event_rows", []):
            grouped[str(row.get("event_type") or "UNCLASSIFIED")].append(row)
    out = {}
    for kind, rows in sorted(grouped.items()):
        next_gaps = [r["next_launch_gap_trading_days"] for r in rows if r.get("next_launch_gap_trading_days") is not None]
        # Legacy hand-built rows may contain only the signed nearest-gap field.
        next_gaps.extend(
            r["launch_gap_trading_days"] for r in rows
            if r.get("next_launch_gap_trading_days") is None
            and r.get("prior_launch_gap_trading_days") is None
            and r.get("launch_gap_trading_days") is not None
        )
        prior_gaps = [r["prior_launch_gap_trading_days"] for r in rows if r.get("prior_launch_gap_trading_days") is not None]
        shares = [r["pre_event_move_share_of_60d_future_peak"] for r in rows if r.get("pre_event_move_share_of_60d_future_peak") is not None]
        median_next = median(next_gaps) if next_gaps else None
        pct_before_next_conditional = round(sum(x > 0 for x in next_gaps) / len(next_gaps) * 100, 2) if next_gaps else None
        # Primary lead-rate denominator includes every valid dated/source-backed event,
        # including those with no subsequent launch in the observation window.
        pct_before_next = round(sum(x > 0 for x in next_gaps) / len(rows) * 100, 2) if rows else None
        out[kind] = {
            "n": len(rows),
            "n_events_with_any_nearby_launch": sum(1 for r in rows if r.get("event_match_status") != "NO_NEARBY_LAUNCH"),
            "n_events_without_nearby_launch": sum(1 for r in rows if r.get("event_match_status") == "NO_NEARBY_LAUNCH"),
            "n_with_subsequent_launch": len(next_gaps),
            "pct_disclosure_before_next_launch_among_all_valid_events": round(sum(x > 0 for x in next_gaps) / len(rows) * 100, 2) if rows else None,
            "median_days_from_disclosure_to_next_launch": median_next,
            "pct_disclosure_before_next_launch": pct_before_next,
            "pct_disclosure_before_next_launch_among_events_with_subsequent_launch": pct_before_next_conditional,
            # Backward-compatible alias now uses all valid events as denominator.
            "median_launch_gap_trading_days": median_next,
            "pct_disclosure_before_launch": pct_before_next,
            "n_with_prior_launch": len(prior_gaps),
            "median_days_since_prior_launch": median(prior_gaps) if prior_gaps else None,
            "median_pre_event_move_share": median(shares) if shares else None,
            "pre_event_share_observations": len(shares),
        }
    return out
