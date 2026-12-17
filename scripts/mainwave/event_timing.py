"""Point-in-time event/price timing research. Descriptive research only; never a trade signal."""
from __future__ import annotations

from collections import defaultdict
from bisect import bisect_left, bisect_right
import random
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
    episode_active = False
    inactive_streak = 0
    for i in range(min_i, len(ordered)):
        prior_close = closes[i - momentum_window]
        momentum = (closes[i] / prior_close - 1.0) * 100.0 if prior_close > 0 else 0.0
        prior_high = max(highs[i - lookback:i])
        qualifies = momentum >= min_momentum_pct and closes[i] > prior_high
        if qualifies:
            if not episode_active:
                launches.append({
                    "date": str(ordered[i]["date"])[:10],
                    "close": closes[i],
                    "momentum_20d_pct": round(momentum, 4),
                    "breakout_over_prior_60d_high": True,
                    "rule": f"ret{momentum_window}>={min_momentum_pct}% and close>prior{lookback}d_high",
                })
            episode_active = True
            inactive_streak = 0
        elif episode_active:
            inactive_streak += 1
            if inactive_streak >= momentum_window:
                episode_active = False
                inactive_streak = 0
    return launches


def _nearest_launch_gap(
    event_date: date, dates: Sequence[date], launches: Sequence[Dict[str, Any]], max_distance: int = 60
) -> Optional[Dict[str, Any]]:
    """Return prior and subsequent launch episodes separately using indexed sessions."""
    if not dates or not launches:
        return None
    # Date-only public disclosures have no reliable intraday timestamp; use the next session.
    event_idx = bisect_right(dates, event_date)
    if event_idx >= len(dates):
        return None
    date_to_idx = {d: i for i, d in enumerate(dates)}
    indexed = sorted(
        (date_to_idx[ld], launch) for launch in launches
        if (ld := _d(launch.get("date"))) in date_to_idx
    )
    launch_indices = [x[0] for x in indexed]
    pos = bisect_left(launch_indices, event_idx)
    prior = indexed[pos - 1] if pos > 0 else None
    following = indexed[pos] if pos < len(indexed) else None
    if prior and event_idx - prior[0] > max_distance:
        prior = None
    if following and following[0] - event_idx > max_distance:
        following = None
    if not prior and not following:
        return None
    candidates = []
    if prior:
        candidates.append((event_idx - prior[0], prior[0] - event_idx, prior[1]))
    if following:
        candidates.append((following[0] - event_idx, following[0] - event_idx, following[1]))
    _, gap, nearest = min(candidates, key=lambda x: x[0])
    return {
        "launch_date": nearest["date"],
        "launch_gap_trading_days": gap,
        "prior_launch_date": prior[1]["date"] if prior else None,
        "prior_launch_gap_trading_days": prior[0] - event_idx if prior else None,
        "next_launch_date": following[1]["date"] if following else None,
        "next_launch_gap_trading_days": following[0] - event_idx if following else None,
        "launch_rule": nearest.get("rule"),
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
    blocked = {"missing_public_date": 0, "missing_source_url": 0, "public_date_after_price_data": 0, "no_post_disclosure_session": 0, "incomplete_forward_horizon": 0, "no_nearby_launch": 0}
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
        event_idx = bisect_right(dates, public_d)
        if event_idx >= len(dates):
            blocked["no_post_disclosure_session"] += 1
            continue
        gap_info = _nearest_launch_gap(public_d, dates, launches, max_launch_distance)
        if not gap_info:
            gap_info = {
                "launch_date": None, "launch_gap_trading_days": None,
                "prior_launch_date": None, "prior_launch_gap_trading_days": None,
                "next_launch_date": None, "next_launch_gap_trading_days": None,
                "launch_rule": None,
            }
        if event_idx + max_launch_distance >= len(dates):
            blocked["incomplete_forward_horizon"] += 1
            continue
        if gap_info.get("launch_date") is None:
            blocked["no_nearby_launch"] += 1
        # The usable session is the first session AFTER disclosure. All pre-event
        # features must end at the preceding close, never at that first usable session.
        pre_end_idx = event_idx - 1
        pre_returns = {}
        for n in (5, 10, 20, 60):
            start_idx = pre_end_idx - n
            pre_returns[f"pre_{n}d_return_pct"] = (
                _pct(closes[start_idx], closes[pre_end_idx]) if start_idx >= 0 else None
            )
        # Share of the 60-session baseline-to-future-peak move already realized
        # by the last close available BEFORE the public disclosure.
        share = None
        if pre_end_idx >= 60 and event_idx + 60 < len(ordered):
            baseline = closes[pre_end_idx - 60]
            realized = closes[pre_end_idx]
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
            "analysis_start_date": dates[event_idx].isoformat(),
            "occurred_date": occurrence_d.isoformat() if occurrence_d else None,
            "occurrence_to_public_calendar_days": (public_d - occurrence_d).days if occurrence_d else None,
            "title": str(ev.get("title") or "")[:180],
            "source_url": ev.get("source_url") or ev.get("url"),
            "evidence_grade": ev.get("evidence_grade") or ev.get("confidence_level"),
            **gap_info,
            "event_before_launch": gap_info.get("next_launch_gap_trading_days") is not None and gap_info.get("next_launch_gap_trading_days") >= 0,
            "event_match_status": "MATCHED_NEARBY_LAUNCH" if gap_info.get("launch_date") else "NO_NEARBY_LAUNCH",
            **pre_returns,
            "pre_event_move_share_of_60d_future_peak": share,
        })
    return {
        "schema_version": "event-timing-1.0",
        "research_only": True,
        "trade_signal": "NONE",
        "launch_definition": "first causal session with 20-session return >=15% and close above prior 60-session high",
        "alignment_rule": "date-only public disclosure is conservatively aligned to the next trading session because intraday/publication time is unavailable; non-trading dates also align forward; gap 0 means launch on the first eligible session after disclosure and counts as preceded",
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


def holm_adjust_p_values(p_values: Dict[str, float]) -> Dict[str, float]:
    """Holm-Bonferroni adjusted p-values for a predeclared family of tests."""
    valid = sorted(
        ((str(name), float(value)) for name, value in p_values.items() if value is not None),
        key=lambda item: item[1],
    )
    adjusted: Dict[str, float] = {}
    running_max = 0.0
    count = len(valid)
    for rank, (name, raw_p) in enumerate(valid):
        candidate = min(1.0, (count - rank) * raw_p)
        running_max = max(running_max, candidate)
        adjusted[name] = round(running_max, 4)
    return adjusted


def _cluster_event_indices(
    entries: Sequence[Tuple[str, int]],
    *,
    window_sessions: int,
    group_by_event_type: bool,
) -> List[Dict[str, Any]]:
    """Collapse overlapping disclosure windows to the earliest event per issuer episode."""
    ordered = sorted(entries, key=lambda item: ((item[0] if group_by_event_type else ""), item[1]))
    clusters: List[Dict[str, Any]] = []
    for kind, idx in ordered:
        key = kind if group_by_event_type else "ALL_EVENT_TYPES"
        if (
            clusters
            and clusters[-1]["cluster_key"] == key
            and idx - clusters[-1]["first_index"] <= window_sessions
        ):
            clusters[-1]["raw_event_count"] += 1
        else:
            clusters.append({
                "cluster_key": key,
                "event_type": key,
                "first_index": idx,
                "raw_event_count": 1,
            })
    return clusters


def summarize_placebo_controls(
    reports: Sequence[Dict[str, Any]],
    bars_by_code: Dict[str, Sequence[Dict[str, Any]]],
    *,
    permutations: int = 1000,
    seed: int = 20261216,
    horizon: int = 60,
    local_window: int = 252,
    event_exclusion: int = 5,
) -> Dict[str, Any]:
    """Compare real disclosures with seeded ticker-matched random trading dates.

    Random dates are sampled within +/- local_window sessions of each disclosure,
    excluding +/- event_exclusion sessions around real disclosures. Only dates with
    a complete forward horizon are eligible. This is a diagnostic, not causal proof.
    """
    rng = random.Random(seed)
    prepared: Dict[str, Dict[str, Any]] = {}
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for report in reports:
        code = str(report.get("code") or "")
        bars = bars_by_code.get(code) or []
        ordered, _, _, _ = _consistent_price_series(bars)
        dates = [_d(b["date"]) for b in ordered]
        if not dates:
            continue
        date_to_idx = {d: i for i, d in enumerate(dates)}
        launch_indices = sorted(
            date_to_idx[ld] for launch in report.get("launches", [])
            if (ld := _d(launch.get("date"))) in date_to_idx
        )
        prepared[code] = {"dates": dates, "launch_indices": launch_indices}
        event_indices = []
        for row in report.get("event_rows", []):
            public_d = _d(row.get("public_date"))
            if public_d:
                idx = bisect_right(dates, public_d)
                if idx < len(dates):
                    event_indices.append((str(row.get("event_type") or "UNCLASSIFIED"), idx))
        real_disclosure_indices = [idx for _, idx in event_indices]

        def add_episode_sample(kind: str, idx: int, raw_event_count: int) -> None:
            if idx < 60 or idx + horizon >= len(dates):
                return
            lo = max(60, idx - local_window)
            hi = min(len(dates) - horizon - 1, idx + local_window)
            candidates = [
                j for j in range(lo, hi + 1)
                if all(abs(j - real_idx) > event_exclusion for real_idx in real_disclosure_indices)
            ]
            if not candidates:
                return
            p = bisect_right(launch_indices, idx)
            has_next = p < len(launch_indices) and launch_indices[p] <= idx + horizon
            grouped[kind].append({
                "code": code,
                "candidates": candidates,
                "launch_indices": launch_indices,
                "real_has_next": has_next,
                "raw_event_count": raw_event_count,
            })

        for kind in sorted({kind for kind, _ in event_indices}):
            episodes = _cluster_event_indices(
                [(k, idx) for k, idx in event_indices if k == kind],
                window_sessions=60,
                group_by_event_type=True,
            )
            for episode in episodes:
                add_episode_sample(kind, episode["first_index"], episode["raw_event_count"])

        all_episodes = _cluster_event_indices(
            event_indices, window_sessions=60, group_by_event_type=False
        )
        for episode in all_episodes:
            add_episode_sample("ALL_EVENT_TYPES", episode["first_index"], episode["raw_event_count"])

    result: Dict[str, Any] = {}
    raw_p_values: Dict[str, float] = {}
    kinds = sorted(k for k in grouped if k != "ALL_EVENT_TYPES")
    for kind in kinds + ["ALL_EVENT_TYPES"]:
        samples = grouped.get(kind, [])
        by_code: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for sample in samples:
            by_code[sample["code"]].append(sample)
        if not samples:
            result[kind] = {"n_real_events_with_complete_horizon": 0, "n_issuers": 0,
                "event_weighted_real_next_launch_rate_pct": None, "real_next_launch_rate_pct": None,
                "placebo_mean_rate_pct": None, "placebo_p95_rate_pct": None,
                "empirical_p_value_real_ge_placebo": None, "permutations": permutations,
                "n_raw_events_in_complete_episodes": 0, "n_event_episodes_with_complete_horizon": 0}
            continue
        issuer_real_rates = [sum(x["real_has_next"] for x in rows) / len(rows) * 100.0 for rows in by_code.values()]
        real_rate = sum(issuer_real_rates) / len(issuer_real_rates)
        event_weighted_rate = sum(x["real_has_next"] for x in samples) / len(samples) * 100.0
        placebo_rates = []
        for _ in range(permutations):
            issuer_rates = []
            for issuer_samples in by_code.values():
                hits = 0
                for sample in issuer_samples:
                    candidate = rng.choice(sample["candidates"])
                    p = bisect_right(sample["launch_indices"], candidate)
                    if p < len(sample["launch_indices"]) and sample["launch_indices"][p] <= candidate + horizon:
                        hits += 1
                issuer_rates.append(hits / len(issuer_samples) * 100.0)
            placebo_rates.append(sum(issuer_rates) / len(issuer_rates))
        placebo_rates.sort()
        p95 = placebo_rates[min(len(placebo_rates) - 1, int(0.95 * len(placebo_rates)))]
        p_value = (1 + sum(x >= real_rate for x in placebo_rates)) / (len(placebo_rates) + 1)
        raw_p_values[kind] = p_value
        result[kind] = {
            "n_real_events_with_complete_horizon": len(samples), "n_event_episodes_with_complete_horizon": len(samples),
            "n_raw_events_in_complete_episodes": sum(x.get("raw_event_count", 1) for x in samples),
            "episode_cluster_window_trading_days": 60, "n_issuers": len(by_code),
            "event_weighted_real_next_launch_rate_pct": round(event_weighted_rate, 2),
            "real_next_launch_rate_pct": round(real_rate, 2),
            "placebo_mean_rate_pct": round(sum(placebo_rates) / len(placebo_rates), 2),
            "placebo_p95_rate_pct": round(p95, 2),
            "empirical_p_value_real_ge_placebo": round(p_value, 4), "permutations": permutations,
        }

    holm_adjusted = holm_adjust_p_values(raw_p_values)
    for kind, adjusted in holm_adjusted.items():
        result[kind]["empirical_p_value_holm_adjusted"] = adjusted
    return {
        "method": "collapse same-issuer disclosures with overlapping 60-session forward windows to the earliest disclosure episode; issuer-balanced ticker-matched random dates within +/-252 sessions; exclude +/-5 sessions around all raw disclosures; require complete 60-session forward horizon; each issuer receives equal weight",
        "multiple_testing_method": "Holm-Bonferroni across all event-type tests plus ALL_EVENT_TYPES; interpret adjusted p-values as exploratory because the pilot cases are selected and events within issuers may be dependent.",
        "number_of_hypotheses": len(raw_p_values),
        "seed": seed,
        "horizon_trading_days": horizon,
        "local_window_trading_days": local_window,
        "event_exclusion_trading_days": event_exclusion,
        "results": result,
        "caveat": "Exploratory placebo benchmark only; event dates are not randomized and this does not establish causality or trading profitability.",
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
        pct_before_next_conditional = round(sum(x >= 0 for x in next_gaps) / len(next_gaps) * 100, 2) if next_gaps else None
        # Primary lead-rate denominator includes every valid dated/source-backed event,
        # including those with no subsequent launch in the observation window.
        pct_before_next = round(sum(x >= 0 for x in next_gaps) / len(rows) * 100, 2) if rows else None
        out[kind] = {
            "n": len(rows),
            "n_events_with_any_nearby_launch": sum(1 for r in rows if r.get("event_match_status") != "NO_NEARBY_LAUNCH"),
            "n_events_without_nearby_launch": sum(1 for r in rows if r.get("event_match_status") == "NO_NEARBY_LAUNCH"),
            "n_with_subsequent_launch": len(next_gaps),
            "pct_disclosure_before_next_launch_among_all_valid_events": round(sum(x >= 0 for x in next_gaps) / len(rows) * 100, 2) if rows else None,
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
