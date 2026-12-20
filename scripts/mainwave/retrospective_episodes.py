"""Retrospective price-outcome labels, kept separate from causal model signals.

A candidate is an ex-post swing low followed by a material advance. The future
window is used ONLY to label the outcome; PIT observations are matched afterwards.
"""
from __future__ import annotations

from typing import Any, Dict, List


def detect_price_verified_wave_candidates(
    rows: List[Dict[str, Any]],
    min_advance_pct: float = 40.0,
    forward_sessions: int = 120,
    pivot_radius: int = 5,
    merge_gap_sessions: int = 20,
) -> List[Dict[str, Any]]:
    """Find local swing lows whose next 120 sessions contain >=40% advance.

    This is a retrospective outcome definition, not an actionable signal or
    proof of a fundamental cause. Adjacent qualifying pivots are consolidated.
    """
    candidates: List[Dict[str, Any]] = []
    n = len(rows)
    for i, row in enumerate(rows):
        price = row.get("close")
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        left = max(0, i - pivot_radius)
        right = min(n, i + pivot_radius + 1)
        local = [r.get("close") for r in rows[left:right]
                 if isinstance(r.get("close"), (int, float)) and r.get("close") > 0]
        if not local or price > min(local):
            continue
        future = [(j, rows[j].get("close"))
                  for j in range(i + 1, min(n, i + forward_sessions + 1))
                  if isinstance(rows[j].get("close"), (int, float))
                  and rows[j].get("close") > 0]
        if not future:
            continue
        peak_idx, peak_price = max(future, key=lambda item: item[1])
        advance = (peak_price / price - 1.0) * 100.0
        if advance < min_advance_pct:
            continue
        candidates.append({
            "trough_index": i,
            "trough_date": row["date"],
            "trough_close": round(price, 4),
            "peak_index": peak_idx,
            "peak_date": rows[peak_idx]["date"],
            "peak_close": round(peak_price, 4),
            "advance_pct": round(advance, 2),
            "forward_sessions_to_peak": peak_idx - i,
        })

    # Nearby pivots usually describe the same advance. Keep the deepest low
    # within each cluster; do not count every small dip as a new launch.
    clusters: List[List[Dict[str, Any]]] = []
    for item in candidates:
        if not clusters or item["trough_index"] - clusters[-1][-1]["trough_index"] > merge_gap_sessions:
            clusters.append([item])
        else:
            clusters[-1].append(item)
    waves = []
    for number, cluster in enumerate(clusters, 1):
        anchor = min(cluster, key=lambda item: item["trough_close"])
        start_idx = anchor["trough_index"]
        prior_signals = [
            (j, rows[j]) for j in range(max(0, start_idx - 60), start_idx + 1)
            if rows[j].get("stage") in ("WATCH", "TRIGGER")
        ]
        earliest = prior_signals[0] if prior_signals else None
        trigger = next(((j, r) for j, r in prior_signals if r.get("stage") == "TRIGGER"), None)
        waves.append({
            "episode_id": number,
            "outcome_label": "RETROSPECTIVE_PRICE_VERIFIED_CANDIDATE",
            "anchor_date": anchor["trough_date"],
            "anchor_close": anchor["trough_close"],
            "peak_date": anchor["peak_date"],
            "peak_close": anchor["peak_close"],
            "advance_pct": anchor["advance_pct"],
            "sessions_to_peak": anchor["forward_sessions_to_peak"],
            "qualifying_pivots_merged": len(cluster),
            "earliest_pit_observation_date_within_60_sessions": earliest[1]["date"] if earliest else None,
            "earliest_pit_observation_stage": earliest[1].get("stage") if earliest else None,
            "trigger_date_within_60_sessions": trigger[1]["date"] if trigger else None,
            "lead_sessions_from_earliest_observation_to_anchor": start_idx - earliest[0] if earliest else None,
            "definition": f"local close trough (±{pivot_radius} sessions) followed by >= {min_advance_pct:.0f}% advance within {forward_sessions} sessions; ex-post label only",
        })
    return waves


def audit_retrospective_candidate_timeline(
    rows: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    lookback_sessions: int = 120,
) -> List[Dict[str, Any]]:
    """Align ex-post price candidates with strictly pre-anchor PIT observations.

    The candidate anchor is selected using future price outcomes, but this audit
    only reads daily rows from the lookback window through the anchor itself.
    It reports WATCH, TRIGGER, lifecycle and verified-driver observations
    separately; a broad WATCH is never presented as an actionable lead signal.
    """
    index_by_date = {str(row.get("date")): i for i, row in enumerate(rows)}
    audits: List[Dict[str, Any]] = []
    for candidate in candidates:
        anchor_date = str(candidate.get("anchor_date") or "")
        if anchor_date not in index_by_date:
            continue
        anchor_idx = index_by_date[anchor_date]
        start_idx = max(0, anchor_idx - max(1, lookback_sessions))
        window = rows[start_idx:anchor_idx + 1]

        stage_changes: List[Dict[str, Any]] = []
        prior_stage = object()
        for row in window:
            stage = row.get("stage") or "NONE"
            if stage != prior_stage:
                stage_changes.append({"date": row.get("date"), "stage": stage})
                prior_stage = stage

        first_watch = next((r for r in window if r.get("stage") == "WATCH"), None)
        first_trigger = next((r for r in window if r.get("stage") == "TRIGGER"), None)

        lifecycle_changes: List[Dict[str, Any]] = []
        prior_lifecycle = object()
        for row in window:
            lifecycle = row.get("mainwave_path_status") or (
                (row.get("base_lifecycle") or {}).get("status")
            ) or "UNKNOWN"
            if lifecycle != prior_lifecycle:
                lifecycle_changes.append({"date": row.get("date"), "status": lifecycle})
                prior_lifecycle = lifecycle

        driver_observations: List[Dict[str, Any]] = []
        first_driver = None
        first_earnings_precursor = None
        for row in window:
            candidates_today = row.get("mainwave_driver_candidates") or []
            qualified_today = row.get("mainwave_qualified_types") or []
            precursor = (row.get("earnings_precursor_observation") or {}).get("status")
            if precursor and precursor not in (
                "NO_VERIFIED_FINANCIAL_PRECURSOR", "NO_CURRENT_FINANCIAL_EVIDENCE"
            ) and first_earnings_precursor is None:
                first_earnings_precursor = row
            if candidates_today or qualified_today:
                observation = {
                    "date": row.get("date"),
                    "driver_candidates": candidates_today,
                    "qualified_types": qualified_today,
                    "mainwave_type": row.get("mainwave_type"),
                    "current_driver_event_count": row.get("mainwave_current_driver_event_count"),
                    "earnings_precursor_status": precursor,
                }
                driver_observations.append(observation)
                if first_driver is None:
                    first_driver = row

        # Audit unified launch timing against each ex-post episode using
        # only PIT observations through the anchor date. This exposes both
        # missed early launches and late re-acceleration mislabels in batch.
        launch_observations: List[Dict[str, Any]] = []
        for row in window:
            unified = row.get("unified_mainwave_observation") or {}
            timing = unified.get("launch_timing_classification")
            if timing in ("EARLY_LAUNCH_CANDIDATE", "LATE_STAGE_REACCELERATION_REVIEW"):
                launch_observations.append({
                    "date": row.get("date"),
                    "timing_classification": timing,
                    "launch_point_candidate": unified.get("launch_point_candidate"),
                    "causal_confirmation_status": unified.get("causal_confirmation_status"),
                    "qualified_mainwave_types": unified.get("qualified_mainwave_types", []),
                    "driver_candidate_types": unified.get("driver_candidate_types", []),
                    "risk_review_required": unified.get("risk_review_required"),
                })

        def lead(row: Dict[str, Any] | None) -> int | None:
            if row is None:
                return None
            return anchor_idx - index_by_date[str(row.get("date"))]

        audits.append({
            "episode_id": candidate.get("episode_id"),
            "anchor_date": anchor_date,
            "lookback_sessions": lookback_sessions,
            "lookback_start_date": window[0].get("date") if window else None,
            "observation_cutoff": "ANCHOR_DATE_INCLUSIVE_NO_POST_ANCHOR_ROWS",
            "first_watch_date": first_watch.get("date") if first_watch else None,
            "first_watch_lead_sessions": lead(first_watch),
            "first_trigger_date": first_trigger.get("date") if first_trigger else None,
            "first_trigger_lead_sessions": lead(first_trigger),
            "first_verified_driver_observation_date": first_driver.get("date") if first_driver else None,
            "first_verified_driver_lead_sessions": lead(first_driver),
            "first_earnings_precursor_observation_date": first_earnings_precursor.get("date") if first_earnings_precursor else None,
            "first_earnings_precursor_lead_sessions": lead(first_earnings_precursor),
            "technical_stage_transitions": stage_changes,
            "lifecycle_status_transitions": lifecycle_changes,
            "verified_driver_observations": driver_observations,
            "unified_launch_timing_observations": launch_observations,
            "first_early_launch_candidate_date": next((x["date"] for x in launch_observations if x["timing_classification"] == "EARLY_LAUNCH_CANDIDATE"), None),
            "first_reacceleration_review_date": next((x["date"] for x in launch_observations if x["timing_classification"] == "LATE_STAGE_REACCELERATION_REVIEW"), None),
            "launch_timing_audit_scope": "PIT observations only, from lookback start through anchor date inclusive; no post-anchor rows",
            "classification": "EX_POST_CANDIDATE_WITH_PRE_ANCHOR_PIT_TRACE_NOT_A_CONFIRMED_LAUNCH",
        })
    return audits
