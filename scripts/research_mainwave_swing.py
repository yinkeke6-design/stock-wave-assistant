#!/usr/bin/env python3
"""Diagnostic audit of WATCH entries and structural exit observations.

Not a deployable strategy: WATCH is an observation label and exit observations
are not converted into fills. Forward outcomes are descriptive T+1 simulations.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from mainwave.market_engine import load_stock_bars, simulate_forward_execution


def audit(code: str, scan_path: Path, output_path: Path) -> Dict[str, Any]:
    scan = json.loads(scan_path.read_text(encoding="utf-8"))
    if scan.get("code") != code:
        raise ValueError(f"scan code mismatch: {scan.get('code')} != {code}")
    rows = scan["daily_states"]
    bars = load_stock_bars(code)
    tradable_dates = [
        b["date"] for b in bars
        if b.get("tradestatus") == "1" and (b.get("adj_close") or 0) > 0
    ]
    date_index = {d: i for i, d in enumerate(tradable_dates)}
    row_by_date = {r["date"]: r for r in rows}

    episodes = [
        e for e in scan["daily_state_summary"]["state_episodes"]
        if e.get("stage") == "WATCH" and e.get("stage_path") == "CONTINUATION"
    ]
    episode_results: List[Dict[str, Any]] = []

    for episode in episodes:
        start = episode["start_date"]
        execution = simulate_forward_execution(
            code, start, horizons=(20, 60, 120), bars_override=bars
        )
        entry_date = execution.get("actual_entry_date")
        first_exit = next(
            (r for r in rows if entry_date and r["date"] > entry_date
             and r.get("structural_exit_observation")),
            None,
        )
        exit_lag = None
        if first_exit and entry_date in date_index and first_exit["date"] in date_index:
            exit_lag = date_index[first_exit["date"]] - date_index[entry_date]

        horizon_summary = {}
        for horizon, result in (execution.get("horizons") or {}).items():
            if result.get("status") == "SIMULATED":
                horizon_summary[horizon] = {
                    "status": result["status"],
                    "net_return_pct": result.get("net_return_pct"),
                    "max_drawdown_pct": result.get("max_drawdown_pct"),
                    "actual_exit_date": result.get("actual_exit_date"),
                    "deferred_exit_days": result.get("deferred_exit_days"),
                }
            else:
                horizon_summary[horizon] = {
                    "status": result.get("status"),
                    "reason": result.get("reason"),
                }

        episode_results.append({
            "watch_start_date": start,
            "watch_end_date": episode["end_date"],
            "watch_sessions": episode["sessions"],
            "entry_simulation_status": execution.get("status"),
            "actual_entry_date": entry_date,
            "entry_skipped_bars": execution.get("entry_skipped_bars"),
            "forward_horizons": horizon_summary,
            "first_structural_exit_observation_date": first_exit["date"] if first_exit else None,
            "sessions_from_entry_to_exit_observation": exit_lag,
            "exit_observation_reason": first_exit.get("structural_exit_reason") if first_exit else None,
            "exit_observation_is_executable_fill": False,
        })

    aggregate = {}
    for horizon in ("20d", "60d", "120d"):
        values = [
            e["forward_horizons"].get(horizon, {}).get("net_return_pct")
            for e in episode_results
            if e["forward_horizons"].get(horizon, {}).get("status") == "SIMULATED"
            and isinstance(e["forward_horizons"].get(horizon, {}).get("net_return_pct"), (int, float))
        ]
        ordered = sorted(values)
        aggregate[horizon] = {
            "simulated_count": len(values),
            "positive_count": sum(v > 0 for v in values),
            "positive_fraction": round(sum(v > 0 for v in values) / len(values), 4) if values else None,
            "median_net_return_pct": round((ordered[(len(ordered)-1)//2] + ordered[len(ordered)//2]) / 2, 2) if values else None,
            "mean_net_return_pct": round(sum(values) / len(values), 2) if values else None,
        }

    exits = [e for e in episode_results if e["first_structural_exit_observation_date"]]
    report = {
        "schema_version": "mainwave-swing-entry-exit-diagnostic-v1",
        "research_only": True,
        "code": code,
        "source_scan": str(scan_path),
        "entry_definition": "first session of each existing WATCH/CONTINUATION episode; observation label only",
        "entry_execution": "existing T+1 simulator, next tradable open, locked limit-up skip, costs and historical stamp tax",
        "exit_definition": "first post-entry as-of session where held-position structural exit observation is true",
        "exit_execution": "NOT SIMULATED; exit date is a close-known observation, not a fill",
        "episode_count": len(episodes),
        "episodes_with_structural_exit_observation": len(exits),
        "episodes_without_structural_exit_observation": len(episodes) - len(exits),
        "forward_horizon_aggregate": aggregate,
        "episodes": episode_results,
        "limitations": [
            "WATCH is a provisional continuation observation, not a validated entry signal.",
            "Episode outcomes overlap in calendar time and are not independent trades.",
            "Forward horizon returns are descriptive and do not represent a combined portfolio.",
            "Exit observations are not converted to next-session executable fills.",
            "No PIT news, industry, order, earnings-surprise, or institutional evidence is included.",
            "No strategy pass, profitability claim, or buy/sell instruction is produced.",
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default="sh.600584")
    parser.add_argument("--scan", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = audit(args.code, Path(args.scan), Path(args.output))
    print(json.dumps({
        "code": report["code"],
        "episode_count": report["episode_count"],
        "episodes_with_structural_exit_observation": report["episodes_with_structural_exit_observation"],
        "forward_horizon_aggregate": report["forward_horizon_aggregate"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
