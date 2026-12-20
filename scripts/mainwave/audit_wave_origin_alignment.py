#!/usr/bin/env python3
"""Compare retrospective price-wave anchors with PIT model observations.

Research-only: retrospective pivots grade model timing; they never generate
model candidates or live trading signals.
"""
import argparse
import json
from pathlib import Path

ROUTES = ("launch_point_candidate", "initial_launch_candidate",
          "recovery_ignition_candidate", "early_transition_candidate",
          "reacceleration_candidate")


def segment_waves(rows, advance_pct=40.0, reversal_pct=20.0):
    rows = sorted(rows, key=lambda x: x["date"])
    prices = [float(x["close"]) for x in rows]
    waves, mode = [], "trough"
    low = high = prices[0]
    low_i = high_i = 0
    for i, price in enumerate(prices):
        if mode == "trough":
            if price < low:
                low, low_i = price, i
            if price >= low * (1 + advance_pct / 100):
                mode, high, high_i = "peak", price, i
        else:
            if price > high:
                high, high_i = price, i
            if price <= high * (1 - reversal_pct / 100):
                if high / low >= 1 + advance_pct / 100:
                    waves.append((low_i, high_i, i))
                mode, low, low_i = "trough", price, i
    if mode == "peak" and high / low >= 1 + advance_pct / 100:
        waves.append((low_i, high_i, len(rows) - 1))
    merged = []
    for a, b, end in waves:
        if merged and a - merged[-1][0] <= 20:
            old_a, old_b, old_end, members = merged[-1]
            merged[-1] = (a if prices[a] < prices[old_a] else old_a,
                          b if prices[b] > prices[old_b] else old_b,
                          max(end, old_end), members + 1)
        else:
            merged.append((a, b, end, 1))
    return merged


def audit_scan(scan, advance_pct=40.0, reversal_pct=20.0, radius=20):
    rows = sorted(scan["daily_states"], key=lambda x: x["date"])
    waves = segment_waves(rows, advance_pct, reversal_pct)
    output = []
    for number, (a, b, end, members) in enumerate(waves, 1):
        lo, hi = max(0, a - radius), min(len(rows) - 1, a + radius)
        window = rows[lo:hi + 1]
        candidates, routes = [], []
        qualified = []
        for row in window:
            obs = row.get("unified_mainwave_observation") or {}
            if obs.get("candidate"):
                candidates.append(row["date"])
            if any(obs.get(flag) for flag in ROUTES):
                routes.append(row["date"])
            for kind in obs.get("qualified_mainwave_types", []) or []:
                qualified.append({"date": row["date"], "type": kind})
        anchor_date = rows[a]["date"]
        first_candidate = candidates[0] if candidates else None
        first_route = routes[0] if routes else None
        output.append({
            "wave_id": number, "anchor_date": anchor_date,
            "peak_date": rows[b]["date"], "confirmation_date": rows[end]["date"],
            "anchor_close": float(rows[a]["close"]), "peak_close": float(rows[b]["close"]),
            "advance_pct": round((float(rows[b]["close"]) / float(rows[a]["close"]) - 1) * 100, 2),
            "subswings_merged": members,
            "candidate_dates_within_radius": candidates,
            "route_dates_within_radius": routes,
            "first_candidate_alignment": (
                "PRE_ANCHOR" if first_candidate and first_candidate <= anchor_date else
                "POST_ANCHOR" if first_candidate else "NONE"),
            "first_route_alignment": (
                "PRE_ANCHOR" if first_route and first_route <= anchor_date else
                "POST_ANCHOR" if first_route else "NONE"),
            "qualified_driver_observations": qualified,
        })
    counts = {}
    route_counts = {}
    for wave in output:
        key = wave["first_candidate_alignment"]
        counts[key] = counts.get(key, 0) + 1
        key = wave["first_route_alignment"]
        route_counts[key] = route_counts.get(key, 0) + 1
    return {
        "schema_version": "changdian-wave-origin-alignment-audit-v1",
        "research_only": True, "code": scan.get("code", "sh.600584"),
        "scan_start": scan.get("scan_start"), "scan_end": scan.get("scan_end"),
        "sessions_scanned": len(rows),
        "segmentation": {"advance_pct": advance_pct, "reversal_pct": reversal_pct,
                         "trough_merge_sessions": 20, "evaluation_radius_sessions": radius,
                         "retrospective_only": True},
        "candidate_alignment_counts": counts,
        "route_alignment_counts": route_counts,
        "wave_count": len(output), "waves": output,
        "warning": "Retrospective pivots are grading labels only, not real-time launch dates, causal proof, or trade signals.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--advance-pct", type=float, default=40.0)
    parser.add_argument("--reversal-pct", type=float, default=20.0)
    parser.add_argument("--radius", type=int, default=20)
    args = parser.parse_args()
    scan = json.loads(Path(args.scan).read_text(encoding="utf-8"))
    result = audit_scan(scan, args.advance_pct, args.reversal_pct, args.radius)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"wave_count": result["wave_count"],
                      "candidate_alignment_counts": result["candidate_alignment_counts"],
                      "route_alignment_counts": result["route_alignment_counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
