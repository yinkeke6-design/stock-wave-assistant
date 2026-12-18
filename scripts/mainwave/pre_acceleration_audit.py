#!/usr/bin/env python3
"""Point-in-time snapshots and outcome-blind time-matched controls."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional

WINDOWS = (20, 40, 60)
FEATURE_KEYS = (
    "stage", "status", "stage_path", "base_valid", "continuation_status",
    "continuation_eligible", "close", "ma20", "ma60", "ret20_pct",
    "ret60_pct", "pos250_pct", "base120_width_pct", "base250_width_pct",
    "base_6_24m_width_pct", "base_width_gates", "long_base_evidence",
    "technical_path_evidence_status", "technical_path_evidence", "ma_bullish_aligned",
)

def _first_date(rows: List[Dict[str, Any]], predicate) -> Optional[str]:
    return next((row.get("date") for row in rows if predicate(row)), None)

def _forward_close_returns(states: List[Dict[str, Any]], index: int) -> Dict[str, Optional[float]]:
    current = states[index].get("close")
    if not isinstance(current, (int, float)) or current <= 0:
        return {str(h): None for h in WINDOWS}
    result = {}
    for horizon in WINDOWS:
        future_index = index + horizon
        future = states[future_index].get("close") if future_index < len(states) else None
        result[str(horizon)] = (
            round((future / current - 1.0) * 100.0, 4)
            if isinstance(future, (int, float)) and future > 0 else None
        )
    return result

def _median(values: List[float]) -> Optional[float]:
    return round(median(values), 4) if values else None

def build_pre_acceleration_audit(scan: Dict[str, Any]) -> Dict[str, Any]:
    states = scan.get("daily_states") or []
    summary = scan.get("daily_state_summary") or {}
    episodes = summary.get("price_acceleration_candidates_60d_ge_30pct") or []
    index_by_date = {row.get("date"): i for i, row in enumerate(states) if row.get("date")}
    event_indices = sorted(
        index_by_date[e["signal_start_date"]]
        for e in episodes
        if e.get("signal_start_date") in index_by_date
    )
    exclusion_radius = 120
    audited = []
    cohorts = {str(w): {"event": [], "controls": []} for w in WINDOWS}

    for episode in episodes:
        start_date = episode.get("signal_start_date")
        start_idx = index_by_date.get(start_date)
        snapshots = {}
        for window in WINDOWS:
            key = str(window)
            if start_idx is None or start_idx - window < 0:
                snapshots[key] = {"status": "INSUFFICIENT_PRIOR_SESSIONS",
                                  "snapshot_date": None, "features": None,
                                  "forward_close_returns_pct": None}
                continue
            snapshot_index = start_idx - window
            row = states[snapshot_index]
            forward = _forward_close_returns(states, snapshot_index)
            snapshots[key] = {
                "status": "AVAILABLE",
                "sessions_before_first_threshold_date": window,
                "snapshot_date": row.get("date"),
                "features": {field: row.get(field) for field in FEATURE_KEYS},
                "forward_close_returns_pct": forward,
            }
            cohorts[key]["event"].append({
                "candidate_id": episode.get("candidate_id"),
                "snapshot_date": row.get("date"),
                "forward_close_returns_pct": forward,
            })

            # Select controls using calendar year and distance only. Future
            # returns are computed after selection and never affect selection.
            year = str(row.get("date") or "")[:4]
            eligible = []
            for control_index, control_row in enumerate(states):
                # Controls must precede the event snapshot; later dates can belong to a different market regime.
                if control_index >= snapshot_index:
                    continue
                if control_index + max(WINDOWS) >= len(states):
                    continue
                if str(control_row.get("date") or "")[:4] != year:
                    continue
                close = control_row.get("close")
                if not isinstance(close, (int, float)) or close <= 0:
                    continue
                if any(abs(control_index - event_index) <= exclusion_radius
                       for event_index in event_indices):
                    continue
                eligible.append((abs(control_index - snapshot_index), control_index))
            selected = sorted(eligible)[:10]
            cohorts[key]["controls"].append({
                "event_candidate_id": episode.get("candidate_id"),
                "event_snapshot_date": row.get("date"),
                "selection_rule": "same calendar year; nearest eligible dates strictly before event snapshot; exclude +/-120 sessions around all event starts; outcome-blind",
                "control_dates": [
                    {
                        "date": states[i].get("date"),
                        "forward_close_returns_pct": _forward_close_returns(states, i),
                        "features": {field: states[i].get(field) for field in FEATURE_KEYS},
                    }
                    for _, i in selected
                ],
            })

        asof_states = states[:start_idx + 1] if start_idx is not None else []
        first_candidate = _first_date(
            asof_states,
            lambda r: bool((r.get("long_base_evidence") or {}).get("consolidation_duration_candidates"))
            or bool((r.get("long_base_evidence") or {}).get("qualified_width_windows"))
        )
        first_qualified = _first_date(asof_states, lambda r: r.get("base_valid") is True)
        audited.append({
            "candidate_id": episode.get("candidate_id"),
            "retrospective_episode_label": {
                "signal_start_date": start_date,
                "signal_end_date": episode.get("signal_end_date"),
                "signal_sessions": episode.get("signal_sessions"),
                "max_rolling_60d_return_pct": episode.get("max_rolling_60d_return_pct"),
                "first_signal_to_cluster_peak_pct": episode.get("first_signal_to_cluster_peak_pct"),
            },
            "pre_event_snapshots": snapshots,
            "timeline_markers_not_features": {
                "first_consolidation_candidate_evidence_asof_event": first_candidate,
                "first_qualified_long_base_asof_event": first_qualified,
            },
            "interpretation": "Retrospective event study only. Snapshot features are causal as-of values; outcomes are separate.",
        })

    comparison = {}
    for window, group in cohorts.items():
        matched_ids = {b["event_candidate_id"] for b in group["controls"] if b["control_dates"]}
        matched_events = [r for r in group["event"] if r["candidate_id"] in matched_ids]
        event_values = {
            h: [r["forward_close_returns_pct"].get(h) for r in matched_events
                if r["forward_close_returns_pct"].get(h) is not None]
            for h in ("20", "40", "60")
        }
        control_observations = [c for batch in group["controls"] for c in batch["control_dates"]]
        unique_controls = {c["date"]: c for c in control_observations}
        control_values = {
            h: [c["forward_close_returns_pct"].get(h) for c in unique_controls.values()
                if c["forward_close_returns_pct"].get(h) is not None]
            for h in ("20", "40", "60")
        }
        paired_differences = {}
        for h in ("20", "40", "60"):
            differences = []
            event_by_id = {r["candidate_id"]: r for r in matched_events}
            for batch in group["controls"]:
                event = event_by_id.get(batch["event_candidate_id"])
                if not event:
                    continue
                event_return = event["forward_close_returns_pct"].get(h)
                peer_returns = [c["forward_close_returns_pct"].get(h) for c in batch["control_dates"]
                                if c["forward_close_returns_pct"].get(h) is not None]
                if event_return is not None and peer_returns:
                    differences.append(event_return - median(peer_returns))
            paired_differences[h] = _median(differences)
        comparison[window] = {
            "event_snapshot_count_total": len(group["event"]),
            "matched_event_snapshot_count": len(matched_events),
            "unmatched_event_snapshot_count": len(group["event"]) - len(matched_events),
            "control_observation_count_with_repeats": len(control_observations),
            "unique_control_dates_count": len(unique_controls),
            "repeated_control_observations": len(control_observations) - len(unique_controls),
            "paired_event_minus_peer_control_median_pct": paired_differences,
            "outcome_summary": {
                h: {
                    "event_median_forward_close_return_pct_matched_only": _median(event_values[h]),
                    "control_median_forward_close_return_pct_unique_dates": _median(control_values[h]),
                    "event_positive_rate_pct_matched_only": round(sum(v > 0 for v in event_values[h]) / len(event_values[h]) * 100, 2) if event_values[h] else None,
                    "control_positive_rate_pct_unique_dates": round(sum(v > 0 for v in control_values[h]) / len(control_values[h]) * 100, 2) if control_values[h] else None,
                } for h in ("20", "40", "60")
            },
            "controls_by_event": group["controls"],
        }

    return {
        "schema_version": "mainwave-pre-acceleration-audit-v3",
        "research_only": True,
        "code": scan.get("code"),
        "source_scan_start": scan.get("scan_start"),
        "source_scan_end": scan.get("scan_end"),
        "source_asof_rule": scan.get("asof_rule"),
        "episode_count": len(audited),
        "snapshot_windows_sessions": list(WINDOWS),
        "episodes": audited,
        "event_vs_control_comparison": comparison,
        "control_design": {
            "method": "same-calendar-year nearest prior-date controls; comparisons restricted to events with controls; pooled controls deduplicated by date",
            "max_controls_per_event_snapshot": 10,
            "exclude_within_sessions_of_any_event_start": exclusion_radius,
            "comparison_uses_only_matched_event_snapshots": True,
            "pooled_control_dates_deduplicated": True,
            "selection_uses_future_outcomes": False,
            "matching_status": "TIME_MATCHED_DESCRIPTIVE_NOT_COVARIATE_MATCHED",
        },
        "limitations": [
            "Acceleration clusters are retrospective labels, not exact launch dates.",
            "Single-stock descriptive event study, not predictive validation.",
            "Events without eligible controls are excluded from matched event-versus-control outcome summaries and counted separately.",
            "Controls are time-matched only, not covariate or market-regime matched.",
            "Policy, industry, fundamental, institutional-flow and LHB inputs were not supplied.",
            "Close-to-close outcomes are not trade fills and exclude costs, slippage and drawdown.",
        ],
    }

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    scan = json.loads(Path(args.scan).read_text(encoding="utf-8"))
    report = build_pre_acceleration_audit(scan)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"code": report["code"], "episode_count": report["episode_count"],
                      "windows": report["snapshot_windows_sessions"],
                      "control_counts": {k: {"matched_events": v["matched_event_snapshot_count"], "unique_control_dates": v["unique_control_dates_count"], "unmatched_events": v["unmatched_event_snapshot_count"]} for k, v in report["event_vs_control_comparison"].items()}},
                     ensure_ascii=False))

if __name__ == "__main__":
    main()
