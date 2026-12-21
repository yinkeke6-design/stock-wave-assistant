#!/usr/bin/env python3
"""Reproducible ex-post audit of PIT main-wave observations around price labels.

Retrospective labels and forward outcomes are evaluation-only. They never feed
candidate generation, scoring, or trade signals.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

HORIZONS = (20, 60, 120)
ROUTE_FLAGS = (
    "launch_point_candidate", "initial_launch_candidate",
    "recovery_ignition_candidate", "early_transition_candidate",
    "reacceleration_candidate",
)


def _observation(row: dict[str, Any]) -> dict[str, Any]:
    return row.get("unified_mainwave_observation") or {}


def _first(rows: list[dict[str, Any]], predicate) -> dict[str, Any] | None:
    return next((row for row in rows if predicate(row)), None)


def audit_report(report: dict[str, Any], control_step: int = 20) -> dict[str, Any]:
    rows = report.get("daily_states") or []
    if not rows:
        raise ValueError("daily_states is empty")
    dates = [str(row.get("date") or "") for row in rows]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError("daily_states dates must be unique and sorted")
    index = {day: i for i, day in enumerate(dates)}
    summary = report.get("daily_state_summary") or {}
    labels = [
        item for item in (summary.get("price_verified_wave_candidates") or [])
        if str(item.get("anchor_date") or "") in index
    ]
    waves = []
    coverage = {
        str(h): {"candidate_anchors": 0, "route_anchors": 0}
        for h in HORIZONS
    }
    for label in labels:
        anchor = str(label["anchor_date"])
        anchor_i = index[anchor]
        row_out: dict[str, Any] = {
            "episode_id": label.get("episode_id"),
            "anchor_date": anchor,
            "peak_date": label.get("peak_date"),
            "advance_pct": label.get("advance_pct"),
            "windows": {},
        }
        for horizon in HORIZONS:
            window = rows[max(0, anchor_i - horizon):anchor_i + 1]
            first_candidate = _first(window, lambda r: bool(_observation(r).get("candidate")))
            first_route = _first(
                window, lambda r: any(bool(_observation(r).get(flag)) for flag in ROUTE_FLAGS)
            )
            first_qualified = _first(
                window, lambda r: bool(_observation(r).get("qualified_mainwave_types"))
            )
            if first_candidate:
                coverage[str(horizon)]["candidate_anchors"] += 1
            if first_route:
                coverage[str(horizon)]["route_anchors"] += 1
            row_out["windows"][str(horizon)] = {
                "lookback_start": window[0]["date"],
                "first_candidate_date": first_candidate["date"] if first_candidate else None,
                "first_route_date": first_route["date"] if first_route else None,
                "first_qualified_driver_date": first_qualified["date"] if first_qualified else None,
                "first_candidate_driver_types": (
                    _observation(first_candidate).get("driver_candidate_types", [])
                    if first_candidate else []
                ),
                "first_candidate_causal_status": (
                    _observation(first_candidate).get("causal_confirmation_status")
                    if first_candidate else None
                ),
                "first_candidate_technical_status": (
                    _observation(first_candidate).get("technical_confirmation_status")
                    if first_candidate else None
                ),
            }
        waves.append(row_out)

    # Matched negative controls: deterministic every-Nth-session sample, excluding
    # retrospective positive anchors. Outcome is measured only after each sample
    # date and is used solely to estimate how often observations precede no +40%
    # close advance within 120 sessions.
    anchor_dates = {str(x["anchor_date"]) for x in labels}
    controls = []
    candidate_dates = []
    for i, row in enumerate(rows):
        if _observation(row).get("candidate"):
            candidate_dates.append((i, row))
    control_rows = [
        (i, row) for i, row in enumerate(rows)
        if i % max(1, control_step) == 0
        and row["date"] not in anchor_dates
        and not _observation(row).get("candidate")
    ]

    def forward_max_return(i: int) -> float | None:
        start = float(rows[i].get("close") or 0)
        future = [
            float(r.get("close") or 0)
            for r in rows[i + 1:min(len(rows), i + 121)]
            if float(r.get("close") or 0) > 0
        ]
        if start <= 0 or not future:
            return None
        return round((max(future) / start - 1) * 100, 4)

    candidate_outcomes = []
    for i, row in candidate_dates:
        ret = forward_max_return(i)
        if ret is not None:
            candidate_outcomes.append({
                "date": row["date"], "forward_120_max_close_return_pct": ret,
                "reaches_40pct": ret >= 40,
                "causal_status": _observation(row).get("causal_confirmation_status"),
                "route_flags": [f for f in ROUTE_FLAGS if _observation(row).get(f)],
            })
    control_outcomes = []
    for i, row in control_rows:
        ret = forward_max_return(i)
        if ret is not None:
            control_outcomes.append({
                "date": row["date"],
                "candidate": bool(_observation(row).get("candidate")),
                "forward_120_max_close_return_pct": ret,
                "reaches_40pct": ret >= 40,
            })

    def outcome_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(items)
        hits = sum(bool(x["reaches_40pct"]) for x in items)
        return {
            "observations_with_full_120_session_future": n,
            "forward_120_max_close_advance_ge_40pct": hits,
            "share_ge_40pct": round(hits / n, 4) if n else None,
        }

    return {
        "schema_version": "mainwave-wave-miss-matrix-v1",
        "research_only": True,
        "candidate_generation_modified": False,
        "trade_signal_generation_modified": False,
        "code": report.get("code"),
        "scan_start": report.get("scan_start"),
        "scan_end": report.get("scan_end"),
        "driver_lookback_sessions": report.get("driver_lookback_sessions"),
        "sessions_scanned": len(rows),
        "retrospective_price_label_count": len(labels),
        "coverage": {
            horizon: {
                **values,
                "anchor_count": len(labels),
                "candidate_coverage_pct": round(100 * values["candidate_anchors"] / len(labels), 2) if labels else None,
                "route_coverage_pct": round(100 * values["route_anchors"] / len(labels), 2) if labels else None,
            }
            for horizon, values in coverage.items()
        },
        "wave_miss_matrix": waves,
        "candidate_day_forward_outcomes": outcome_summary(candidate_outcomes),
        "candidate_day_forward_outcome_rows": candidate_outcomes,
        "deterministic_control_sample": {
            "sampling": f"every_{max(1, control_step)}_available_trading_sessions; excludes exact retrospective anchor dates and all model candidate dates",
            "outcomes": outcome_summary(control_outcomes),
            "candidate_observations": 0,
            "rows": control_outcomes,
            "warning": "This is a deterministic non-candidate time sample, not a matched or statistically independent test set. Overlapping forward windows and retrospective labels create dependence and selection bias.",
        },
        "methodology": {
            "lookback_windows": list(HORIZONS),
            "anchor_inclusive": True,
            "post_anchor_rows_used_for_candidate_matching": False,
            "forward_outcomes_used_for_model_generation": False,
            "price_label_definition": "input replay's retrospective local trough followed by >=40% close advance within 120 sessions",
            "warning": "Coverage is not precision, recall, win rate, or executable return. Negative controls are deterministic descriptive samples, not independent OOS validation.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--control-step", type=int, default=20)
    args = parser.parse_args()
    source = json.loads(Path(args.input).read_text(encoding="utf-8"))
    result = audit_report(source, args.control_step)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "labels": result["retrospective_price_label_count"],
        "coverage": result["coverage"],
        "candidate_day_forward_outcomes": result["candidate_day_forward_outcomes"],
        "control_sample": result["deterministic_control_sample"]["outcomes"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
