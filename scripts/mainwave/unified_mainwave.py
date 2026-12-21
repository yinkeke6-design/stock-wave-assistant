"""Unified observation gate connecting repricing evidence and causal main-wave types.

This is a research candidate layer, not a confirmed launch point or trade signal.
"""
from __future__ import annotations

from datetime import date

from mainwave.mainwave_types import MAX_ACTIVE_AGE_SESSIONS, TYPE_EVENTS


DRIVER_FRESHNESS_MAX_AGE_DAYS = 90
PERSISTENT_IGNITION_REFRESH_MAX_AGE_SESSIONS = 126
PERSISTENT_DRIVER_EVENT_TYPES = {
    "mass_production_started", "product_reliability_qualified",
    "customer_qualification_passed", "design_win",
    "asset_contribution_verified", "synergy_realized", "acquisition_completed",
}


def evaluate_unified_mainwave_observation(
    *,
    asof_date: str,
    technical_stage: str | None,
    early_repricing_observation: dict | None,
    mainwave_type_classification: dict | None,
    technical_context: dict | None = None,
) -> dict:
    """Fuse causal evidence, repricing, and point-in-time risk guards.

    Guards use only evidence and market data available on the as-of date.
    They remain research observations, not trade signals.
    """
    repricing = early_repricing_observation or {}
    types = mainwave_type_classification or {}
    technical_context = technical_context or {}
    effective_asof = repricing.get("asof_date") or asof_date
    tier = repricing.get("tier") or "证据不足"
    score = repricing.get("evidence_score")
    try:
        score = float(score) if score is not None else 0.0
    except (TypeError, ValueError):
        score = 0.0
    group_count = int(repricing.get("evidence_group_count") or 0)
    qualified_types = list(types.get("qualified_types") or [])
    driver_candidates = list(types.get("driver_candidates") or [])
    verified_event_count = int(repricing.get("verified_pit_event_count") or 0)
    counter_evidence_count = int(repricing.get("counter_evidence_count") or 0)

    ret20 = technical_context.get("ret20_pct")
    ret60 = technical_context.get("ret60_pct")
    ma20 = technical_context.get("ma20")
    ma60 = technical_context.get("ma60")
    pos250 = technical_context.get("pos250_pct")
    breakout_60d = technical_context.get("close_vs_prior_60d_high_pct")
    close_vs_ma20 = technical_context.get("close_vs_ma20_pct")
    close_vs_ma60 = technical_context.get("close_vs_ma60_pct")
    ma20_slope = technical_context.get("ma20_vs_prior_ma20_pct")
    drawdown_60d = technical_context.get("drawdown_from_60d_high_pct")
    volatility_ratio = technical_context.get("recent_to_prior_volatility_ratio")
    risk_blockers = []

    # A driver is not a perpetual catalyst. Demote only when verified events
    # exist, at least one has a valid non-future public date, and none is within
    # the 90-calendar-day freshness window. Missing/invalid dates do not imply
    # staleness; persistent milestones need explicit refreshed evidence.
    events = repricing.get("verified_pit_events") or []
    event_ages = []
    event_age_pairs = []
    try:
        asof = date.fromisoformat(str(effective_asof)[:10])
    except (TypeError, ValueError):
        asof = None
    if asof is not None and events:
        for event in events:
            if not isinstance(event, dict):
                continue
            try:
                age = (asof - date.fromisoformat(
                    str(event.get("first_public_date") or "")[:10]
                )).days
            except (TypeError, ValueError):
                continue
            if age >= 0:
                event_ages.append(age)
                event_age_pairs.append((event, age))
    candidate_event_types = set().union(*(
        TYPE_EVENTS.get(name, set()) for name in driver_candidates
    )) if driver_candidates else set()
    qualified_event_types = set().union(*(
        TYPE_EVENTS.get(name, set()) for name in qualified_types
    )) if qualified_types else set()

    def event_is_fresh(event: dict, age_days: int) -> bool:
        event_type = str(event.get("event_type") or "")
        max_age_sessions = MAX_ACTIVE_AGE_SESSIONS.get(event_type)
        age_sessions = event.get("age_sessions")
        # Persistent milestones remain in the historical company-growth ledger,
        # but are not perpetual ignition catalysts. Run #160 exposed false
        # confirmations when 239- and 501-session-old milestones were still
        # treated as fresh. Require a shorter refresh window for launch timing;
        # later public lifecycle evidence can refresh the milestone explicitly.
        if event_type in PERSISTENT_DRIVER_EVENT_TYPES:
            if isinstance(max_age_sessions, int) and isinstance(age_sessions, int):
                return 0 <= age_sessions <= min(
                    max_age_sessions, PERSISTENT_IGNITION_REFRESH_MAX_AGE_SESSIONS
                )
            return 0 <= age_days <= DRIVER_FRESHNESS_MAX_AGE_DAYS
        # One-off catalysts must satisfy BOTH the 90-calendar-day gate and their
        # event-specific session limit, so long session horizons cannot refresh
        # stale acquisitions, financings, or policy announcements.
        if not 0 <= age_days <= DRIVER_FRESHNESS_MAX_AGE_DAYS:
            return False
        if isinstance(max_age_sessions, int) and isinstance(age_sessions, int):
            return 0 <= age_sessions <= max_age_sessions
        return True

    fresh_events = [
        event for event, age_days in event_age_pairs
        if event_is_fresh(event, age_days)
    ]
    fresh_event_count = len(fresh_events)
    fresh_qualified_event_count = sum(
        event.get("event_type") in qualified_event_types for event in fresh_events
    )
    fresh_candidate_event_count = sum(
        event.get("event_type") in candidate_event_types for event in fresh_events
    )
    persistent_event_count = sum(
        1 for event in events
        if isinstance(event, dict)
        and event.get("event_type") in PERSISTENT_DRIVER_EVENT_TYPES
        and str(event.get("first_public_date") or "")[:10] <= str(effective_asof)[:10]
    )
    # A verified production/customer/asset milestone is a continuing state,
    # not a one-day headline. Do not expire it solely because its first public
    # date is old; require an explicit stop/reversal event in a later registry.
    stale_driver_evidence = (
        bool(events) and bool(event_ages)
        and fresh_event_count == 0 and persistent_event_count == 0
    )
    if stale_driver_evidence:
        risk_blockers.append("VERIFIED_DRIVER_EVIDENCE_STALE")

    # Very large 20/60-session advances near the upper range are late-stage
    # extension risk. The 70th percentile boundary is deliberately tested
    # against the June-2015 false candidate; it is not a universal buy/sell rule.
    if (
        isinstance(ret20, (int, float)) and ret20 >= 50
        and isinstance(ret60, (int, float)) and ret60 >= 80
        and isinstance(pos250, (int, float)) and pos250 >= 70
    ):
        risk_blockers.append("EXTREME_SHORT_TERM_EXTENSION")

    if (
        isinstance(ma20, (int, float)) and isinstance(ma60, (int, float))
        and ma20 < ma60
        and isinstance(ret20, (int, float)) and ret20 <= 10
        and isinstance(ret60, (int, float)) and ret60 >= 20
    ):
        risk_blockers.append("BEARISH_MA_ALIGNMENT_WITH_STALLED_SHORT_MOMENTUM")

    # A weak rebound while price remains below a falling medium-term average
    # is not a fresh ignition: this catches the Aug-2015 false reactivation
    # that slipped through when 60-session return fell just below 20%.
    if (
        isinstance(ma20, (int, float)) and isinstance(ma60, (int, float))
        and ma20 < ma60
        and isinstance(ret20, (int, float)) and ret20 < 10
        and isinstance(ret60, (int, float)) and 0 <= ret60 < 20
    ):
        risk_blockers.append("WEAK_REBOUND_BELOW_MEDIUM_TERM_TREND")

    # Once both short- and medium-term returns turn negative below the
    # medium-term average, an old catalyst cannot keep a WATCH candidate alive.
    if (
        isinstance(ma20, (int, float)) and isinstance(ma60, (int, float))
        and ma20 < ma60
        and isinstance(ret20, (int, float)) and ret20 < 0
        and isinstance(ret60, (int, float)) and ret60 < 0
    ):
        risk_blockers.append("BEARISH_TREND_DETERIORATION")

    # A causal price breakout must remain observable even when the legacy
    # base-shape classifier returns no stage. This path is deliberately narrow:
    # a current PIT driver, a close above the prior 60-session high, positive
    # 20/60-session returns, bullish MA alignment, and a close above MA20.
    # It is a research launch candidate, never a confirmed launch or trade.
    independent_driver_backed_breakout = bool(
        technical_stage is None
        and (qualified_types or driver_candidates)
        and isinstance(breakout_60d, (int, float)) and breakout_60d > 0
        and isinstance(ret20, (int, float)) and ret20 > 0
        and isinstance(ret60, (int, float)) and ret60 > 0
        and isinstance(ma20, (int, float)) and isinstance(ma60, (int, float))
        and ma20 >= ma60
        and isinstance(close_vs_ma20, (int, float)) and close_vs_ma20 > 0
    )

    strong_confluence = (
        tier == "多类证据共振观察" and score >= 5.5 and group_count >= 5
    )
    # A pullback-recovery ignition is a separate route from a 60-session
    # breakout. It requires a currently qualified causal type, strong PIT
    # repricing confluence, price reclaiming both short/medium averages,
    # a rising MA20, positive but not extended 20/60-session returns,
    # a controlled drawdown from the 60-session high, and volatility
    # compression. It is intentionally unavailable to partial driver labels.
    recovery_ignition_candidate = bool(
        technical_stage in ("WATCH", None)
        and not risk_blockers
        and strong_confluence
        and bool(qualified_types)
        and verified_event_count > 0
        # A historical persistent milestone is not a current ignition catalyst
        # unless fresh PIT evidence refreshes it; old production milestones alone
        # must not keep a recovery candidate alive for years.
        and fresh_event_count > 0
        and fresh_qualified_event_count > 0
        and isinstance(ret20, (int, float)) and 0 < ret20 <= 15
        and isinstance(ret60, (int, float)) and 0 < ret60 <= 20
        and isinstance(close_vs_ma20, (int, float)) and close_vs_ma20 > 0
        and isinstance(close_vs_ma60, (int, float)) and close_vs_ma60 > 0
        and isinstance(ma20_slope, (int, float)) and ma20_slope > 0
        and isinstance(drawdown_60d, (int, float)) and -20 <= drawdown_60d <= -2
        and isinstance(volatility_ratio, (int, float)) and volatility_ratio <= 1.05
        and isinstance(pos250, (int, float)) and pos250 <= 85
        and isinstance(breakout_60d, (int, float)) and breakout_60d <= 0
    )

    # Early-transition route: surface the first orderly reclaim while a
    # causal driver is still a candidate (not yet price-qualified). This is
    # deliberately an unconfirmed launch candidate; it must not promote the
    # causal type or create a trade signal. It targets the 2014-05-28 pattern:
    # close reclaimed MA20/MA60 before MA20 slope turned positive.
    early_transition_candidate = bool(
        technical_stage == "WATCH"
        and not risk_blockers
        and strong_confluence
        and bool(driver_candidates)
        # Require at least two distinct public disclosure dates. A single
        # annual-report filing can contain many metrics; event-row count alone
        # must not masquerade as independent confirmation.
        and int(repricing.get("verified_pit_disclosure_date_count") or 0) >= 2
        and fresh_candidate_event_count > 0
        and isinstance(ret20, (int, float)) and 0 < ret20 <= 15
        and isinstance(ret60, (int, float)) and -5 <= ret60 <= 15
        and isinstance(close_vs_ma20, (int, float)) and close_vs_ma20 > 0
        and isinstance(close_vs_ma60, (int, float)) and close_vs_ma60 > 0
        and isinstance(drawdown_60d, (int, float)) and -20 <= drawdown_60d <= -5
        and isinstance(volatility_ratio, (int, float)) and volatility_ratio <= 0.90
        and isinstance(pos250, (int, float)) and pos250 <= 85
        and isinstance(breakout_60d, (int, float)) and breakout_60d <= 0
    )

    driver_backed = bool(qualified_types or driver_candidates)
    driver_type_qualified = bool(qualified_types)
    technical_observation_present = (
        technical_stage in ("WATCH", "TREND", "TRIGGER")
        or independent_driver_backed_breakout
        or recovery_ignition_candidate
        or early_transition_candidate
    )
    candidate = bool(
        technical_observation_present
        and not risk_blockers
        and (
            strong_confluence
            or (driver_backed and tier in ("增强观察", "多类证据共振观察"))
        )
    )

    if risk_blockers:
        status = "RISK_BLOCKED_TECHNICAL_EXHAUSTION_OR_STALE_DRIVER"
    elif candidate and driver_type_qualified:
        status = "DRIVER_BACKED_MAINWAVE_CANDIDATE"
    elif candidate and driver_backed:
        status = "DRIVER_CATALYST_EXPECTATION_CANDIDATE"
    elif candidate:
        status = "MULTI_EVIDENCE_PRE_IGNITION_CANDIDATE"
    elif strong_confluence and not technical_observation_present:
        status = "REPRICING_CONFLUENCE_AWAITING_TECHNICAL_OBSERVATION"
    elif tier == "增强观察":
        status = "EARLY_REPRICING_WATCH"
    elif tier == "初步观察":
        status = "INITIAL_REPRICING_OBSERVATION"
    else:
        status = "NO_UNIFIED_CANDIDATE"

    launch_point_candidate = bool(
        candidate and (
            technical_stage == "TRIGGER" or independent_driver_backed_breakout
            or recovery_ignition_candidate or early_transition_candidate
        )
    )
    # Separate an early launch from a later-stage re-acceleration. These
    # labels use only as-of-session returns and position; they do not erase
    # the underlying driver-backed breakout observation.
    late_stage_breakout = bool(
        independent_driver_backed_breakout
        and isinstance(pos250, (int, float)) and pos250 >= 90
        and (
            (isinstance(ret20, (int, float)) and ret20 >= 15)
            or (isinstance(ret60, (int, float)) and ret60 >= 35)
        )
    )
    initial_launch_candidate = bool(launch_point_candidate and not late_stage_breakout)
    reacceleration_candidate = bool(launch_point_candidate and late_stage_breakout)
    # Confirm ignition only when a currently qualified causal type and a
    # fresh matching PIT disclosure coincide with a price trigger/recovery.
    # Partial-driver early transitions remain WATCH candidates; counter-evidence
    # and late-stage re-acceleration cannot be promoted to initial ignition.
    launch_point_confirmed = bool(
        launch_point_candidate
        and driver_type_qualified
        and fresh_qualified_event_count > 0
        and not risk_blockers
        and counter_evidence_count == 0
        and not late_stage_breakout
        and (
            technical_stage == "TRIGGER"
            or independent_driver_backed_breakout
            or recovery_ignition_candidate
        )
    )
    if launch_point_candidate and early_transition_candidate:
        launch_point_candidate_status = "PARTIAL_PIT_DRIVER_EARLY_TREND_RECLAIM"
    elif launch_point_candidate and recovery_ignition_candidate:
        launch_point_candidate_status = "DRIVER_BACKED_PULLBACK_RECOVERY_WITH_VERIFIED_CAUSAL_TYPE"
    elif launch_point_candidate and independent_driver_backed_breakout and qualified_types:
        launch_point_candidate_status = "DRIVER_BACKED_60D_BREAKOUT_WITH_VERIFIED_CAUSAL_TYPE"
    elif launch_point_candidate and independent_driver_backed_breakout:
        launch_point_candidate_status = "DRIVER_BACKED_60D_BREAKOUT_WITH_PARTIAL_CAUSAL_EVIDENCE"
    elif launch_point_candidate and qualified_types:
        launch_point_candidate_status = "TECHNICAL_TRIGGER_WITH_VERIFIED_CAUSAL_TYPE"
    elif launch_point_candidate and (driver_candidates or verified_event_count):
        launch_point_candidate_status = "TECHNICAL_TRIGGER_WITH_PARTIAL_CAUSAL_EVIDENCE"
    elif launch_point_candidate:
        launch_point_candidate_status = "TECHNICAL_TRIGGER_WITHOUT_VERIFIED_CAUSAL_DRIVER"
    elif candidate and technical_stage == "WATCH":
        launch_point_candidate_status = "PRE_IGNITION_WATCH_ONLY"
    elif candidate and technical_stage == "TREND":
        launch_point_candidate_status = "TREND_CONTINUATION_NOT_INITIAL_LAUNCH"
    else:
        launch_point_candidate_status = "NO_LAUNCH_POINT_CANDIDATE"

    # Lifecycle phase is an as-of observation label, not a trade signal.
    # Recovery is checked before early transition because both can coexist
    # during a confirmed-driver pullback/reclaim.
    if risk_blockers:
        launch_lifecycle_phase = "STRUCTURAL_RISK_BLOCKED"
    elif launch_point_confirmed:
        launch_lifecycle_phase = "IGNITION_CONFIRMED_PIT_STATE"
    elif recovery_ignition_candidate:
        launch_lifecycle_phase = "PULLBACK_RECOVERY_IGNITION_CANDIDATE"
    elif early_transition_candidate:
        launch_lifecycle_phase = "INITIAL_IGNITION_EARLY_TRANSITION_CANDIDATE"
    elif reacceleration_candidate:
        launch_lifecycle_phase = "LATE_STAGE_REACCELERATION_REVIEW"
    elif candidate and technical_stage == "TREND":
        launch_lifecycle_phase = "TREND_CONTINUATION_OBSERVATION"
    elif candidate and technical_stage == "WATCH":
        launch_lifecycle_phase = "PRE_IGNITION_WATCH"
    elif candidate:
        launch_lifecycle_phase = "MAINWAVE_CANDIDATE_UNCLASSIFIED"
    else:
        launch_lifecycle_phase = "NO_ACTIVE_MAINWAVE_PHASE"

    if qualified_types:
        causal_status = "VERIFIED_CAUSAL_TYPE"
    elif driver_candidates or verified_event_count:
        causal_status = "PARTIAL_PIT_CAUSAL_EVIDENCE"
    else:
        causal_status = "NO_VERIFIED_CAUSAL_DRIVER"

    return {
        "schema_version": "unified-mainwave-observation-v4",
        "asof_date": effective_asof,
        "status": status,
        "candidate": candidate,
        "strong_repricing_confluence": strong_confluence,
        "evidence_score": round(score, 2),
        "evidence_group_count": group_count,
        "repricing_tier": tier,
        "technical_stage": technical_stage,
        "technical_observation_present": technical_observation_present,
        "technical_confirmation_status": (
            "TRIGGER_OR_TREND" if technical_stage in ("TRIGGER", "TREND")
            else "DRIVER_BACKED_PULLBACK_RECOVERY" if recovery_ignition_candidate
            else "PIT_DRIVER_EARLY_TREND_RECLAIM" if early_transition_candidate
            else "DRIVER_BACKED_60D_BREAKOUT" if independent_driver_backed_breakout
            else "WATCH_ONLY" if technical_stage == "WATCH"
            else "NO_TECHNICAL_STAGE"
        ),
        "causal_confirmation_status": causal_status,
        "driver_candidates": driver_candidates,
        "qualified_mainwave_types": qualified_types,
        "driver_candidate_types": driver_candidates,
        "driver_type_qualified": driver_type_qualified,
        "verified_pit_event_count": verified_event_count,
        "verified_pit_disclosure_date_count": int(repricing.get("verified_pit_disclosure_date_count") or 0),
        "verified_pit_source_count": int(repricing.get("verified_pit_source_count") or 0),
        "driver_event_age_days": event_ages,
        "driver_fresh_event_count_type_aware": fresh_event_count,
        "driver_fresh_event_count_90d": fresh_event_count,
        "driver_fresh_qualified_event_count_type_aware": fresh_qualified_event_count,
        "driver_fresh_qualified_event_count_90d": fresh_qualified_event_count,
        "driver_fresh_candidate_event_count_type_aware": fresh_candidate_event_count,
        "driver_fresh_candidate_event_count_90d": fresh_candidate_event_count,
        "driver_persistent_event_count": persistent_event_count,
        "driver_evidence_stale": stale_driver_evidence,
        "counter_evidence_count": counter_evidence_count,
        "risk_review_required": counter_evidence_count > 0 or bool(risk_blockers),
        "technical_risk_blockers": risk_blockers,
        "technical_context_asof": {
            "ret20_pct": ret20, "ret60_pct": ret60, "ma20": ma20,
            "ma60": ma60, "pos250_pct": pos250,
            "close_vs_ma20_pct": close_vs_ma20,
            "close_vs_ma60_pct": close_vs_ma60,
            "ma20_vs_prior_ma20_pct": ma20_slope,
            "drawdown_from_60d_high_pct": drawdown_60d,
            "recent_to_prior_volatility_ratio": volatility_ratio,
        },
        "independent_driver_backed_breakout": independent_driver_backed_breakout,
        "recovery_ignition_candidate": recovery_ignition_candidate,
        "early_transition_candidate": early_transition_candidate,
        "launch_point_candidate": launch_point_candidate,
        "initial_launch_candidate": initial_launch_candidate,
        "reacceleration_candidate": reacceleration_candidate,
        "launch_timing_classification": (
            "LATE_STAGE_REACCELERATION_REVIEW" if reacceleration_candidate
            else "EARLY_LAUNCH_CANDIDATE" if initial_launch_candidate
            else "NOT_A_LAUNCH_TRIGGER"
        ),
        "launch_point_candidate_status": launch_point_candidate_status,
        "launch_lifecycle_phase": launch_lifecycle_phase,
        "launch_point_confirmed": launch_point_confirmed,
        "launch_confirmation_status": (
            "IGNITION_CONFIRMED_PIT_STATE" if launch_point_confirmed
            else "UNCONFIRMED_CANDIDATE_OR_WATCH"
        ),
        "trade_signal": "NONE",
        "interpretation": (
            "Unified PIT research observation only. Verified driver evidence "
            "may be demoted when stale, while persistent production/customer/"
            "asset milestones remain active until explicitly reversed; extreme "
            "extension and bearish-trend guards also block candidates. A qualified-driver pullback-recovery route requires positive MA20 slope; a separate early-transition route may surface a controlled reclaim with fresh candidate-type PIT evidence before type qualification, but remains unconfirmed. Missing causal evidence remains unconfirmed. "
            "No forward outcome or retrospective price label is used."
        ),
    }
