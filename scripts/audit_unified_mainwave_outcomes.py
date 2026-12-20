#!/usr/bin/env python3
"""Ex-post outcome audit for PIT unified main-wave candidates.

This module NEVER changes candidate generation. It reads already-generated
as-of observations and attaches forward price-path diagnostics strictly for
research evaluation. Forward outcomes and retrospective labels must never feed
back into a live candidate or trade signal.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any


HORIZONS = (20, 60, 120)


def _max_drawdown_pct(values: list[float]) -> float | None:
    if not values:
        return None
    peak = values[0]
    worst = 0.0
    for value in values:
        if peak > 0:
            worst = min(worst, (value / peak - 1.0) * 100.0)
        peak = max(peak, value)
    return round(worst, 2)


def _path_metrics(closes: list[float], start: int, horizon: int) -> dict[str, Any]:
    end = start + horizon
    if end >= len(closes) or closes[start] <= 0:
        return {
            "horizon_sessions": horizon,
            "status": "INSUFFICIENT_FORWARD_DATA",
            "close_return_pct": None,
            "max_favorable_excursion_pct": None,
            "max_adverse_excursion_pct": None,
            "forward_path_max_drawdown_pct": None,
        }
    entry = closes[start]
    path = closes[start + 1 : end + 1]
    return {
        "horizon_sessions": horizon,
        "status": "DESCRIPTIVE_CLOSE_TO_CLOSE_NOT_EXECUTABLE_BACKTEST",
        "close_return_pct": round((path[-1] / entry - 1.0) * 100.0, 2),
        "max_favorable_excursion_pct": round((max(path) / entry - 1.0) * 100.0, 2),
        "max_adverse_excursion_pct": round((min(path) / entry - 1.0) * 100.0, 2),
        "forward_path_max_drawdown_pct": _max_drawdown_pct(path),
    }



def _candidate_episode_audit(
    rows: list[dict[str, Any]], max_gap_sessions: int, max_calendar_gap_days: int = 20
) -> list[dict[str, Any]]:
    """Split candidate observations by gaps measured in actual trading sessions.

    This is an evaluation-only segmentation sensitivity, not a live signal rule.
    The source rows are already ordered trading sessions; no future prices are read.
    """
    observed = []
    for session_index, row in enumerate(rows):
        obs = row.get("unified_mainwave_observation") or {}
        if obs.get("candidate"):
            observed.append((session_index, row, obs))
    if not observed:
        return []

    groups: list[list[tuple[int, dict[str, Any], dict[str, Any]]]] = []
    for item in observed:
        split_for_sessions = bool(
            groups and item[0] - groups[-1][-1][0] > max_gap_sessions
        )
        split_for_calendar = False
        if groups:
            try:
                previous_date = date.fromisoformat(str(groups[-1][-1][1].get("date"))[:10])
                current_date = date.fromisoformat(str(item[1].get("date"))[:10])
                split_for_calendar = (current_date - previous_date).days > max_calendar_gap_days
            except (TypeError, ValueError):
                split_for_calendar = False
        if not groups or split_for_sessions or split_for_calendar:
            groups.append([item])
        else:
            groups[-1].append(item)

    episodes = []
    for number, group in enumerate(groups, 1):
        first_i, first_row, first_obs = group[0]
        last_i, last_row, _ = group[-1]
        initial_days = [x for x in group if (x[2].get("initial_launch_candidate") or x[2].get("early_transition_candidate"))]
        reaccel_days = [x for x in group if x[2].get("reacceleration_candidate")]
        qualified_types = sorted({
            name for _, _, obs in group
            for name in (obs.get("qualified_mainwave_types") or [])
        })
        driver_types = sorted({
            name for _, _, obs in group
            for name in (obs.get("driver_candidate_types") or [])
        })
        episodes.append({
            "episode_number": number,
            "first_date": first_row.get("date"),
            "last_date": last_row.get("date"),
            "first_session_index": first_i,
            "last_session_index": last_i,
            "candidate_observation_days": len(group),
            "initial_launch_candidate_days": len(initial_days),
            "reacceleration_candidate_days": len(reaccel_days),
            "first_initial_launch_candidate_date": initial_days[0][1].get("date") if initial_days else None,
            "first_reacceleration_candidate_date": reaccel_days[0][1].get("date") if reaccel_days else None,
            "driver_candidate_types_seen": driver_types,
            "qualified_driver_types_seen": qualified_types,
            "first_day_causal_status": first_obs.get("causal_confirmation_status"),
            "first_day_technical_status": first_obs.get("technical_confirmation_status"),
            "confirmed_launch_days": sum(bool(x[2].get("launch_point_confirmed")) for x in group),
            "trade_signal_days": sum(x[1].get("trade_signal") not in (None, "", "NONE") for x in group),
            "evaluation_only": True,
        })
    return episodes


def _episode_gap_sensitivity(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for session_gap, calendar_gap in ((5, 10), (5, 20), (5, 45), (10, 20)):
        key = f"{session_gap}s_{calendar_gap}d"
        episodes = _candidate_episode_audit(rows, session_gap, calendar_gap)
        result[key] = {
            "max_gap_sessions": session_gap,
            "max_calendar_gap_days": calendar_gap,
            "episode_count": len(episodes),
            "candidate_observation_days": sum(x["candidate_observation_days"] for x in episodes),
            "episodes": episodes,
        }
    return result


def audit_report(report: dict[str, Any]) -> dict[str, Any]:
    rows = report.get("daily_states") or []
    summary = report.get("daily_state_summary") or {}
    dates = [str(row.get("date") or "") for row in rows]
    closes = [float(row.get("close") or 0.0) for row in rows]
    index = {date: i for i, date in enumerate(dates)}
    clusters = summary.get("unified_mainwave_candidate_clusters") or []
    labels = summary.get("price_verified_wave_candidates") or []
    label_rows = [
        label for label in labels
        if str(label.get("anchor_date") or "") in index
    ]

    audited = []
    for cluster in clusters:
        first_date = str(cluster.get("first_date") or "")
        if first_date not in index:
            continue
        start = index[first_date]
        metrics = {
            str(h): _path_metrics(closes, start, h)
            for h in HORIZONS
        }
        nearby = []
        for label in label_rows:
            offset = index[str(label["anchor_date"])] - start
            # Retrospective price pivots are evaluation labels only. A label
            # 60 sessions before to 20 sessions after the PIT candidate is
            # reported as context, never as proof of a correct signal.
            if -60 <= offset <= 20:
                nearby.append({
                    "anchor_date": label["anchor_date"],
                    "anchor_offset_sessions_from_candidate": offset,
                    "advance_pct": label.get("advance_pct"),
                })
        nearby.sort(key=lambda item: abs(item["anchor_offset_sessions_from_candidate"]))
        audited.append({
            "candidate_id": cluster.get("candidate_id"),
            "first_date": first_date,
            "last_date": cluster.get("last_date"),
            "candidate_sessions": cluster.get("sessions"),
            "strongest_evidence_score": cluster.get("strongest_evidence_score"),
            "causal_confirmation_statuses": cluster.get("causal_confirmation_statuses", []),
            "technical_confirmation_statuses": cluster.get("technical_confirmation_statuses", []),
            "forward_path": metrics,
            "nearest_retrospective_price_labels": nearby[:3],
            "evaluation_only": True,
        })

    aggregate: dict[str, Any] = {}
    for horizon in HORIZONS:
        key = str(horizon)
        valid = [
            item["forward_path"][key]
            for item in audited
            if item["forward_path"][key]["status"] != "INSUFFICIENT_FORWARD_DATA"
        ]
        returns = [item["close_return_pct"] for item in valid]
        adverse = [item["max_adverse_excursion_pct"] for item in valid]
        aggregate[key] = {
            "clusters_with_full_horizon": len(valid),
            "positive_close_return_clusters": sum(value > 0 for value in returns),
            "negative_close_return_clusters": sum(value < 0 for value in returns),
            "median_close_return_pct": round(sorted(returns)[len(returns) // 2], 2) if returns else None,
            "clusters_with_adverse_excursion_le_minus_20pct": sum(value <= -20 for value in adverse),
            "worst_max_adverse_excursion_pct": min(adverse) if adverse else None,
        }

    episode_sensitivity = _episode_gap_sensitivity(rows)

    return {
        "schema_version": "unified-mainwave-forward-outcome-audit-v2",
        "research_only": True,
        "candidate_generation_modified": False,
        "price_source": report.get("price_source"),
        "code": report.get("code"),
        "scan_start": report.get("scan_start"),
        "scan_end": report.get("scan_end"),
        "driver_lookback_sessions": report.get("driver_lookback_sessions"),
        "sessions_scanned": summary.get("sessions_scanned"),
        "candidate_cluster_count": len(audited),
        "candidate_day_count": summary.get("unified_mainwave_candidate_days"),
        "retrospective_price_label_count": len(labels),
        "aggregate_forward_path": aggregate,
        "candidate_clusters": audited,
        "candidate_episode_gap_sensitivity": episode_sensitivity,
        "episode_segmentation_note": "Episodes split on either a large gap in available trading-session rows or a long calendar gap. Calendar gaps are essential for suspensions, when a stock has no tradable sessions. 5/10-session and 10/20/45-calendar-day combinations are sensitivity views only, not a selected production threshold. No forward outcome or retrospective label defines boundaries.",
        "methodology": {
            "entry_reference": "candidate first-date close; descriptive only, not a next-open fill",
            "horizons": list(HORIZONS),
            "max_adverse_excursion": "lowest forward close relative to candidate first-date close",
            "forward_path_max_drawdown": "peak-to-trough drawdown within forward close series",
            "retrospective_labels": "local close trough followed by >=40% advance within 120 sessions; contextual evaluation only",
            "prohibited_use": "No forward outcome or retrospective label is fed into candidate generation, ranking, or trade signals.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.input).read_text(encoding="utf-8"))
    result = audit_report(report)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "input": args.input,
        "output": args.output,
        "lookback_sessions": result["driver_lookback_sessions"],
        "candidate_clusters": result["candidate_cluster_count"],
        "aggregate_forward_path": result["aggregate_forward_path"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
