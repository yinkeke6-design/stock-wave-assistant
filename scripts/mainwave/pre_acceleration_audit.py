#!/usr/bin/env python3
"""Build point-in-time snapshots before retrospective price-acceleration clusters.

The episode dates are outcome labels used only to locate historical windows.
No post-snapshot values are copied into snapshot features.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

WINDOWS = (20, 40, 60)
FEATURE_KEYS = (
    "stage", "status", "stage_path", "base_valid", "continuation_status",
    "continuation_eligible", "close", "ma20", "ma60", "ret20_pct",
    "ret60_pct", "pos250_pct", "base120_width_pct", "base250_width_pct",
    "base_6_24m_width_pct", "base_width_gates", "long_base_evidence",
    "technical_path_evidence_status", "ma_bullish_aligned",
)


def _first_date(rows: List[Dict[str, Any]], predicate) -> str | None:
    return next((row.get("date") for row in rows if predicate(row)), None)


def build_pre_acceleration_audit(scan: Dict[str, Any]) -> Dict[str, Any]:
    states = scan.get("daily_states") or []
    summary = scan.get("daily_state_summary") or {}
    episodes = summary.get("price_acceleration_candidates_60d_ge_30pct") or []
    index_by_date = {row.get("date"): i for i, row in enumerate(states) if row.get("date")}

    audited = []
    for episode in episodes:
        start_date = episode.get("signal_start_date")
        start_idx = index_by_date.get(start_date)
        snapshots = {}
        for window in WINDOWS:
            if start_idx is None or start_idx - window < 0:
                snapshots[str(window)] = {
                    "status": "INSUFFICIENT_PRIOR_SESSIONS",
                    "snapshot_date": None,
                    "features": None,
                }
                continue
            row = states[start_idx - window]
            snapshots[str(window)] = {
                "status": "AVAILABLE",
                "sessions_before_first_threshold_date": window,
                "snapshot_date": row.get("date"),
                "features": {key: row.get(key) for key in FEATURE_KEYS},
            }

        # Timeline markers are cut off at the retrospective event date; never
        # inspect later states when describing what was known by that date.
        asof_states = states[: start_idx + 1] if start_idx is not None else []
        first_candidate = _first_date(
            asof_states, lambda row: bool((row.get("long_base_evidence") or {}).get(
                "consolidation_duration_candidates"
            )) or bool((row.get("long_base_evidence") or {}).get("qualified_width_windows"))
        )
        first_qualified = _first_date(
            asof_states, lambda row: row.get("base_valid") is True
        )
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
            "interpretation": (
                "Retrospective event-study sample only. Snapshot features are copied from "
                "the causal daily state at or before snapshot_date. Episode outcomes are "
                "kept separate and must never be used as predictor features."
            ),
        })

    return {
        "schema_version": "mainwave-pre-acceleration-audit-v1",
        "research_only": True,
        "code": scan.get("code"),
        "source_scan_start": scan.get("scan_start"),
        "source_scan_end": scan.get("scan_end"),
        "source_asof_rule": scan.get("asof_rule"),
        "episode_count": len(audited),
        "snapshot_windows_sessions": list(WINDOWS),
        "episodes": audited,
        "limitations": [
            "Acceleration clusters are retrospective labels, not exact launch dates.",
            "This is a single-stock descriptive audit, not a predictive validation.",
            "No matched control dates or cross-sectional base rates are included.",
            "Policy, industry, fundamental, institutional-flow and LHB inputs were not supplied.",
            "No trade fills, costs, slippage, drawdown or profitability are measured.",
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
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    print(json.dumps({
        "code": report["code"],
        "episode_count": report["episode_count"],
        "windows": report["snapshot_windows_sessions"],
        "research_only": report["research_only"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
