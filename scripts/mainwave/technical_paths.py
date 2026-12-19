"""Multi-path technical evidence for causal main-wave research.

This module deliberately emits continuous measurements, not a single pass/fail gate.
All windows are measured in trading sessions and all inputs are restricted to as-of data.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Dict, List, Optional


def _valid_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def compute_technical_path_evidence(
    bars: List[Dict[str, Any]], asof_date: str
) -> Dict[str, Any]:
    """Return interpretable, non-gating evidence for several technical paths."""
    causal = [
        row for row in bars
        if str(row.get("date") or "")[:10] <= str(asof_date)[:10]
        and str(row.get("tradestatus") or "").strip() == "1"
        and (_valid_number(row.get("adj_close")) or 0) > 0
    ]
    causal.sort(key=lambda row: str(row.get("date") or ""))
    closes = [_valid_number(row.get("adj_close")) for row in causal]
    highs = [_valid_number(row.get("adj_high")) for row in causal]
    lows = [_valid_number(row.get("adj_low")) for row in causal]
    if not causal:
        return {"status": "NOT_AVAILABLE", "asof_date": str(asof_date)[:10],
                "reason": "no_causal_tradable_bars", "path_scores": None}

    def mean(values: List[float]) -> Optional[float]:
        return sum(values) / len(values) if values else None

    def pct_change(new: Optional[float], old: Optional[float]) -> Optional[float]:
        if new is None or old is None or old <= 0:
            return None
        return round((new / old - 1.0) * 100.0, 3)

    windows: Dict[str, Any] = {}
    for n in (60, 120, 250, 500):
        if len(causal) < n:
            windows[f"{n}d"] = {"available": False, "sessions": len(causal)}
            continue
        wh = highs[-n:]
        wl = lows[-n:]
        if any(x is None or x <= 0 for x in wh + wl):
            windows[f"{n}d"] = {"available": False, "sessions": n, "reason": "INCOMPLETE_HIGH_LOW_DATA"}
            continue
        lo, hi = min(wl), max(wh)
        windows[f"{n}d"] = {
            "available": True,
            "sessions": n,
            "range_width_pct": round((hi / lo - 1.0) * 100.0, 3),
            "close_position_pct": round((closes[-1] - lo) / (hi - lo) * 100.0, 3) if hi > lo else None,
        }

    returns: List[float] = []
    for prev, curr in zip(closes, closes[1:]):
        if prev and curr is not None and prev > 0:
            returns.append((curr / prev - 1.0) * 100.0)
    recent20 = returns[-20:]
    prior60 = returns[-80:-20] if len(returns) >= 80 else []
    vol20 = statistics.pstdev(recent20) if len(recent20) >= 2 else None
    vol_prior60 = statistics.pstdev(prior60) if len(prior60) >= 2 else None
    vol_ratio = (vol20 / vol_prior60) if vol20 is not None and vol_prior60 and vol_prior60 > 0 else None

    def trailing_drawdown(n: int) -> Optional[float]:
        if len(causal) < n:
            return None
        # Missing/invalid highs are unavailable evidence, not an empty max().
        valid_highs = highs[-n:]
        if any(x is None or x <= 0 for x in valid_highs):
            return None
        peak = max(valid_highs)
        return pct_change(closes[-1], peak)

    def average(values: List[Optional[float]]) -> Optional[float]:
        clean = [x for x in values if x is not None]
        return mean(clean)

    ma20 = average(closes[-20:]) if len(closes) >= 20 else None
    ma60 = average(closes[-60:]) if len(closes) >= 60 else None
    prior_ma20 = average(closes[-40:-20]) if len(closes) >= 40 else None
    ma20_slope = pct_change(ma20, prior_ma20)

    low_structure = None
    if len(causal) >= 80:
        prior_lows = lows[-80:-20]
        recent_lows = lows[-20:]
        if all(x is not None and x > 0 for x in prior_lows + recent_lows):
            low_structure = round((min(recent_lows) / min(prior_lows) - 1.0) * 100.0, 3)

    breakout_margin = None
    if len(causal) >= 61:
        prior_highs = highs[-61:-1]
        if all(x is not None and x > 0 for x in prior_highs):
            breakout_margin = pct_change(closes[-1], max(prior_highs))

    ret = {}
    for n in (20, 60, 120, 250):
        ret[f"return_{n}d_pct"] = pct_change(closes[-1], closes[-(n + 1)]) if len(closes) > n else None

    # Measure both the current run and the completed base before today's session.
    # The prior-session view preserves a long base on the exact breakout day.
    def measure_consolidation_duration(end_exclusive: int) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        for band in (10, 15, 20, 30):
            lo, hi, count = float("inf"), float("-inf"), 0
            start_idx = end_exclusive
            for idx in range(end_exclusive - 1, max(-1, end_exclusive - 501), -1):
                h, l = highs[idx], lows[idx]
                if h is None or l is None or h <= 0 or l <= 0:
                    break
                next_lo, next_hi = min(lo, l), max(hi, h)
                if (next_hi / next_lo - 1.0) * 100.0 > band:
                    break
                lo, hi, count, start_idx = next_lo, next_hi, count + 1, idx
            metrics: Dict[str, Any] = {
                "sessions": count,
                "start_date": causal[start_idx].get("date") if count else None,
                "end_date": causal[end_exclusive - 1].get("date") if count else None,
                "range_width_pct": round((hi / lo - 1.0) * 100.0, 3) if count and lo > 0 else None,
                "cap_sessions": 500,
            }
            if count >= 20:
                split = start_idx + count // 2
                early, late = causal[start_idx:split], causal[split:end_exclusive]
                early_amount = [v for v in (_valid_number(x.get("amount")) for x in early) if v is not None and v > 0]
                late_amount = [v for v in (_valid_number(x.get("amount")) for x in late) if v is not None and v > 0]
                early_turn = [v for v in (_valid_number(x.get("turn")) for x in early) if v is not None]
                late_turn = [v for v in (_valid_number(x.get("turn")) for x in late) if v is not None]
                early_lows = [v for v in lows[start_idx:split] if v is not None]
                late_lows = [v for v in lows[split:end_exclusive] if v is not None]
                early_ret = [(closes[i] / closes[i-1] - 1.0) * 100.0 for i in range(max(1, start_idx + 1), split) if closes[i] is not None and closes[i-1] is not None and closes[i-1] > 0]
                late_ret = [(closes[i] / closes[i-1] - 1.0) * 100.0 for i in range(max(split, 1), end_exclusive) if closes[i] is not None and closes[i-1] is not None and closes[i-1] > 0]
                early_amount_mean = mean(early_amount) if len(early_amount) == len(early) else None
                late_amount_mean = mean(late_amount) if len(late_amount) == len(late) else None
                early_turn_mean = mean(early_turn) if len(early_turn) == len(early) else None
                late_turn_mean = mean(late_turn) if len(late_turn) == len(late) else None
                early_vol = statistics.pstdev(early_ret) if len(early_ret) >= 2 else None
                late_vol = statistics.pstdev(late_ret) if len(late_ret) >= 2 else None
                metrics.update({
                    "amount_late_vs_early_ratio": round(late_amount_mean / early_amount_mean, 4) if late_amount_mean is not None and early_amount_mean is not None and early_amount_mean > 0 else None,
                    "turnover_late_vs_early_ratio": round(late_turn_mean / early_turn_mean, 4) if late_turn_mean is not None and early_turn_mean is not None and early_turn_mean > 0 else None,
                    "late_low_vs_early_low_pct": pct_change(min(late_lows), min(early_lows)) if late_lows and early_lows else None,
                    "late_vs_early_return_volatility_ratio": round(late_vol / early_vol, 4) if late_vol is not None and early_vol is not None and early_vol > 0 else None,
                    "amount_metrics_status": "AVAILABLE" if early_amount_mean is not None and late_amount_mean is not None else "NOT_AVAILABLE_INCOMPLETE_OR_INVALID_AMOUNT",
                    "turnover_metrics_status": "AVAILABLE" if early_turn_mean is not None and late_turn_mean is not None else "NOT_AVAILABLE_INCOMPLETE_OR_INVALID_TURNOVER",
                })
            else:
                metrics["metrics_status"] = "INSUFFICIENT_CONSOLIDATION_HISTORY"
            result[f"{band}pct"] = metrics
        return result

    consolidation_duration = measure_consolidation_duration(len(causal))
    prior_consolidation_duration = measure_consolidation_duration(max(0, len(causal) - 1))

    return {
        "status": "AVAILABLE",
        "asof_date": str(asof_date)[:10],
        "sessions_available": len(causal),
        "consolidation_windows": windows,
        "consolidation_duration_sensitivity": consolidation_duration,
        "prior_consolidation_duration_sensitivity": prior_consolidation_duration,
        "volatility": {
            "recent_20d_return_std_pct": round(vol20, 4) if vol20 is not None else None,
            "prior_60d_return_std_pct": round(vol_prior60, 4) if vol_prior60 is not None else None,
            "recent_to_prior_volatility_ratio": round(vol_ratio, 4) if vol_ratio is not None else None,
        },
        "downside_exhaustion": {
            "drawdown_from_60d_high_pct": trailing_drawdown(60),
            "drawdown_from_120d_high_pct": trailing_drawdown(120),
            "recent_20d_low_vs_prior_60d_low_pct": low_structure,
        },
        "trend_recovery": {
            "close_vs_ma20_pct": pct_change(closes[-1], ma20),
            "close_vs_ma60_pct": pct_change(closes[-1], ma60),
            "ma20_vs_prior_ma20_pct": ma20_slope,
        },
        "breakout": {
            "close_vs_prior_60d_high_pct": breakout_margin,
        },
        "returns": ret,
        "interpretation": (
            "Continuous path evidence only; no single path is required, no total score or trade signal is produced. "
            "Windows are trading sessions. Missing history remains unavailable, not zero."
        ),
    }
