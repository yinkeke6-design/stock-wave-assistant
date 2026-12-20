#!/usr/bin/env python3
"""Research-only audit of point-in-time catalyst freshness; never changes candidates."""
import argparse
import json
from datetime import date
from pathlib import Path

HORIZONS = (20, 60, 120)
AGE_LIMITS = (60, 90, 120, 150, 180, 270)
TARGET_DATES = ("2014-01-06", "2015-06-16", "2015-08-12", "2015-08-18", "2026-01-12")


def event_age_days(asof, event):
    first_public = event.get("first_public_date")
    if not first_public:
        return None
    try:
        age = (date.fromisoformat(asof) - date.fromisoformat(first_public)).days
    except (TypeError, ValueError):
        return None
    return age if age >= 0 else None


def freshness_for_row(row, max_age_days):
    repricing = row.get("early_repricing_observation") or {}
    events = repricing.get("verified_pit_events") or []
    if not events:
        return {"event_count": 0, "fresh_count": 0, "stale_count": 0,
                "stale_only": False, "event_ages": []}
    ages = [event_age_days(row.get("date", ""), e) for e in events]
    valid = [age for age in ages if age is not None]
    fresh = sum(age <= max_age_days for age in valid)
    return {
        "event_count": len(events),
        "fresh_count": fresh,
        "stale_count": len(valid) - fresh,
        "stale_only": bool(valid) and fresh == 0,
        "event_ages": ages,
    }


def cluster_dates(rows, keep):
    hits = [i for i, flag in enumerate(keep) if flag]
    groups = []
    for i in hits:
        if not groups or i - groups[-1][-1] > 3:
            groups.append([i])
        else:
            groups[-1].append(i)
    return [{"first_date": rows[g[0]].get("date"),
             "last_date": rows[g[-1]].get("date"), "n_days": len(g),
             "idx": g[0]} for g in groups]


def forward_path(closes, idx, horizon):
    if idx + horizon >= len(closes) or closes[idx] <= 0:
        return None
    entry = closes[idx]
    path = closes[idx + 1:idx + horizon + 1]
    peak = path[0]
    drawdown = 0.0
    for value in path:
        if peak > 0:
            drawdown = min(drawdown, (value / peak - 1) * 100)
        peak = max(peak, value)
    return {"return_pct": round((path[-1] / entry - 1) * 100, 2),
            "mae_pct": round((min(path) / entry - 1) * 100, 2),
            "path_drawdown_pct": round(drawdown, 2)}


def evaluate(rows, max_age_days):
    details = [freshness_for_row(row, max_age_days) for row in rows]
    original = [(row.get("unified_mainwave_observation") or {}).get("candidate") is True
                for row in rows]
    keep = [candidate and not detail["stale_only"]
            for candidate, detail in zip(original, details)]
    clusters = cluster_dates(rows, keep)
    closes = [float(row.get("close") or 0) for row in rows]
    outcomes = {}
    for horizon in HORIZONS:
        values = [v for c in clusters
                  if (v := forward_path(closes, c["idx"], horizon)) is not None]
        returns = sorted(v["return_pct"] for v in values)
        outcomes[str(horizon)] = {
            "n": len(values), "positive": sum(x > 0 for x in returns),
            "median_return_pct": returns[len(returns) // 2] if returns else None,
            "mae_le_minus20": sum(v["mae_pct"] <= -20 for v in values),
            "worst_mae_pct": min((v["mae_pct"] for v in values), default=None),
        }
    by_date = {row.get("date"): i for i, row in enumerate(rows)}
    target_retention = {}
    for target in TARGET_DATES:
        idx = by_date.get(target)
        target_retention[target] = bool(idx is not None and keep[idx])
    stale_dates = [rows[i].get("date") for i, d in enumerate(details)
                   if original[i] and d["stale_only"]]
    return {
        "max_event_age_days": max_age_days,
        "candidate_days_before": sum(original),
        "candidate_days_after": sum(keep),
        "stale_only_candidate_days_demoted": sum(original[i] and details[i]["stale_only"]
                                                  for i in range(len(rows))),
        "candidate_clusters_after": len(clusters),
        "stale_only_candidate_dates_sample": stale_dates[:30],
        "target_date_retention": target_retention,
        "forward_outcomes": outcomes,
        "clusters": [{k: v for k, v in c.items() if k != "idx"} for c in clusters],
    }


def run(paths):
    windows = []
    for path in paths:
        report = json.loads(path.read_text(encoding="utf-8"))
        rows = report.get("daily_states") or []
        windows.append({
            "driver_lookback_sessions": report.get("driver_lookback_sessions"),
            "sessions_scanned": len(rows),
            "scenarios": [evaluate(rows, age) for age in AGE_LIMITS],
        })
    return {
        "schema_version": "mainwave-pit-driver-freshness-audit-v1",
        "research_only": True,
        "candidate_generation_modified": False,
        "event_age_limits_days": list(AGE_LIMITS),
        "windows": windows,
        "methodology": {
            "freshness_rule": "candidate is demoted only when it has verified PIT events but none with a parseable first_public_date inside the tested age limit",
            "no_event_rule": "no verified event is not treated as stale; pre-ignition observations remain visible",
            "date_basis": "first_public_date to asof date, calendar days; future-dated or malformed events are not counted as fresh",
            "limitations": "calendar-age thresholds are hypotheses, not universal event expiry; persistent production/customer milestones may remain valid longer and require explicit state evidence",
            "prohibited_use": "evaluation only; does not alter model candidates or trade signals",
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    paths = sorted(Path(args.input_dir).glob("CHANGDIAN-FOUR-TYPE-REPLAY-*.json"))
    if len(paths) != 3:
        raise SystemExit(f"expected 3 replay windows, got {len(paths)}")
    output = run(paths)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"windows": [x["driver_lookback_sessions"] for x in output["windows"]],
                      "age_limits": output["event_age_limits_days"],
                      "research_only": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
