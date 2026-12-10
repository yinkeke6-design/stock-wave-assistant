#!/usr/bin/env python3
"""Exploratory robustness audit for strategy 05/06 trade records.

Diagnostic only. It does not alter strategy definitions or promote any rule.
Alternative time exits use stored daily close marks, not OHLC/intraday replay.
"""
import argparse
import json
import statistics
from pathlib import Path


def metrics(trades):
    trades = sorted(trades, key=lambda t: (t.get("entry_date", ""), t.get("code", "")))
    if not trades:
        return {"trades": 0}
    returns = [float(t["net_return"]) for t in trades]
    wins = [r for r in returns if r > 0]
    losses = [-r for r in returns if r < 0]
    equity = peak = 1.0
    drawdown = 0.0
    for r in returns:
        equity *= 1 + r
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return {
        "trades": len(trades),
        "win_rate_pct": round(len(wins) / len(returns) * 100, 2),
        "profit_factor": round(sum(wins) / sum(losses), 3) if losses else ("inf" if wins else None),
        "avg_net_return_pct": round(statistics.mean(returns) * 100, 3),
        "compounded_return_pct": round((equity - 1) * 100, 2),
        "closed_trade_drawdown_pct": round(drawdown * 100, 2),
    }


def period(t):
    entry, exit_ = t["entry_date"], t["exit_date"]
    if entry < "2021-01-01" and exit_ < "2021-01-01":
        return "train_1990_2020"
    if "2021-01-01" <= entry < "2024-01-01" and exit_ < "2024-01-01":
        return "validation_2021_2023"
    if entry >= "2024-01-01":
        return "oos_2024_plus"
    return "boundary_crossing_excluded"


def alt_time_exit(t, sessions_after_entry=7, sell_fee=0.0015):
    """Daily-return index 0 is entry day; N sessions after entry uses N+1 marks."""
    marks = t.get("daily_returns") or []
    if not marks:
        return None
    max_marks = sessions_after_entry + 1
    cumulative = 1.0
    for i, daily_return in enumerate(marks):
        cumulative *= 1 + float(daily_return)
        if i + 1 >= max_marks:
            if i < len(marks) - 1:
                cumulative *= 1 - sell_fee
            return cumulative - 1
    # Original stop/exit occurred before the alternate time limit; the original
    # sell fee is already embedded in the final stored daily mark.
    return cumulative - 1


def metrics_returns(returns):
    returns = [float(r) for r in returns if r is not None]
    if not returns:
        return {"trades": 0}
    wins = [r for r in returns if r > 0]
    losses = [-r for r in returns if r < 0]
    equity = peak = 1.0
    drawdown = 0.0
    for r in returns:
        equity *= 1 + r
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return {
        "trades": len(returns),
        "win_rate_pct": round(len(wins) / len(returns) * 100, 2),
        "profit_factor": round(sum(wins) / sum(losses), 3) if losses else ("inf" if wins else None),
        "avg_net_return_pct": round(statistics.mean(returns) * 100, 3),
        "compounded_return_pct": round((equity - 1) * 100, 2),
        "closed_trade_drawdown_pct": round(drawdown * 100, 2),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = json.loads(Path(args.input).read_text(encoding="utf-8"))
    details = source["strategy_trade_details"]
    t05 = details["05_breakout_retest"]
    t05f = details["05_filtered_retest"]
    t06 = details["06_oversold_reversal"]
    periods = ("train_1990_2020", "validation_2021_2023", "oos_2024_plus")
    p05 = {p: [t for t in t05 if period(t) == p] for p in periods}
    p05f = {p: [t for t in t05f if period(t) == p] for p in periods}
    p06 = {p: [t for t in t06 if period(t) == p] for p in periods}

    # Fixed diagnostic hypotheses; no parameter search is performed here.
    candidate05 = lambda t: t["breakout_pct"] <= 5 and 1.2 <= t["activity_ratio"] <= 2.5
    selected05 = {p: [t for t in xs if candidate05(t)] for p, xs in p05.items()}
    candidate06 = lambda t: t["activity_ratio"] > 2.5
    selected06 = {p: [t for t in xs if candidate06(t)] for p, xs in p06.items()}

    results = {
        "schema_version": 1,
        "generated_from": source.get("generated_at_utc"),
        "source_dataset": source.get("dataset", {}),
        "status": "exploratory_not_validated_for_live_trading",
        "definitions": {
            "05_candidate": "Original 05 signal plus confirmation-day breakout_pct <= 5 and activity_ratio between 1.2 and 2.5 inclusive.",
            "05_candidate_7_session_exit": "Same 05 candidate; exit at close mark after 7 exchange sessions following entry, unless original stop/exit occurs first. Stored daily marks only; no intraday OHLC re-simulation.",
            "06_candidate": "Original 06 signal plus activity_ratio > 2.5.",
            "profit_factor": "Sum of positive net trade returns divided by absolute sum of negative net trade returns.",
            "drawdown": "Sequential closed-trade compounded equity drawdown, not portfolio-level simultaneous-position drawdown.",
        },
        "05_original": {p: metrics(xs) for p, xs in p05.items()},
        "05_filtered_retest_independent": {p: metrics(xs) for p, xs in p05f.items()},
        "05_filtered_retest_by_entry_year": {},
        "05_filtered_retest_oos_concentration": {},
        "05_filtered_retest_delisting_writeoff_stress": {},
        "05_candidate": {p: metrics(xs) for p, xs in selected05.items()},
        "05_candidate_by_entry_year": {},
        "05_candidate_7_session_close_mark_exit": {},
        "05_candidate_oos_concentration": {},
        "05_candidate_breadth_oos": {},
        "06_original": {p: metrics(xs) for p, xs in p06.items()},
        "06_candidate_activity_gt_2_5": {p: metrics(xs) for p, xs in selected06.items()},
        "06_candidate_by_entry_year": {},
        "06_candidate_oos_concentration": {},
        "caveats": [
            "These filters are applied to already selected trades, not a full re-generation of all eligible signals after filtering.",
            "Single-position selection in the underlying backtest means this is not a cash-constrained portfolio re-simulation.",
            "The 7-session alternative exit uses stored daily close marks and cannot model intraday stop execution, gaps, suspensions, or price-limit queues anew.",
            "The historical universe has incomplete point-in-time ST/delisting coverage and excludes Beijing Stock Exchange history.",
            "OOS data ends on the last available backtest dataset date; sample counts are small and regime-dependent.",
            "No result in this report is approved for live trading.",
        ],
    }

    for year in sorted({t["entry_date"][:4] for t in t05f if period(t) in ("validation_2021_2023", "oos_2024_plus")}):
        xs = [t for t in t05f if t["entry_date"].startswith(year)]
        results["05_filtered_retest_by_entry_year"][year] = metrics(xs)

    oos05f = sorted(p05f["oos_2024_plus"], key=lambda t: float(t["net_return"]), reverse=True)
    total_net05f = sum(float(t["net_return"]) for t in oos05f)
    results["05_filtered_retest_oos_concentration"] = {
        "top_3_share_of_simple_net_return_pct": round(sum(float(t["net_return"]) for t in oos05f[:3]) / total_net05f * 100, 2) if total_net05f else None,
        "excluding_top_3": metrics(oos05f[3:]),
        "excluding_top_5": metrics(oos05f[5:]),
    }
    stressed05f = [dict(t, net_return=-1.0) if t.get("delisted_proxy") else t for t in p05f["oos_2024_plus"]]
    results["05_filtered_retest_delisting_writeoff_stress"] = {
        "delisted_proxy_trades": sum(1 for t in p05f["oos_2024_plus"] if t.get("delisted_proxy")),
        "base_oos": metrics(p05f["oos_2024_plus"]),
        "one_hundred_percent_writeoff_sensitivity": metrics(stressed05f),
    }

    for year in sorted({t["entry_date"][:4] for t in t05 if period(t) in ("validation_2021_2023", "oos_2024_plus")}):
        xs = [t for t in t05 if t["entry_date"].startswith(year) and candidate05(t)]
        results["05_candidate_by_entry_year"][year] = metrics(xs)
        results["05_candidate_7_session_close_mark_exit"].setdefault("by_entry_year", {})[year] = metrics_returns(
            [alt_time_exit(t, 7) for t in xs]
        )

    for p, xs in selected05.items():
        results["05_candidate_7_session_close_mark_exit"][p] = metrics_returns([alt_time_exit(t, 7) for t in xs])

    oos05 = sorted(selected05["oos_2024_plus"], key=lambda t: t["net_return"], reverse=True)
    total_net05 = sum(t["net_return"] for t in oos05)
    results["05_candidate_oos_concentration"] = {
        "top_3_share_of_simple_net_return_pct": round(sum(t["net_return"] for t in oos05[:3]) / total_net05 * 100, 2) if total_net05 else None,
        "excluding_top_3": metrics(oos05[3:]),
        "excluding_top_5": metrics(oos05[5:]),
        "excluding_top_5_with_7_session_close_mark_exit": metrics_returns([alt_time_exit(t, 7) for t in oos05[5:]]),
    }

    for label, predicate in (
        ("below_40_pct", lambda t: t.get("market_breadth_5d") is not None and t["market_breadth_5d"] < 0.40),
        ("40_to_55_pct", lambda t: t.get("market_breadth_5d") is not None and 0.40 <= t["market_breadth_5d"] < 0.55),
        ("55_pct_and_above", lambda t: t.get("market_breadth_5d") is not None and t["market_breadth_5d"] >= 0.55),
    ):
        results["05_candidate_breadth_oos"][label] = metrics([t for t in selected05["oos_2024_plus"] if predicate(t)])

    for year in sorted({t["entry_date"][:4] for t in t06 if period(t) in ("validation_2021_2023", "oos_2024_plus")}):
        results["06_candidate_by_entry_year"][year] = metrics([t for t in t06 if t["entry_date"].startswith(year) and candidate06(t)])

    oos06 = sorted(selected06["oos_2024_plus"], key=lambda t: t["net_return"], reverse=True)
    total_net06 = sum(t["net_return"] for t in oos06)
    results["06_candidate_oos_concentration"] = {
        "top_3_share_of_simple_net_return_pct": round(sum(t["net_return"] for t in oos06[:3]) / total_net06 * 100, 2) if total_net06 else None,
        "excluding_top_3": metrics(oos06[3:]),
        "excluding_top_5": metrics(oos06[5:]),
    }

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "05_candidate_oos": results["05_candidate"]["oos_2024_plus"],
        "05_filtered_retest_independent_oos": results["05_filtered_retest_independent"]["oos_2024_plus"],
        "05_filtered_retest_concentration": results["05_filtered_retest_oos_concentration"],
        "05_filtered_retest_writeoff_stress": results["05_filtered_retest_delisting_writeoff_stress"],
        "05_candidate_7_session_oos": results["05_candidate_7_session_close_mark_exit"]["oos_2024_plus"],
        "06_candidate_oos": results["06_candidate_activity_gt_2_5"]["oos_2024_plus"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
