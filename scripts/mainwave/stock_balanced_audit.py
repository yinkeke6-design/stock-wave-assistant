#!/usr/bin/env python3
"""Stock-balanced robustness summary for retrospective main-wave event pilots.

The event labels remain retrospective price-acceleration clusters. This report
reduces repeated-event dominance by first taking each stock's median, then
summarizing across stocks. It is descriptive and is not a prediction test.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional

WINDOWS = ("20", "40", "60")
HORIZONS = ("20", "40", "60")
FEATURES = (
    "volatility_ratio",
    "higher_low_pct",
    "close_vs_ma20_pct",
    "close_vs_prior_60d_high_pct",
    "amount_late_vs_early_ratio",
    "turnover_late_vs_early_ratio",
)


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _median(values: List[float]) -> Optional[float]:
    return round(median(values), 4) if values else None


def _feature_vector(evidence: Dict[str, Any]) -> Dict[str, Optional[float]]:
    vol = evidence.get("volatility") or {}
    downside = evidence.get("downside_exhaustion") or {}
    trend = evidence.get("trend_recovery") or {}
    breakout = evidence.get("breakout") or {}
    bands = [
        band for band in (evidence.get("consolidation_duration_sensitivity") or {}).values()
        if isinstance(band, dict) and (band.get("sessions") or 0) >= 60
    ]

    def band_median(key: str) -> Optional[float]:
        values = [_number(band.get(key)) for band in bands]
        return _median([value for value in values if value is not None])

    return {
        "volatility_ratio": _number(vol.get("recent_to_prior_volatility_ratio")),
        "higher_low_pct": _number(downside.get("recent_20d_low_vs_prior_60d_low_pct")),
        "close_vs_ma20_pct": _number(trend.get("close_vs_ma20_pct")),
        "close_vs_prior_60d_high_pct": _number(breakout.get("close_vs_prior_60d_high_pct")),
        "amount_late_vs_early_ratio": band_median("amount_late_vs_early_ratio"),
        "turnover_late_vs_early_ratio": band_median("turnover_late_vs_early_ratio"),
    }


def _summarize_stock_balanced(by_stock: Dict[str, List[float]]) -> Dict[str, Any]:
    stock_medians = {code: median(values) for code, values in by_stock.items() if values}
    values = list(stock_medians.values())
    return {
        "stocks_available": len(values),
        "stock_median_median": _median(values),
        "stock_positive_rate_pct": round(
            sum(value > 0 for value in values) / len(values) * 100.0, 2
        ) if values else None,
        "stock_medians": {
            code: round(value, 4) for code, value in sorted(stock_medians.items())
        },
    }


def build_stock_balanced_audit(report: Dict[str, Any]) -> Dict[str, Any]:
    stock_reports = report.get("stock_reports") or []
    output: Dict[str, Any] = {}
    for window in WINDOWS:
        outcomes_by_horizon: Dict[str, Dict[str, List[float]]] = {
            horizon: {} for horizon in HORIZONS
        }
        features_by_key: Dict[str, Dict[str, List[float]]] = {
            feature: {} for feature in FEATURES
        }
        event_snapshot_count = 0
        stocks_with_snapshots = set()
        for stock in stock_reports:
            code = str(stock.get("code") or "")
            if not code:
                continue
            for event in stock.get("events") or []:
                snapshot = (event.get("pre_event_snapshots") or {}).get(window) or {}
                if snapshot.get("status") != "AVAILABLE":
                    continue
                event_date = ((event.get("retrospective_episode_label") or {}).get("signal_start_date"))
                snapshot_date = snapshot.get("snapshot_date")
                if not event_date or not snapshot_date or snapshot_date >= event_date:
                    continue
                event_snapshot_count += 1
                stocks_with_snapshots.add(code)
                for horizon in HORIZONS:
                    value = _number(
                        (snapshot.get("forward_close_returns_pct") or {}).get(horizon)
                    )
                    if value is not None:
                        outcomes_by_horizon[horizon].setdefault(code, []).append(value)
                evidence = ((snapshot.get("features") or {}).get("technical_path_evidence") or {})
                vector = _feature_vector(evidence)
                for feature, value in vector.items():
                    if value is not None:
                        features_by_key[feature].setdefault(code, []).append(value)

        output[window] = {
            "event_snapshots": event_snapshot_count,
            "stocks_with_valid_pre_event_snapshots": len(stocks_with_snapshots),
            "forward_returns_stock_balanced": {
                horizon: _summarize_stock_balanced(values)
                for horizon, values in outcomes_by_horizon.items()
            },
            "technical_features_stock_balanced": {
                feature: _summarize_stock_balanced(values)
                for feature, values in features_by_key.items()
            },
        }

    return {
        "schema_version": "mainwave-stock-balanced-audit-v1",
        "research_only": True,
        "source_schema_version": report.get("schema_version"),
        "universe_sample_count": (report.get("universe_design") or {}).get("sampled_stock_count"),
        "universe_total_count": (report.get("universe_design") or {}).get("securities_master_count"),
        "event_label": (
            "Retrospective clusters of rolling 60-trading-session close return >=30%; "
            "not exact launch dates or confirmed main waves."
        ),
        "aggregation": (
            "For each stock, take the median across its eligible event snapshots first; "
            "then summarize across stocks. Missing values are excluded, never filled with zero."
        ),
        "windows_sessions_before_retrospective_threshold": [20, 40, 60],
        "stock_balanced_results": output,
        "limitations": [
            "Repeated events within a stock are correlated; stock-level medians reduce but do not eliminate dependence.",
            "This is not a covariate-matched comparison and has no confidence intervals or significance test.",
            "The source pilot is a stratified sample, not the full securities universe.",
            "Outcomes are adjusted close-to-close returns, not executable fills; costs, slippage and drawdown are not included.",
            "Technical features are not causal evidence; policy, industry, company fundamentals and institutional flows are not included here."
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = json.loads(Path(args.input).read_text(encoding="utf-8"))
    result = build_stock_balanced_audit(source)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "schema_version": result["schema_version"],
        "universe_sample_count": result["universe_sample_count"],
        "stock_counts_by_window": {
            key: value["stocks_with_valid_pre_event_snapshots"]
            for key, value in result["stock_balanced_results"].items()
        },
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
