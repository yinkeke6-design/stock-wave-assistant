#!/usr/bin/env python3
"""Causal daily rolling state scan for one issuer; observation labels only."""
from __future__ import annotations

import argparse
from bisect import bisect_left
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from mainwave.market_engine import compute_technical_features, load_stock_bars
from mainwave.retrospective_episodes import detect_price_verified_wave_candidates, audit_retrospective_candidate_timeline
from mainwave.early_repricing import evaluate_early_repricing
from mainwave.company_growth import evaluate_company_growth
from mainwave.earnings_precursor import evaluate_earnings_precursor_observation
from mainwave.mainwave_types import classify_mainwave_types, earnings_acceleration_is_current, split_current_driver_events
from mainwave.stage_machine import advance_base_lifecycle, evaluate_stage, evaluate_dynamic_base_candidates
from mainwave.unified_mainwave import evaluate_unified_mainwave_observation


def compact_state(technical: Dict[str, Any], result: Dict[str, Any], lifecycle: Optional[Dict[str, Any]] = None, fundamental_events: Optional[List[Dict[str, Any]]] = None, driver_events: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    continuation = result.get("continuation_path") or {}
    asof_date = str(technical.get("asof_date") or "")
    company_growth = evaluate_company_growth(
        asof_date=asof_date, events=fundamental_events
    )
    # The historical trajectory uses all known events; all live radar and
    # driver paths must use only the bounded, non-stale PIT evidence window.
    causal_events = driver_events if driver_events is not None else fundamental_events
    current_driver_events, stale_driver_evidence = split_current_driver_events(causal_events)
    dynamic_base_candidates = evaluate_dynamic_base_candidates(
        technical=technical, fundamental_events=current_driver_events
    )
    early_repricing = evaluate_early_repricing(
        asof_date=asof_date,
        technical_path_evidence=technical.get("technical_path_evidence"),
        dynamic_base_candidates=dynamic_base_candidates,
        fundamental_events=current_driver_events,
    )
    # Keep the all-history trajectory for longitudinal company research, but
    # calculate a separate as-of observation from currently active PIT drivers.
    # This prevents old milestones from masquerading as today's growth catalyst.
    current_company_growth = evaluate_company_growth(
        asof_date=asof_date, events=current_driver_events
    )
    event_types = {
        str(event.get("event_type") or "")
        for event in (current_driver_events or []) if isinstance(event, dict)
        and bool(str(event.get("first_public_date") or "")[:10])
        and str(event.get("first_public_date") or "")[:10] <= asof_date
        and event.get("pit_verified") is True
        and event.get("beneficiary_verified") is True
        and event.get("evidence_grade") in ("A", "B")
        and bool(event.get("source_url"))
    }
    # Four causal paths run on every daily snapshot. No shared base-shape gate:
    # each path needs its own PIT event evidence and corroboration.
    ret20 = technical.get("stock_ret20_pct")
    ret60 = technical.get("stock_ret60_pct")
    ma20 = technical.get("ma20")
    close = technical.get("adj_close")
    technical_confirmation = {
        "price_trend_confirmed": bool(
            isinstance(ret20, (int, float)) and ret20 > 0
            and isinstance(ret60, (int, float)) and ret60 > 0
            and isinstance(ma20, (int, float)) and isinstance(close, (int, float))
            and close > ma20
        )
    }
    company_operating_confirmation = {
        "customer_or_production_validation": bool(event_types & {
            "customer_qualification_passed", "product_reliability_qualified", "design_win", "order_confirmed", "order_activity_increased",
            "repeat_order", "mass_production_started",
        }),
        "orders_or_production_confirmed": bool(event_types & {
            "order_confirmed", "order_activity_increased", "repeat_order", "mass_production_started",
        }),
        "earnings_acceleration_confirmed": earnings_acceleration_is_current(current_driver_events),
        "asset_contribution_or_synergy_verified": bool(event_types & {
            "asset_contribution_verified", "synergy_realized",
        }),
    }
    industry_confirmation = {
        "company_exposure_verified": any(
            isinstance(event, dict) and event.get("company_exposure_verified") is True
            and bool(str(event.get("first_public_date") or "")[:10])
            and str(event.get("first_public_date") or "")[:10] <= asof_date
            and event.get("pit_verified") is True
            and event.get("beneficiary_verified") is True
            and event.get("evidence_grade") in ("A", "B")
            and bool(event.get("source_url"))
            for event in (current_driver_events or [])
        ),
        "supply_demand_improving": bool(event_types & {
            "industry_demand_recovery", "industry_supply_tightening",
            "industry_price_recovery", "industry_inventory_decline",
        }),
    }
    earnings_precursor_observation = evaluate_earnings_precursor_observation(
        asof_date=asof_date, events=current_driver_events
    )
    mainwave_type_classification = classify_mainwave_types(
        asof_date=asof_date,
        events=current_driver_events,
        technical_confirmation=technical_confirmation,
        company_operating_confirmation=company_operating_confirmation,
        industry_confirmation=industry_confirmation,
    )
    held_state = evaluate_stage(technical=technical, position_held=True)
    lifecycle_status = lifecycle.get("status") if isinstance(lifecycle, dict) else "NOT_ESTABLISHED"
    technical_stage = result.get("stage")
    if lifecycle_status == "BASE_WATCH" and technical_stage == "TRIGGER":
        integration_status = "PRE_BREAKOUT_TECHNICAL_TRIGGER"
        integration_reason = (
            "The technical classifier entered TRIGGER while the persisted base lifecycle "
            "remains in BASE_WATCH. This is a pre-breakout observation, not proof of future "
            "acceleration and not a trade signal; retain the exact as-of date for lead-time tests."
        )
    elif lifecycle_status in ("BREAKOUT_CONFIRMED", "PULLBACK_RETEST", "BREAKOUT_RECLAIMED") and technical_stage is None:
        integration_status = "LIFECYCLE_BREAKOUT_TECHNICAL_STAGE_UNQUALIFIED"
        integration_reason = (
            "The persisted base lifecycle has advanced, but the independent six-stage classifier "
            "has no qualified stage on this date. Preserve both facts; do not promote the lifecycle "
            "to a buy signal or erase its pre-breakout base evidence."
        )
    elif lifecycle_status == "BASE_WATCH" and technical_stage is None:
        integration_status = "BASE_OBSERVATION_TECHNICAL_STAGE_UNQUALIFIED"
        integration_reason = "A qualified base is being tracked by the lifecycle; the independent technical stage is not qualified."
    elif technical_stage is not None and lifecycle_status not in ("NOT_ESTABLISHED", "BLOCKED_DATA_GAP"):
        integration_status = "BOTH_PATHS_OBSERVABLE"
        integration_reason = "Lifecycle and technical stage are both available; their evidence remains separately auditable."
    else:
        integration_status = "INDEPENDENT_PATHS"
        integration_reason = "The lifecycle and technical stage are independent observations and are not forcibly reconciled."
    path_integration = {
        "status": integration_status,
        "lifecycle_status": lifecycle_status,
        "technical_stage": technical_stage,
        "technical_status": result.get("status"),
        "base_valid_current_window": result.get("base_valid"),
        "observation_only": True,
        "trade_signal": "NONE",
        "reason": integration_reason,
    }
    return {
        "date": technical.get("asof_date"),
        "stage": result.get("stage"),
        "status": result.get("status"),
        "stage_path": result.get("stage_path"),
        "long_base_stage_before_continuation": result.get("long_base_stage_before_continuation"),
        "base_valid": result.get("base_valid"),
        "base_lifecycle": lifecycle,
        # Explicit overlay keeps the historical lifecycle visible alongside
        # the independent technical stage; it never promotes a trade signal.
        "mainwave_path_status": lifecycle_status,
        "mainwave_path_anchor_date": lifecycle.get("base_anchor_date") if isinstance(lifecycle, dict) else None,
        "mainwave_path_breakout_date": lifecycle.get("breakout_date") if isinstance(lifecycle, dict) else None,
        "mainwave_path_observation_only": True,
        "mainwave_path_trade_signal": "NONE",
        "path_integration": path_integration,
        "path_integration_status": integration_status,
        "continuation_status": continuation.get("status"),
        "continuation_eligible": bool(continuation.get("eligible")),
        "trade_signal": "NONE",
        "close": technical.get("adj_close"),
        "ma20": technical.get("ma20"),
        "ma60": technical.get("ma60"),
        "ret20_pct": technical.get("stock_ret20_pct"),
        "ret60_pct": technical.get("stock_ret60_pct"),
        "pos250_pct": technical.get("pos_in_250d_pct"),
        "base120_width_pct": technical.get("base_120d_width_pct"),
        "base250_width_pct": technical.get("base_250d_width_pct"),
        "base_6_24m_width_pct": technical.get("base_6_to_24m_width_pct"),
        "base_width_gates": result.get("base_width_gates"),
        "long_base_evidence": result.get("long_base_evidence"),
        # Preserve the exact classifier inputs/decision at each as-of date.
        # Without these fields, a historical TRIGGER cannot be audited for
        # persistence or for the specific gate that failed on the next session.
        "technical_stage_before_evidence_gate": result.get("technical_stage_before_evidence_gate"),
        "technical_stage_signals": result.get("signals"),
        "technical_stage_reason": result.get("reason"),
        "technical_stage_evidence_gated": result.get("evidence_gated"),
        "radar_confirmation_gates": result.get("radar_confirmation_gates"),
        "radar_confirmation_valid": result.get("radar_confirmation_valid"),
        # Keep the exact VCP range/ATR/realized-volatility diagnostics in each
        # causal daily snapshot; otherwise the new measurement cannot be audited
        # against historical triggers or compared across the same as-of dates.
        "vcp_measurement": technical.get("vcp"),
        "technical_path_evidence": technical.get("technical_path_evidence"),
        "technical_path_evidence_status": (technical.get("technical_path_evidence") or {}).get("status"),
        # Parallel dynamic-base hypotheses are persisted per as-of session.
        # They remain observation-only and do not alter the legacy base gate.
        "dynamic_base_candidates": dynamic_base_candidates,
        "early_repricing_observation": early_repricing,
        # Backward-compatible cumulative trajectory; not a current catalyst label.
        "company_growth_observation": company_growth,
        "company_growth_historical_trajectory": company_growth,
        "company_growth_current_observation": current_company_growth,
        "company_growth_current_evidence_count": sum((current_company_growth.get("pillar_event_counts") or {}).values()),
        "company_growth_current_evidence_definition": "Current commercial/operating growth milestones across technology, customer, production, financial, industry and asset pillars; excludes support-only capital/policy/M&A and risk events.",
        "mainwave_type_classification": mainwave_type_classification,
        "unified_mainwave_observation": evaluate_unified_mainwave_observation(
            asof_date=asof_date,
            technical_stage=result.get("stage"),
            early_repricing_observation=early_repricing,
            mainwave_type_classification=mainwave_type_classification,
            technical_context={
                "ret20_pct": technical.get("stock_ret20_pct"),
                "ret60_pct": technical.get("stock_ret60_pct"),
                "ma20": technical.get("ma20"),
                "ma60": technical.get("ma60"),
                "pos250_pct": technical.get("pos_in_250d_pct"),
                "close_vs_prior_60d_high_pct": (
                    (technical.get("technical_path_evidence") or {}).get("breakout") or {}
                ).get("close_vs_prior_60d_high_pct"),
                "close_vs_ma20_pct": (
                    (technical.get("technical_path_evidence") or {}).get("trend_recovery") or {}
                ).get("close_vs_ma20_pct"),
                "close_vs_ma60_pct": (
                    (technical.get("technical_path_evidence") or {}).get("trend_recovery") or {}
                ).get("close_vs_ma60_pct"),
                "ma20_vs_prior_ma20_pct": (
                    (technical.get("technical_path_evidence") or {}).get("trend_recovery") or {}
                ).get("ma20_vs_prior_ma20_pct"),
                "drawdown_from_60d_high_pct": (
                    (technical.get("technical_path_evidence") or {}).get("downside_exhaustion") or {}
                ).get("drawdown_from_60d_high_pct"),
                "recent_to_prior_volatility_ratio": (
                    (technical.get("technical_path_evidence") or {}).get("volatility") or {}
                ).get("recent_to_prior_volatility_ratio"),
            },
        ),
        # Financial precursor is a shadow observation only; it never promotes a driver candidate or trade signal.
        "earnings_precursor_observation": earnings_precursor_observation,
        "mainwave_stale_driver_evidence": stale_driver_evidence,
        "mainwave_current_driver_event_count": len(current_driver_events or []),
        "mainwave_type": mainwave_type_classification.get("mainwave_type"),
        "mainwave_type_input_status": ("PIT_EVENT_ROWS_PRESENT_ASOF" if fundamental_events else "PIT_EVENT_REGISTRY_LOADED_NO_EVENTS_ASOF" if fundamental_events is not None else "NOT_SUPPLIED"),
        "mainwave_driver_candidates": mainwave_type_classification.get("driver_candidates", []),
        "mainwave_qualified_types": mainwave_type_classification.get("qualified_types", []),
        "mainwave_compound": mainwave_type_classification.get("compound", False),
        "dynamic_base_candidate_paths": dynamic_base_candidates.get("candidate_paths", []),
        "ma_bullish_aligned": technical.get("ma_bullish_aligned"),
        "structural_exit_observation": held_state.get("stage") == "EXIT",
        "structural_exit_reason": held_state.get("reason") if held_state.get("stage") == "EXIT" else None,
        "structural_exit_is_trade_signal": False,
    }


def detect_price_acceleration_episodes(
    rows: List[Dict[str, Any]], threshold_pct: float = 30.0, max_gap_sessions: int = 20
) -> List[Dict[str, Any]]:
    """Retrospective descriptive clusters of 60-session advances, not launch signals."""
    qualifying = [
        i for i, row in enumerate(rows)
        if isinstance(row.get("ret60_pct"), (int, float))
        and row["ret60_pct"] >= threshold_pct
        and isinstance(row.get("close"), (int, float))
        and row["close"] > 0
    ]
    if not qualifying:
        return []
    clusters: List[List[int]] = [[qualifying[0]]]
    for idx in qualifying[1:]:
        if idx - clusters[-1][-1] <= max_gap_sessions + 1:
            clusters[-1].append(idx)
        else:
            clusters.append([idx])

    episodes = []
    for number, cluster in enumerate(clusters, start=1):
        first, last = cluster[0], cluster[-1]
        segment = rows[first:last + 1]
        peak_row = max(segment, key=lambda row: row["close"])
        first_close = rows[first]["close"]
        peak_gain = (peak_row["close"] / first_close - 1.0) * 100.0
        episodes.append({
            "candidate_id": number,
            "signal_start_date": rows[first]["date"],
            "signal_end_date": rows[last]["date"],
            "signal_sessions": len(cluster),
            "max_rolling_60d_return_pct": round(
                max(rows[i]["ret60_pct"] for i in cluster), 2
            ),
            "first_signal_close": round(first_close, 4),
            "peak_close_within_signal_cluster": round(peak_row["close"], 4),
            "peak_date_within_signal_cluster": peak_row["date"],
            "first_signal_to_cluster_peak_pct": round(peak_gain, 2),
            "definition": (
                f"retrospective cluster of daily 60-session close returns >= {threshold_pct:.0f}%, "
                f"allowing gaps <= {max_gap_sessions} sessions; not an exact launch date, "
                "not PIT strategy performance, and not a confirmed main-wave label"
            ),
        })
    return episodes


def detect_observation_signal_clusters(
    rows: List[Dict[str, Any]], stage_name: str, max_gap_sessions: int = 1
) -> List[Dict[str, Any]]:
    """Group repeated daily stage labels into one PIT observation cluster.

    A cluster is a single model episode, not a count of successful rallies.
    Only the named stage on its own as-of date is used; no forward return enters
    the grouping rule.
    """
    hits = [i for i, row in enumerate(rows) if row.get("stage") == stage_name]
    if not hits:
        return []
    groups: List[List[int]] = [[hits[0]]]
    for idx in hits[1:]:
        if idx - groups[-1][-1] <= max_gap_sessions + 1:
            groups[-1].append(idx)
        else:
            groups.append([idx])
    result = []
    for number, group in enumerate(groups, start=1):
        first, last = rows[group[0]], rows[group[-1]]
        result.append({
            "candidate_id": number,
            "stage": stage_name,
            "first_date": first["date"],
            "last_date": last["date"],
            "signal_sessions": len(group),
            "calendar_span_sessions": group[-1] - group[0] + 1,
            "dates": [rows[i]["date"] for i in group],
            "classification": "PIT_OBSERVATION_ONLY_NOT_CONFIRMED_MAINWAVE",
        })
    return result



def detect_unified_mainwave_candidate_clusters(
    rows: List[Dict[str, Any]], max_gap_sessions: int = 2
) -> List[Dict[str, Any]]:
    """Cluster unified pre-ignition candidates without using future outcomes."""
    hits = [
        i for i, row in enumerate(rows)
        if (row.get("unified_mainwave_observation") or {}).get("candidate") is True
    ]
    if not hits:
        return []
    groups: List[List[int]] = [[hits[0]]]
    for idx in hits[1:]:
        if idx - groups[-1][-1] <= max_gap_sessions + 1:
            groups[-1].append(idx)
        else:
            groups.append([idx])
    clusters = []
    for number, group in enumerate(groups, 1):
        first, last = rows[group[0]], rows[group[-1]]
        observations = [rows[i].get("unified_mainwave_observation") or {} for i in group]
        strongest = max(observations, key=lambda item: float(item.get("evidence_score") or 0))
        clusters.append({
            "candidate_id": number,
            "first_date": first["date"],
            "last_date": last["date"],
            "sessions": len(group),
            "strongest_evidence_score": strongest.get("evidence_score"),
            "strongest_tier": strongest.get("repricing_tier"),
            "causal_confirmation_statuses": sorted({
                item.get("causal_confirmation_status") for item in observations
            }),
            "technical_confirmation_statuses": sorted({
                item.get("technical_confirmation_status") for item in observations
            }),
            "classification": "UNIFIED_PRE_IGNITION_OBSERVATION_NOT_CONFIRMED_LAUNCH",
        })
    return clusters


def audit_trigger_forward_paths(
    rows: List[Dict[str, Any]],
    trigger_clusters: List[Dict[str, Any]],
    horizons: tuple = (20, 60, 120),
) -> List[Dict[str, Any]]:
    """Ex-post diagnostic of price paths after triggers; never an input to signals."""
    index_by_date = {str(row.get("date")): i for i, row in enumerate(rows)}
    audits: List[Dict[str, Any]] = []
    for cluster in trigger_clusters:
        trigger_date = str(cluster.get("first_date") or "")
        if trigger_date not in index_by_date:
            continue
        start_index = index_by_date[trigger_date]
        start_close = rows[start_index].get("close")
        if not isinstance(start_close, (int, float)) or start_close <= 0:
            continue
        trigger_row = rows[start_index]
        qualified_types = trigger_row.get("mainwave_qualified_types") or []
        driver_candidates = trigger_row.get("mainwave_driver_candidates") or []
        if qualified_types:
            same_day_driver_status = "SAME_DAY_GROWTH_DRIVER_QUALIFIED"
        elif driver_candidates:
            same_day_driver_status = "SAME_DAY_GROWTH_DRIVER_CANDIDATE_ONLY"
        else:
            same_day_driver_status = "UNCONFIRMED_NO_SAME_DAY_GROWTH_DRIVER"
        item: Dict[str, Any] = {
            "trigger_date": trigger_date,
            "trigger_end_date": cluster.get("last_date"),
            "trigger_sessions": cluster.get("signal_sessions"),
            "classification": "EX_POST_DIAGNOSTIC_ONLY_NOT_A_SIGNAL_OR_RETURN_TEST",
            "same_day_driver_context": {
                "status": same_day_driver_status,
                "mainwave_type": trigger_row.get("mainwave_type"),
                "qualified_types": qualified_types,
                "driver_candidates": driver_candidates,
                "current_driver_event_count": trigger_row.get("mainwave_current_driver_event_count"),
                "stale_driver_evidence": trigger_row.get("mainwave_stale_driver_evidence", []),
                "path_integration_status": trigger_row.get("path_integration_status"),
                "asof_only": True,
                "future_events_used": False,
                "interpretation": (
                    "Same-day PIT growth evidence is recorded independently of the technical trigger; "
                    "absence of a qualified driver does not erase the technical observation."
                ),
            },
            "horizons": {},
        }
        for horizon in horizons:
            window = rows[start_index:start_index + horizon + 1]
            closes = [row.get("close") for row in window]
            valid = len(window) == horizon + 1 and all(
                isinstance(value, (int, float)) and value > 0 for value in closes
            )
            if not valid:
                item["horizons"][str(horizon)] = {"status": "INCOMPLETE_FORWARD_WINDOW"}
                continue
            peak_index = max(range(len(closes)), key=lambda i: closes[i])
            running_peak = closes[0]
            max_drawdown = 0.0
            for value in closes:
                running_peak = max(running_peak, value)
                max_drawdown = min(max_drawdown, (value / running_peak - 1.0) * 100.0)
            item["horizons"][str(horizon)] = {
                "status": "COMPLETE_EX_POST_WINDOW",
                "peak_close_gain_pct": round((closes[peak_index] / start_close - 1.0) * 100.0, 2),
                "peak_close_date": window[peak_index].get("date"),
                "end_close_return_pct": round((closes[-1] / start_close - 1.0) * 100.0, 2),
                "max_close_drawdown_pct": round(max_drawdown, 2),
            }
        audits.append(item)
    return audits

def summarize_launch_observations(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Separate ex-ante observations, lifecycle milestones and hindsight labels."""
    trigger = detect_observation_signal_clusters(rows, "TRIGGER", max_gap_sessions=0)
    watch = detect_observation_signal_clusters(rows, "WATCH", max_gap_sessions=0)
    trigger_forward_paths = audit_trigger_forward_paths(rows, trigger)
    price_candidates = detect_price_verified_wave_candidates(rows)
    candidate_timeline_audits = audit_retrospective_candidate_timeline(rows, price_candidates, lookback_sessions=120)
    unified_candidate_clusters = detect_unified_mainwave_candidate_clusters(rows)
    lifecycle_first_dates: Dict[str, List[str]] = {}
    previous = None
    for row in rows:
        status = ((row.get("base_lifecycle") or {}).get("status")
                  or row.get("mainwave_path_status") or "UNKNOWN")
        if status != previous and status not in ("UNKNOWN", "NOT_ESTABLISHED", "BASE_WATCH"):
            lifecycle_first_dates.setdefault(status, []).append(row["date"])
        previous = status
    return {
        "technical_trigger_cluster_count": len(trigger),
        "technical_trigger_clusters": trigger,
        "trigger_forward_path_audit": trigger_forward_paths,
        "watch_cluster_count": len(watch),
        "watch_clusters": watch,
        "lifecycle_milestone_counts": {k: len(v) for k, v in lifecycle_first_dates.items()},
        "lifecycle_milestone_dates": lifecycle_first_dates,
        "retrospective_acceleration_episode_count": len(detect_price_acceleration_episodes(rows)),
        "price_verified_wave_candidate_count": len(price_candidates),
        "price_verified_wave_candidates": price_candidates,
        "price_candidate_pre_anchor_timeline_audit_count": len(candidate_timeline_audits),
        "price_candidate_pre_anchor_timeline_audits": candidate_timeline_audits,
        "price_candidate_timeline_audit_definition": "Each ex-post price candidate is aligned with stage/lifecycle/PIT driver observations from the prior 120 sessions through its anchor date only; WATCH, TRIGGER, financial precursor and verified driver are reported separately. This audit is not a live signal.",
        "unified_mainwave_candidate_cluster_count": len(unified_candidate_clusters),
        "unified_mainwave_candidate_clusters": unified_candidate_clusters,
        "unified_mainwave_candidate_definition": "Unified candidates fuse early repricing evidence with causal main-wave classification; strong technical confluence may be surfaced without a verified driver, but remains explicitly unconfirmed and never emits a trade signal.",
        "counting_rule": (
            "TRIGGER/WATCH clusters are grouped only by adjacent as-of trading sessions "
            "(allowing one intervening non-hit session). Lifecycle milestones are separate "
            "state transitions. Retrospective acceleration episodes are never counted as "
            "ex-ante launch signals."
        ),
        "confirmed_mainwave_launch_points": None,
        "confirmed_mainwave_count_status": "NOT_ESTABLISHED_BY_OBSERVATION_CLASSIFIER",
        "explicit_trade_signals": sum(1 for row in rows if row.get("trade_signal") not in (None, "NONE")),
    }


def summarize_timeline(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    stage_days = Counter()
    status_days = Counter()
    first_seen: Dict[str, str] = {}
    episodes: List[Dict[str, Any]] = []
    transitions: List[Dict[str, Any]] = []
    prior_key: Optional[tuple] = None
    current_episode: Optional[Dict[str, Any]] = None

    for row in rows:
        stage = row.get("stage") or "NONE"
        status = row.get("status") or "UNKNOWN"
        stage_days[stage] += 1
        status_days[status] += 1
        if stage != "NONE":
            first_seen.setdefault(stage, row["date"])
        key = (stage, status, row.get("stage_path"), row.get("continuation_status"), row.get("path_integration_status"))
        if key != prior_key:
            if current_episode is not None:
                current_episode["end_date"] = previous_date
                episodes.append(current_episode)
            current_episode = {
                "stage": stage,
                "status": status,
                "stage_path": row.get("stage_path"),
                "continuation_status": row.get("continuation_status"),
                "path_integration_status": row.get("path_integration_status"),
                "start_date": row["date"],
                "end_date": row["date"],
                "sessions": 0,
            }
            if prior_key is not None:
                transitions.append({
                    "date": row["date"],
                    "from": {"stage": prior_key[0], "status": prior_key[1],
                             "stage_path": prior_key[2], "continuation_status": prior_key[3],
                             "path_integration_status": prior_key[4]},
                    "to": {"stage": key[0], "status": key[1],
                           "stage_path": key[2], "continuation_status": key[3],
                           "path_integration_status": key[4]},
                })
            prior_key = key
        current_episode["end_date"] = row["date"]
        current_episode["sessions"] += 1
        previous_date = row["date"]

    if current_episode is not None:
        episodes.append(current_episode)

    continuation_days = sum(1 for row in rows if row.get("continuation_eligible"))
    exit_days = sum(1 for row in rows if row.get("structural_exit_observation"))
    type_names = (
        "TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION",
        "INDUSTRY_CYCLE", "ASSET_REPRICING",
    )
    type_days = {
        name: sum(1 for row in rows
                 if name in (row.get("mainwave_qualified_types") or []))
        for name in type_names
    }
    first_type_dates = {
        name: next((row["date"] for row in rows
                    if name in (row.get("mainwave_qualified_types") or [])), None)
        for name in type_names
    }
    compound_days = sum(1 for row in rows if row.get("mainwave_compound") is True)
    unified_candidates = [
        row for row in rows
        if (row.get("unified_mainwave_observation") or {}).get("candidate") is True
    ]
    unified_candidate_clusters = detect_unified_mainwave_candidate_clusters(rows)
    driver_candidate_days = {
        name: sum(1 for row in rows
                 if name in (row.get("mainwave_driver_candidates") or []))
        for name in type_names
    }
    first_driver_candidate_dates = {
        name: next((row["date"] for row in rows
                    if name in (row.get("mainwave_driver_candidates") or [])), None)
        for name in type_names
    }
    return {
        "sessions_scanned": len(rows),
        "stage_days": dict(sorted(stage_days.items())),
        "status_days": dict(sorted(status_days.items())),
        "first_seen_by_stage": first_seen,
        "continuation_observation_days": continuation_days,
        "continuation_observation_first_date": next(
            (r["date"] for r in rows if r.get("continuation_eligible")), None
        ),
        "structural_exit_observation_days": exit_days,
        "mainwave_driver_candidate_days": driver_candidate_days,
        "mainwave_driver_candidate_first_dates": first_driver_candidate_dates,
        "mainwave_type_observation_days": type_days,
        "mainwave_type_input_status": ("PIT_EVENT_REGISTRY_SUPPLIED" if any(row.get("mainwave_type_input_status") in ("PIT_EVENT_ROWS_PRESENT_ASOF", "PIT_EVENT_REGISTRY_LOADED_NO_EVENTS_ASOF") for row in rows) else "NOT_SUPPLIED"),
        "mainwave_type_first_observed_dates": first_type_dates,
        "compound_mainwave_observation_days": compound_days,
        "unified_mainwave_candidate_days": len(unified_candidates),
        "unified_mainwave_candidate_first_date": unified_candidates[0]["date"] if unified_candidates else None,
        "unified_mainwave_candidate_clusters": unified_candidate_clusters,
        "mainwave_type_summary_interpretation": (
            "Counts are PIT daily observation sessions, not independent launches, "
            "confirmed profitable waves, or trade signals."
        ),
        "state_episode_count": len(episodes),
        "state_episodes": episodes,
        "state_transitions": transitions,
        "price_acceleration_candidates_60d_ge_30pct": detect_price_acceleration_episodes(rows),
        "launch_observation_audit": summarize_launch_observations(rows),
        "price_verified_wave_candidate_count": len(detect_price_verified_wave_candidates(rows)),
        "price_verified_wave_candidates": detect_price_verified_wave_candidates(rows),
        "explicit_trade_signals": 0,
        "interpretation": (
            "Causal as-of daily classification only. Thresholds are provisional; "
            "exit observations are not fills and this is not a profitability test."
        ),
    }


def select_driver_events(events: Optional[List[Dict[str, Any]]], session_index: Dict[str, int],
                         current_index: int, lookback_sessions: int = 252) -> Optional[List[Dict[str, Any]]]:
    """Select only PIT events inside an inclusive trading-session lookback."""
    if lookback_sessions < 1:
        raise ValueError("driver lookback sessions must be >= 1")
    if events is None:
        return None
    lookback_start = max(0, current_index - lookback_sessions + 1)
    # A public disclosure may occur while the stock is suspended, on a holiday,
    # or outside the stock's tradable-session index. Do not drop it merely
    # because its publication date has no bar. Map it to the first tradable
    # session on/after max(first_public_date, first_eligible_session).
    ordered_sessions = sorted(session_index.items(), key=lambda item: item[1])
    session_dates = [item[0] for item in ordered_sessions]
    def is_iso_day(value: str) -> bool:
        return (
            isinstance(value, str) and len(value) == 10
            and value[4:5] == "-" and value[7:8] == "-"
            and value[:4].isdigit() and value[5:7].isdigit() and value[8:10].isdigit()
        )
    can_map_calendar_dates = all(is_iso_day(day) for day in session_dates)
    selected = []
    for event in events:
        if not isinstance(event, dict):
            continue
        public_date = str(event.get("first_public_date") or "")[:10]
        eligible_date = str(event.get("first_eligible_session") or public_date)[:10]
        declared_effective_date = str(event.get("effective_trade_date") or eligible_date)[:10]
        if not public_date or not eligible_date or not declared_effective_date:
            continue
        # Publication time and first executable issuer session are distinct.
        # Explicit effective_trade_date is primary; calendar mapping below is
        # a second safety net for holidays and suspensions.
        effective_date = max(public_date, eligible_date, declared_effective_date)
        if effective_date in session_index:
            effective_session = effective_date
            event_index = session_index[effective_session]
        elif can_map_calendar_dates:
            effective_position = bisect_left(session_dates, effective_date)
            if effective_position >= len(ordered_sessions):
                continue
            effective_session, event_index = ordered_sessions[effective_position]
        else:
            # Non-calendar synthetic session keys are supported for tests and
            # API callers, but cannot be calendar-mapped safely.
            continue
        if lookback_start <= event_index <= current_index:
            row = dict(event)
            row["_effective_session_date"] = effective_session
            row["_age_sessions"] = current_index - event_index
            selected.append(row)
    return selected


def run_scan(code: str, output: Path, start_date: Optional[str] = None,
             end_date: Optional[str] = None,
             fundamental_events_by_date: Optional[Dict[str, List[Dict[str, Any]]]] = None,
             driver_lookback_sessions: int = 252) -> Dict[str, Any]:
    bars = load_stock_bars(code)
    if not bars:
        raise RuntimeError(f"No validated OHLCV bars found for {code}")
    all_dates = [b["date"] for b in bars if b.get("tradestatus") == "1"]
    scan_dates = [d for d in all_dates if (start_date is None or d >= start_date)
                  and (end_date is None or d <= end_date)]
    if not scan_dates:
        raise RuntimeError("No tradable sessions in requested scan range")

    session_index = {day: index for index, day in enumerate(all_dates)}
    states: List[Dict[str, Any]] = []
    lifecycle_state: Optional[Dict[str, Any]] = None
    for asof in scan_dates:
        technical = compute_technical_features(code, asof, bars_override=bars)
        result = evaluate_stage(technical=technical)
        technical["base_valid"] = result.get("base_valid") is True

        # Persist the qualified base across daily snapshots. The anchor range is
        # measured only from the trailing 120 tradable sessions available at
        # this as-of date; no future bar is permitted into the anchor.
        causal_bars = [
            row for row in bars
            if row.get("date", "") <= asof
            and str(row.get("tradestatus") or "").strip() == "1"
            and row.get("adj_close") is not None
        ]
        anchor_window = causal_bars[-120:]
        base_highs = [row.get("adj_high") for row in anchor_window]
        base_lows = [row.get("adj_low") for row in anchor_window]
        if (
            result.get("base_valid") is True
            and len(anchor_window) == 120
            and all(isinstance(v, (int, float)) and v > 0 for v in base_highs + base_lows)
        ):
            technical["base_range_high"] = max(base_highs)
            technical["base_range_low"] = min(base_lows)
            technical["base_width_pct"] = (
                (technical["base_range_high"] / technical["base_range_low"] - 1.0) * 100.0
            )
            technical["base_start_date"] = anchor_window[0].get("date")

        lifecycle = advance_base_lifecycle(
            technical=technical,
            previous_state=lifecycle_state,
        )
        lifecycle_state = lifecycle.get("state")
        # Only externally supplied, date-keyed PIT events are passed to the
        # candidate layer. Missing dates remain unavailable; no event is carried
        # forward from a later snapshot.
        asof_events = [
            event
            for event_date, day_events in (fundamental_events_by_date or {}).items()
            if str(event_date)[:10] <= asof
            for event in day_events
        ] if fundamental_events_by_date is not None else None
        current_index = session_index[asof]
        driver_events = select_driver_events(
            asof_events, session_index, current_index, driver_lookback_sessions
        )
        states.append(compact_state(
            technical, result, lifecycle,
            fundamental_events=asof_events,
            driver_events=driver_events,
        ))

    report = {
        "schema_version": "mainwave-daily-rolling-scan-v2",
        "research_only": True,
        "code": code,
        "price_source": "existing BaoStock daily_all.csv.gz via market_engine",
        "asof_rule": "each row uses only bars with date <= that row's asof_date",
        "scan_start": scan_dates[0],
        "scan_end": scan_dates[-1],
        "bars_loaded": len(bars),
        "driver_lookback_sessions": driver_lookback_sessions,
        "daily_state_summary": summarize_timeline(states),
        "daily_states": states,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default="sh.600584")
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--driver-lookback-sessions", type=int, default=252,
                        help="Inclusive PIT evidence window in trading sessions (default: 252).")
    parser.add_argument("--output", required=True)
    parser.add_argument("--fundamental-events-json",
                        help="Optional JSON object keyed by as-of date; each value is a list of PIT-verified issuer events.")
    args = parser.parse_args()
    events_by_date = None
    if args.fundamental_events_json:
        with open(args.fundamental_events_json, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict) or any(
            not isinstance(k, str) or not isinstance(v, list) for k, v in payload.items()
        ):
            raise ValueError("fundamental-events-json must be an object mapping YYYY-MM-DD to event lists")
        events_by_date = payload
    report = run_scan(args.code, Path(args.output), args.start_date, args.end_date,
                      fundamental_events_by_date=events_by_date,
                      driver_lookback_sessions=args.driver_lookback_sessions)
    summary = report["daily_state_summary"]
    print(json.dumps({
        "code": report["code"], "scan_start": report["scan_start"],
        "scan_end": report["scan_end"], "sessions_scanned": summary["sessions_scanned"],
        "stage_days": summary["stage_days"],
        "continuation_observation_days": summary["continuation_observation_days"],
        "structural_exit_observation_days": summary["structural_exit_observation_days"],
        "state_transitions": len(summary["state_transitions"]),
        "explicit_trade_signals": summary["explicit_trade_signals"],
        "launch_observation_audit": summary["launch_observation_audit"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
