#!/usr/bin/env python3
"""Fail closed before publishing an incomplete or malformed historical report."""
import json, math, sys
from pathlib import Path
p = Path(sys.argv[1] if len(sys.argv) > 1 else "backtest-output/backtest-summary.json")
data = json.loads(p.read_text(encoding="utf-8"))
required = {"schema_version", "generated_at_utc", "dataset", "strategy_results",
            "strategy_definitions", "limitations", "trade_details"}
missing = sorted(required - data.keys())
if missing: raise SystemExit(f"Missing report fields: {missing}")
if data["schema_version"] < 3: raise SystemExit("Unexpected report schema version")
expected = {"01_box_contraction", "02_trend_breakout", "03_pullback_reclaim",
            "04_breadth_filtered_box", "05_breakout_retest", "05_filtered_retest", "06_oversold_reversal",
            "07_false_break_reclaim_120", "07_false_break_reclaim_180", "07_false_break_reclaim_250",
            "08_long_base_breakout_retest_120",
            "06_oversold_reversal_breadth_below40",
            "06_oversold_reversal_breadth_below40_not_rising"}
if set(data["strategy_results"]) != expected:
    raise SystemExit("Strategy result set is incomplete or unexpected")
periods = {"train_1990_2020", "validation_2021_2023",
           "out_of_sample_2024_plus", "all"}
regimes = {"below_40pct", "40_to_55pct", "55pct_and_above", "missing"}
for key, result in data["strategy_results"].items():
    if "metrics" not in result or "market_breadth_by_period" not in result:
        raise SystemExit(f"{key}: missing metrics or period diagnostics")
    if set(result["market_breadth_by_period"]) != periods:
        raise SystemExit(f"{key}: missing period partitions")
    for period, groups in result["market_breadth_by_period"].items():
        if set(groups) != regimes:
            raise SystemExit(f"{key}/{period}: incomplete breadth groups")
        total = sum(v["trades"] for v in groups.values())
        if period == "all" and total != result["trade_count"]:
            raise SystemExit(f"{key}: breadth groups do not reconcile to trade count")
def walk(x, path="$"):
    if isinstance(x, float) and not math.isfinite(x):
        raise SystemExit(f"Non-finite numeric value at {path}")
    if isinstance(x, dict):
        for k, v in x.items(): walk(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x): walk(v, f"{path}[{i}]")
walk(data)
print(f"PASS: {p} | {len(expected)} strategies | all period/regime groups present")
