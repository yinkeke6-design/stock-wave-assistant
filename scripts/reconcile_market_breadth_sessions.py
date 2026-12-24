#!/usr/bin/env python3
"""Reconcile daily observed bars against a point-in-time security roster.

Inputs are JSONL:
  universe: code, ipoDate, outDate (blank outDate means still listed)
  bars: date, code, tradestatus (0 means explicitly suspended)
  sessions: one YYYY-MM-DD session per line

This utility does not authenticate the universe source. Its output remains
candidate evidence until the caller supplies a hashed authoritative snapshot
and independently verified exchange calendar/source provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
                if not isinstance(row, dict):
                    raise ValueError(f"{path}:{number}: expected JSON object")
                rows.append(row)
    return rows


def reconcile(universe: list[dict], bars: list[dict], sessions: list[str]) -> dict:
    if not sessions or len(sessions) != len(set(sessions)):
        raise ValueError("sessions must be non-empty and unique")
    roster = {}
    for row in universe:
        code = str(row.get("code", "")).strip()
        ipo = str(row.get("ipoDate", "")).strip()
        out = str(row.get("outDate", "")).strip()
        if not code or not ipo:
            raise ValueError("every universe row requires code and ipoDate")
        if code in roster:
            raise ValueError(f"duplicate universe code: {code}")
        if out and out < ipo:
            raise ValueError(f"outDate precedes ipoDate for {code}")
        roster[code] = (ipo, out or "9999-12-31")

    observed = {}
    duplicates = []
    for row in bars:
        date, code = str(row.get("date", "")), str(row.get("code", "")).strip()
        if not date or not code:
            raise ValueError("every bar row requires date and code")
        key = (date, code)
        if key in observed:
            duplicates.append({"date": date, "code": code})
        observed[key] = row

    daily = []
    for date in sorted(sessions):
        expected = {code for code, (ipo, out) in roster.items() if ipo <= date <= out}
        actual = {code for (bar_date, code) in observed if bar_date == date}
        suspended = {
            code for code in expected & actual
            if str(observed[(date, code)].get("tradestatus", "")).strip() == "0"
        }
        traded = (expected & actual) - suspended
        missing = expected - actual
        unexpected = actual - expected
        daily.append({
            "date": date,
            "expected": len(expected),
            "observed": len(actual),
            "traded": len(traded),
            "suspended_explicit": len(suspended),
            "missing_unexplained": len(missing),
            "unexpected": len(unexpected),
            "missing_codes": sorted(missing),
            "unexpected_codes": sorted(unexpected),
        })

    complete = all(
        row["missing_unexplained"] == 0 and row["unexpected"] == 0
        for row in daily
    ) and not duplicates
    return {
        "schema": "longxing.daily-universe-reconciliation.v1",
        "sessions": len(daily),
        "universe_securities": len(roster),
        "bar_rows": len(bars),
        "duplicate_bar_keys": len(duplicates),
        "duplicate_bar_examples": duplicates[:20],
        "daily": daily,
        "all_sessions_reconciled": complete,
        "missing_unexplained": sum(x["missing_unexplained"] for x in daily),
        "unexpected_total": sum(x["unexpected"] for x in daily),
        "limitations": [
            "Mechanical reconciliation only; universe and calendar source authenticity are not established by this utility.",
            "An absent bar is classified as missing, never silently assumed to be suspended.",
            "Suspension is recognized only when an explicit source row has tradestatus=0.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--universe", required=True)
    parser.add_argument("--bars", required=True)
    parser.add_argument("--sessions", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    paths = {name: Path(getattr(args, name)) for name in ("universe", "bars", "sessions")}
    sessions = [x.strip() for x in paths["sessions"].read_text(encoding="utf-8-sig").splitlines() if x.strip()]
    report = reconcile(read_jsonl(paths["universe"]), read_jsonl(paths["bars"]), sessions)
    report["inputs"] = {
        name: {"path": str(path), "sha256": sha256(path), "bytes": path.stat().st_size}
        for name, path in paths.items()
    }
    report["coverage_complete"] = report["all_sessions_reconciled"]
    report["source_authenticity_verified"] = False
    report["contract_c2_pass"] = False
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "sessions": report["sessions"],
        "missing_unexplained": report["missing_unexplained"],
        "unexpected_total": report["unexpected_total"],
        "duplicate_bar_keys": report["duplicate_bar_keys"],
        "all_sessions_reconciled": report["all_sessions_reconciled"],
        "source_authenticity_verified": False,
        "contract_c2_pass": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
