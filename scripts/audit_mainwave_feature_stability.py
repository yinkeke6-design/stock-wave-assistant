#!/usr/bin/env python3
"""Audit whether pre-launch candidate features are stable across historical eras.

Exploratory event-label analysis only. Future maximum-close labels are not
executable returns and do not establish causality or a profitable strategy.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

FEATURES = {
    "base_width_pct": "Prior 120-stock-session high-low range / signal close (%)",
    "amount_ratio_5_20": "5-session mean amount / 20-session mean amount",
    "vol_ratio_20_60": "20/60-session standard-deviation ratio of daily pctChg (NOT volume)",
    "distance_to_120d_high_pct": "(Prior 120-session high - signal close) / signal close (%)",
    "turn": "Turnover field on signal date",
}
ERAS = {
    "1991-2009": lambda y: 1991 <= y <= 2009,
    "2010-2018": lambda y: 2010 <= y <= 2018,
    "2019-2026": lambda y: 2019 <= y <= 2026,
}

def quartiles(rows, feature, label, threshold=50.0):
    valid = [r for r in rows if r.get(feature) is not None and r.get(label) is not None]
    valid.sort(key=lambda r: float(r[feature]))
    n = len(valid)
    out = []
    for q in range(4):
        lo = q * n // 4
        hi = (q + 1) * n // 4
        part = valid[lo:hi]
        vals = [float(r[label]) for r in part]
        out.append({
            "quartile": q + 1,
            "n": len(part),
            "hit_50pct_max_close_pct": round(sum(v >= threshold for v in vals) / len(vals) * 100, 2) if vals else None,
            "median_future_max_close_return_pct": round(sorted(vals)[len(vals)//2], 2) if vals else None,
            "feature_min": round(float(part[0][feature]), 4) if part else None,
            "feature_max": round(float(part[-1][feature]), 4) if part else None,
        })
    return out

def summarize(rows, horizon):
    label = f"future_return_{horizon}d"
    complete = [r for r in rows if r.get(label) is not None]
    values = sorted(float(r[label]) for r in complete)
    def pct(threshold):
        return round(sum(v >= threshold for v in values) / len(values) * 100, 2) if values else None
    return {
        "candidate_events": len(rows),
        "complete_labels": len(complete),
        "incomplete_labels": len(rows) - len(complete),
        "coverage_pct": round(len(complete) / len(rows) * 100, 2) if rows else None,
        "hit_rates_by_future_max_close_return_pct": {str(t): pct(t) for t in (20, 30, 50, 80, 100, 150)},
        "median_future_max_close_return_pct": round(values[len(values)//2], 2) if values else None,
    }

def build_report(data):
    rows = data["events"]
    result = {
        "status": "exploratory_feature_stability_audit_not_strategy",
        "source_status": data.get("status"),
        "event_count": len(rows),
        "method": {
            "labels": "maximum adjusted close return over the next N eligible stock-traded bars; thresholds are percentage points (50 means +50%)",
            "feature_quartiles": "within each cohort, sort candidates by feature and split into four near-equal groups; report future-label hit rate",
            "eras": list(ERAS),
            "feature_definitions": FEATURES,
        },
        "horizons": {},
        "warnings": [
            "A future maximum close is not a buy-and-hold return, executable fill, or strategy win rate.",
            "No matched non-candidate control group, drawdown path, costs, slippage, or point-in-time industry/news/fundamental evidence is included.",
            "Historical era differences may reflect market structure, listing/universe coverage, survivorship, and corporate-action data quality.",
            "vol_ratio_20_60 is calculated from daily pctChg standard deviation; it is return-volatility contraction/expansion, not trading-volume ratio.",
        ],
    }
    for h in (60, 120, 180, 250):
        label = f"future_return_{h}d"
        horizon = {"all_candidates": summarize(rows, h), "cohorts": {}}
        for cohort, predicate in ERAS.items():
            cohort_rows = [r for r in rows if predicate(int(str(r["signal_date"])[:4]))]
            complete = [r for r in cohort_rows if r.get(label) is not None]
            section = {"summary": summarize(cohort_rows, h), "feature_quartiles": {}}
            for feature in FEATURES:
                section["feature_quartiles"][feature] = quartiles(complete, feature, label)
            horizon["cohorts"][cohort] = section
        horizon["all_feature_quartiles"] = {
            feature: quartiles([r for r in rows if r.get(label) is not None], feature, label)
            for feature in FEATURES
        }
        result["horizons"][f"{h}d"] = horizon
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    data = json.loads(Path(a.input).read_text(encoding="utf-8"))
    if data.get("status") != "exploratory_main_wave_event_discovery_not_strategy":
        raise SystemExit("Unexpected input status; refusing to audit")
    if not isinstance(data.get("events"), list):
        raise SystemExit("Missing events array")
    report = build_report(data)
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["horizons"]["120d"]["all_candidates"], ensure_ascii=False))

if __name__ == "__main__":
    main()
