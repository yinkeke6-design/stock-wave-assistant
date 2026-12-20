#!/usr/bin/env python3
"""Execution audit for unified main-wave candidate episodes (strict T+1 only)."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any

from mainwave.market_engine import load_stock_bars, simulate_forward_execution
from mainwave.data_standard import DEFAULT_BAOSTOCK_DIR


def load_market_trading_dates(baostock_dir: Path = DEFAULT_BAOSTOCK_DIR) -> list[str]:
    \"\"\"Read the full-market date spine; a missing stock row is not the next session.\"\"\"
    daily_gz = baostock_dir / \"daily_all.csv.gz\"
    if not daily_gz.exists():
        raise FileNotFoundError(f\"Missing full-market calendar source: {daily_gz}\")
    dates: set[str] = set()
    with gzip.open(daily_gz, \"rt\", encoding=\"utf-8-sig\", newline=\"\") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or \"date\" not in reader.fieldnames:
            raise ValueError(\"daily_all.csv.gz has no date column; cannot verify T+1 calendar\")
        for row in reader:
            day = str(row.get(\"date\") or \"\").strip()[:10]
            if len(day) == 10:
                dates.add(day)
    if not dates:
        raise ValueError(\"Full-market trading calendar is empty\")
    return sorted(dates)


def next_market_session_date(signal_date: str, calendar_dates: list[str]) -> str | None:
    signal = str(signal_date)[:10]
    return next((day for day in calendar_dates if day > signal), None)


def candidate_episodes(rows: list[dict[str, Any]], max_gap_sessions: int = 5, max_calendar_gap_days: int = 20) -> list[list[dict[str, Any]]]:
    indexed = [
        (i, row) for i, row in enumerate(rows)
        if (row.get("unified_mainwave_observation") or {}).get("launch_point_candidate") is True
    ]
    episodes: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    previous_i = None
    previous_date = None
    for i, row in indexed:
        day = str(row.get("date") or "")[:10]
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            continue
        split = False
        if current and previous_i is not None and previous_date is not None:
            split = (i - previous_i > max_gap_sessions) or ((parsed - previous_date).days > max_calendar_gap_days)
        if split and current:
            episodes.append(current)
            current = []
        current.append(row)
        previous_i, previous_date = i, parsed
    if current:
        episodes.append(current)
    return episodes


def audit_report(report: dict[str, Any], code: str, bars: list[dict[str, Any]], calendar_dates: list[str]) -> dict[str, Any]:
    rows = report.get("daily_states") or []
    episodes = candidate_episodes(rows)
    results = []
    for number, episode in enumerate(episodes, 1):
        first = episode[0]
        signal_date = str(first.get("date") or "")[:10]
        obs = first.get("unified_mainwave_observation") or {}
        expected_t1 = next_market_session_date(signal_date, calendar_dates)
        first_stock_bar = next((bar for bar in bars if str(bar.get(\"date\") or \"\") > signal_date), None)
        if expected_t1 is None:
            execution = {\"status\": \"BLOCKED\", \"reason\": \"NO_NEXT_MARKET_SESSION_IN_CALENDAR\", \"expected_t_plus_1_date\": None}
        elif first_stock_bar is None or str(first_stock_bar.get(\"date\") or \"\")[:10] != expected_t1:
            execution = {\"status\": \"BLOCKED\", \"reason\": \"T_PLUS_1_MARKET_CALENDAR_GAP\", \"expected_t_plus_1_date\": expected_t1, \"first_stock_bar_date\": (first_stock_bar or {}).get(\"date\"), \"interpretation\": \"No stock bar exists on the next full-market session; treat as suspension or missing-data ambiguity, never shift entry forward.\"}
        else:
            execution = simulate_forward_execution(
                code, signal_date, bars_override=bars, strict_t_plus_1_only=True
            )
        results.append({
            "episode_id": f"{code}-{number:03d}",
            "first_candidate_date": signal_date,
            "last_candidate_date": str(episode[-1].get("date") or "")[:10],
            "candidate_sessions": len(episode),
            "causal_confirmation_status": obs.get("causal_confirmation_status"),
            "technical_confirmation_status": obs.get("technical_confirmation_status"),
            "launch_lifecycle_phase": obs.get("launch_lifecycle_phase"),
            "execution": execution,
            "evaluation_only": True,
        })
    filled = [x for x in results if x["execution"].get("status") == "SIMULATED"]
    blocked = [x for x in results if x["execution"].get("status") == "BLOCKED"]
    return {
        "schema_version": "unified-mainwave-strict-t1-execution-audit-v1",
        "research_only": True,
        "trade_signal_generation_modified": False,
        "code": code,
        "scan_start": report.get("scan_start"),
        "scan_end": report.get("scan_end"),
        "candidate_episode_count": len(results),
        "strict_t1_filled_episode_count": len(filled),
        "strict_t1_blocked_episode_count": len(blocked),
        "entry_policy": "T+1 is first resolved from the full-market daily date spine. If the stock has no bar on that market session, block as suspension/missing-data ambiguity; otherwise apply the strict T+1 open/limit-lock check. Never shift entry forward.",
        "calendar_source": "unique dates in full-market daily_all.csv.gz; market-wide date spine, not an exchange-certified official calendar",
        "execution_interpretation": "Daily OHLC heuristic proxy only; not proof of auction fill, intraday tradability, or order-book execution.",
        "episodes": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--code", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.input).read_text(encoding="utf-8"))
    bars = load_stock_bars(args.code)
    if not bars:
        raise SystemExit(f"No historical bars available for {args.code}")
    calendar_dates = load_market_trading_dates()
    result = audit_report(report, args.code, bars, calendar_dates)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "code": args.code,
        "candidate_episodes": result["candidate_episode_count"],
        "strict_t1_filled": result["strict_t1_filled_episode_count"],
        "strict_t1_blocked": result["strict_t1_blocked_episode_count"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
