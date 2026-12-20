"""Six-stage Main-Wave state machine with explicit data and base-structure gates.

Confirmed PIT catalyst repricing has its own observation-only path when long-base geometry fails.\nThresholds are provisional screening rules, not a validated trading strategy.
This module emits observation states only and never emits buy/sell instructions.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

STAGES = ("BASE", "WATCH", "TRIGGER", "TREND", "HOLD", "EXIT")

# Conservative initial filters. They must be calibrated only through later
# walk-forward research; until then the output remains an observation label.
DEFAULT_BASE_WIDTH_LIMITS = {
    "base_120d_width_pct": 35.0,
    "base_250d_width_pct": 60.0,
    "base_6_to_24m_width_pct": 80.0,
}


def _number(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def evaluate_continuation_path(*, technical: Dict[str, Any], radar: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Independent observation-only path for an established uptrend's consolidation/reclaim."""
    bars = int(technical.get("tradable_bars_le_asof") or 0)
    close = _number(technical.get("adj_close"))
    ma20 = _number(technical.get("ma20"))
    ma60 = _number(technical.get("ma60"))
    ma120 = _number(technical.get("ma120"))
    ret20 = _number(technical.get("stock_ret20_pct"))
    ret60 = _number(technical.get("stock_ret60_pct"))
    pos250 = _number(technical.get("pos_in_250d_pct"))
    amount_ratio = _number(technical.get("amount_ratio_5_20"))
    vcp = bool((technical.get("vcp") or {}).get("vcp_contracting"))
    false_reclaim = bool(technical.get("false_breakdown_reclaim"))
    risk_block = (radar or {}).get("tier") == "RISK_WARNING"
    consolidation_evidence = []
    if vcp:
        consolidation_evidence.append("VCP_CONTRACTION")
    if false_reclaim:
        consolidation_evidence.append("FALSE_BREAKDOWN_RECLAIM")
    if amount_ratio is not None and amount_ratio <= 0.90:
        consolidation_evidence.append("QUIET_VOLUME_CONSOLIDATION")

    data_ok = (
        technical.get("status") == "COMPUTED_REAL_OHLCV"
        and bars >= 250
        and None not in (close, ma20, ma60, ma120, ret20, ret60, pos250)
    )
    bullish_structure = bool(
        data_ok and technical.get("ma_bullish_aligned") is True
        and close > ma20 > ma60 > ma120
    )
    trend_position = bool(pos250 is not None and pos250 >= 70.0)
    trend_momentum = bool(ret60 is not None and ret60 > 0 and ret20 is not None
                          and ret20 >= -5.0 and ret20 < ret60)
    eligible = bool(
        data_ok and not risk_block and bullish_structure and trend_position
        and trend_momentum and consolidation_evidence
    )
    if not data_ok:
        status = "BLOCKED_DATA_GAP"
        reason = "Real OHLCV history or required trend fields are insufficient."
    elif risk_block:
        status = "BLOCKED_RISK_WARNING"
        reason = "Radar risk warning blocks continuation observation."
    elif eligible:
        status = "OBSERVATION_CANDIDATE"
        reason = (
            "Established bullish trend with positive 60-session momentum, "
            "a controlled 20-session pause/pullback, and independent consolidation evidence; "
            "long-base width limits are intentionally not applied."
        )
    else:
        status = "NOT_QUALIFIED"
        reason = "Trend, 250-session position, controlled pullback, or consolidation evidence gate failed."
    return {
        "status": status,
        "eligible": eligible,
        "asof_date": technical.get("asof_date"),
        "signals": {
            "ma_bullish_aligned": bool(technical.get("ma_bullish_aligned")),
            "pos_in_250d_pct": pos250,
            "stock_ret20_pct": ret20,
            "stock_ret60_pct": ret60,
            "amount_ratio_5_20": amount_ratio,
            "consolidation_evidence": consolidation_evidence,
        },
        "reason": reason,
        "threshold_profile": "PROVISIONAL_OBSERVATION_ONLY_NOT_BACKTEST_VALIDATED",
        "trade_signal": "NONE",
    }


def count_explicit_trade_signals(cases: list[dict]) -> int:
    """Count only non-empty, non-NONE trade signals in case modules."""
    count = 0
    for case in cases:
        state = (case.get("modules") or {}).get("six_stage_state_machine") or {}
        signal = state.get("trade_signal")
        if isinstance(signal, str) and signal.strip() and signal.strip().upper() != "NONE":
            count += 1
    return count



def advance_base_lifecycle(
    *,
    technical: Dict[str, Any],
    previous_state: Optional[Dict[str, Any]] = None,
    max_age_sessions: int = 120,
    breakout_buffer_pct: float = 0.5,
    invalidation_buffer_pct: float = 3.0,
    retest_tolerance_pct: float = 5.0,
) -> Dict[str, Any]:
    """Advance a persisted base through time using only the current as-of bar.

    Caller must feed one real, tradable bar at a time in trading-session order.
    The state is observation metadata, not a buy/sell signal. A previously
    qualified base remains anchored after price expansion; current-day width
    is not re-used to erase its historical evidence.
    """
    asof = technical.get("asof_date")
    close = _number(technical.get("adj_close"))
    high = _number(technical.get("base_range_high"))
    low = _number(technical.get("base_range_low"))
    if technical.get("status") != "COMPUTED_REAL_OHLCV" or close is None or not asof:
        return {
            "status": "BLOCKED_DATA_GAP",
            "state": previous_state,
            "asof_date": asof,
            "trade_signal": "NONE",
            "reason": "A real as-of close and date are required to advance lifecycle state.",
        }

    prev = dict(previous_state or {})
    prev_status = prev.get("status")
    previous_asof = str(prev.get("last_asof_date") or "")
    if previous_asof and str(asof) <= previous_asof:
        return {
            "status": "BLOCKED_NON_MONOTONIC_ASOF",
            "state": prev,
            "asof_date": asof,
            "trade_signal": "NONE",
            "reason": "The incoming trading-session date is not later than the persisted lifecycle date; refusing to double-count or rewind state.",
        }
    if not prev:
        if technical.get("base_valid") is not True or high is None or low is None or high < low:
            return {
                "status": "NO_BASE_ANCHOR",
                "state": None,
                "asof_date": asof,
                "trade_signal": "NONE",
                "reason": "A base can be anchored only when the current as-of evidence explicitly qualifies it and supplies valid range bounds.",
            }
        state = {
            "status": "BASE_WATCH",
            "base_start_date": technical.get("base_start_date") or asof,
            "base_anchor_date": asof,
            "base_high": high,
            "base_low": low,
            "base_width_pct": _number(technical.get("base_width_pct")),
            "sessions_since_anchor": 0,
            "last_asof_date": asof,
            "breakout_date": None,
            "breakout_level": None,
        }
        return {
            "status": state["status"], "state": state, "asof_date": asof,
            "trade_signal": "NONE",
            "reason": "Qualified base evidence anchored; subsequent bars will carry this anchor forward.",
        }

    # A terminal lifecycle may restart only when a later, independently
    # qualified 120-session base is structurally distinct from the old range.
    # This prevents a terminal state from blocking every future cycle while
    # also preventing the same rolling window from being re-anchored daily.
    if prev_status in ("INVALIDATED", "EXPIRED", "BREAKOUT_FAILED"):
        new_high = high
        new_low = low
        old_high = _number(prev.get("base_high"))
        old_low = _number(prev.get("base_low"))
        old_anchor = str(prev.get("base_anchor_date") or "")
        new_start = str(technical.get("base_start_date") or "")
        distinct_lower_base = (
            new_high is not None and old_high is not None
            and new_high < old_high * 0.95
        )
        distinct_higher_base = (
            new_low is not None and old_low is not None
            and new_low > old_low * 1.05
        )
        if (
            technical.get("base_valid") is True
            and new_high is not None and new_low is not None and new_high >= new_low
            and new_start > old_anchor
            and (distinct_lower_base or distinct_higher_base)
        ):
            state = {
                "status": "BASE_WATCH",
                "base_start_date": new_start,
                "base_anchor_date": asof,
                "base_high": new_high,
                "base_low": new_low,
                "base_width_pct": _number(technical.get("base_width_pct")),
                "sessions_since_anchor": 0,
                "last_asof_date": asof,
                "breakout_date": None,
                "breakout_level": None,
            }
            return {
                "status": "BASE_WATCH", "state": state, "asof_date": asof,
                "trade_signal": "NONE",
                "reason": "A later, materially distinct qualified base started a new lifecycle.",
                "base_anchor_date": asof,
            }
        else:
            return {
                "status": prev_status, "state": prev, "asof_date": asof,
                "trade_signal": "NONE",
                "reason": "Previous base lifecycle remains terminal; a new lifecycle requires a later, materially distinct qualified base.",
            }

    base_high = _number(prev.get("base_high"))
    base_low = _number(prev.get("base_low"))
    if base_high is None or base_low is None or base_high < base_low:
        return {
            "status": "BLOCKED_STATE_GAP", "state": prev, "asof_date": asof,
            "trade_signal": "NONE",
            "reason": "Persisted base anchor is malformed; refusing to reconstruct it from future bars.",
        }

    age = int(prev.get("sessions_since_anchor") or 0) + 1
    state = dict(prev)
    state["sessions_since_anchor"] = age
    state["last_asof_date"] = asof
    if close < base_low * (1.0 - invalidation_buffer_pct / 100.0):
        state["status"] = "INVALIDATED"
        reason = "Close broke below the persisted base floor beyond the configured invalidation buffer."
    elif age > max_age_sessions:
        state["status"] = "EXPIRED"
        reason = "Persisted base exceeded its maximum trading-session lifetime."
    else:
        breakout_level = _number(state.get("breakout_level"))
        ma20 = _number(technical.get("ma20"))
        ma60 = _number(technical.get("ma60"))
        if prev_status == "PULLBACK_RETEST" and breakout_level is not None and close > breakout_level:
            state["status"] = "BREAKOUT_RECLAIMED"
            reason = "Price reclaimed the persisted breakout level after a controlled retest."
        elif prev_status == "BASE_WATCH" and (
            close > base_high * (1.0 + breakout_buffer_pct / 100.0)
            and ma20 is not None and ma60 is not None and ma20 > ma60
        ):
            state["status"] = "BREAKOUT_CONFIRMED"
            state["breakout_date"] = asof
            # Preserve the breakout-day close as the retest/reclaim reference.
            # This is stricter than merely remaining above the old base ceiling.
            state["breakout_level"] = close
            reason = "Close cleared the persisted base ceiling with improving 20/60-session structure."
        elif prev_status == "PULLBACK_RETEST":
            # Once a breakout has pulled back, do not re-confirm it merely
            # because price remains above the older base ceiling. Preserve
            # the original breakout date/level until the level is reclaimed.
            state["status"] = "PULLBACK_RETEST"
            reason = "Retest remains active; the original breakout threshold has not yet been reclaimed."
        elif prev_status in ("BREAKOUT_CONFIRMED", "PULLBACK_RETEST") and breakout_level is not None and (
            close <= breakout_level and close >= breakout_level * (1.0 - retest_tolerance_pct / 100.0)
        ):
            state["status"] = "PULLBACK_RETEST"
            reason = "Price pulled back toward the persisted breakout level without violating the base invalidation floor."
        elif prev_status in ("BREAKOUT_CONFIRMED", "PULLBACK_RETEST") and breakout_level is not None and (
            close < breakout_level * (1.0 - retest_tolerance_pct / 100.0)
        ):
            state["status"] = "BREAKOUT_FAILED"
            reason = "Price fell beyond the configured retest tolerance; the prior breakout is no longer treated as active, although the original base floor has not been invalidated."
        else:
            state["status"] = prev_status or "BASE_WATCH"
            reason = "Persisted base anchor retained; current-day range expansion does not erase prior base evidence."

    return {
        "status": state["status"], "state": state, "asof_date": asof,
        "trade_signal": "NONE", "reason": reason,
        "lifecycle_age_trading_sessions": age,
        "base_anchor_date": state.get("base_anchor_date"),
        "breakout_date": state.get("breakout_date"),
    }


def evaluate_stage(
    *,
    technical: Dict[str, Any],
    previous_stage: Optional[str] = None,
    position_held: bool = False,
    base_width_limits: Optional[Dict[str, float]] = None,
    radar: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify one as-of snapshot; HOLD/EXIT require explicit position context."""
    limits = dict(DEFAULT_BASE_WIDTH_LIMITS)
    if base_width_limits:
        limits.update(base_width_limits)

    bars = int(technical.get("tradable_bars_le_asof") or 0)
    required = {
        "adj_close": _number(technical.get("adj_close")),
        "ma20": _number(technical.get("ma20")),
        "ma60": _number(technical.get("ma60")),
    }
    missing = [key for key, value in required.items() if value is None]
    # The 250-session minimum belongs to long-base/continuation evidence,
    # not to the entire state machine. Shorter valid histories may still be
    # observed through independent evidence-radar paths.
    if technical.get("status") != "COMPUTED_REAL_OHLCV" or missing:
        return {
            "stage": None,
            "status": "BLOCKED_DATA_GAP",
            "eligible": False,
            "asof_date": technical.get("asof_date"),
            "tradable_bars": bars,
            "missing_fields": missing,
            "reason": "Real point-in-time OHLCV or core 20/60-session trend fields are insufficient.",
            "threshold_profile": "PROVISIONAL_NOT_BACKTEST_VALIDATED",
            "continuation_path": evaluate_continuation_path(technical=technical, radar=radar),
            "trade_signal": "NONE",
        }

    # Width windows are independent evidence, not three simultaneous vetoes.
    # Missing/short windows stay unavailable and are never treated as zero.
    widths = {key: _number(technical.get(key)) for key in limits}
    width_gates = {
        key: (value <= float(limits[key])) if value is not None else None
        for key, value in widths.items()
    }
    path_evidence = technical.get("technical_path_evidence") or {}
    duration_sets = (
        path_evidence.get("consolidation_duration_sensitivity") or {},
        path_evidence.get("prior_consolidation_duration_sensitivity") or {},
    )
    duration_candidates = []
    for duration_set_name, duration_set in zip(("current", "prior"), duration_sets):
        for band_name, band in duration_set.items():
            sessions = band.get("sessions")
            width = _number(band.get("range_width_pct"))
            # Re-check the measured band ceiling; malformed or stale evidence
            # must not pass merely because it reports 60+ sessions.
            band_limit = _number(str(band_name).removesuffix("pct"))
            if (
                isinstance(sessions, int) and sessions >= 60
                and width is not None and band_limit is not None
                and band_limit in (10.0, 15.0, 20.0, 30.0)
                and width <= band_limit
            ):
                late_low_change = _number(band.get("late_low_vs_early_low_pct"))
                volatility_ratio = _number(band.get("late_vs_early_return_volatility_ratio"))
                amount_ratio = _number(band.get("amount_late_vs_early_ratio"))
                turnover_ratio = _number(band.get("turnover_late_vs_early_ratio"))

                # Descriptive diagnostics only. These dimensions are deliberately
                # NOT hard gates: different launch paths may have different base
                # structures, and unavailable source fields must remain UNKNOWN.
                low_structure = (
                    "UNKNOWN" if late_low_change is None
                    else ("LOWER_LOW" if late_low_change < -1.0
                          else ("HIGHER_LOW" if late_low_change > 1.0 else "STABLE_LOW"))
                )
                volatility_state = (
                    "UNKNOWN" if volatility_ratio is None
                    else ("CONTRACTING" if volatility_ratio < 1.0
                          else ("EXPANDING" if volatility_ratio > 1.0 else "UNCHANGED"))
                )
                amount_state = (
                    "UNKNOWN" if amount_ratio is None
                    else ("QUIETER" if amount_ratio < 1.0 else "NOT_QUIETER")
                )
                turnover_state = (
                    "UNKNOWN" if turnover_ratio is None
                    else ("QUIETER" if turnover_ratio < 1.0 else "NOT_QUIETER")
                )
                duration_candidates.append({
                    "source": duration_set_name,
                    "band": band_name,
                    "sessions": sessions,
                    "range_width_pct": width,
                    "quality_profile": "DESCRIPTIVE_NON_GATING",
                    "low_structure": low_structure,
                    "late_low_vs_early_low_pct": late_low_change,
                    "volatility_state": volatility_state,
                    "late_vs_early_return_volatility_ratio": volatility_ratio,
                    "amount_state": amount_state,
                    "amount_late_vs_early_ratio": amount_ratio,
                    "amount_metrics_status": band.get("amount_metrics_status"),
                    "turnover_state": turnover_state,
                    "turnover_late_vs_early_ratio": turnover_ratio,
                    "turnover_metrics_status": band.get("turnover_metrics_status"),
                })
    qualified_widths = [key for key, passed in width_gates.items() if passed is True]
    # Keep 60-119 session consolidations as useful medium-base evidence, but
    # do not mislabel them as long bases. The long-base duration path requires
    # at least 120 actual trading sessions (roughly six trading months).
    qualified_long_duration_candidates = [
        item for item in duration_candidates if item["sessions"] >= 120
    ]
    # A single independently valid width window OR a sustained >=120-session
    # measured consolidation can establish a long-base observation.
    base_valid = bool(
        bars >= 250 and (qualified_widths or qualified_long_duration_candidates)
    )
    # Flexible base hypotheses are a separate observation route, not a way to
    # silently relabel a medium correction as a qualified long base. They can
    # open WATCH, but never TRIGGER/TREND or a trade signal by themselves.
    tech_path = technical.get("technical_path_evidence") or {}
    tech_downside = tech_path.get("downside_exhaustion") or {}
    tech_volatility = tech_path.get("volatility") or {}
    low_lift = _number(tech_downside.get("recent_20d_low_vs_prior_60d_low_pct"))
    vol_ratio = _number(tech_volatility.get("recent_to_prior_volatility_ratio"))
    medium_consolidation = any(
        item["sessions"] >= 60 for item in duration_candidates
    )
    flexible_structure_evidence = {
        "中期整理": medium_consolidation,
        "低点抬高": low_lift is not None and low_lift > 0,
        "波动收敛": vol_ratio is not None and vol_ratio < 1.0,
        "假跌破后收复": bool(technical.get("false_breakdown_reclaim")),
    }
    flexible_evidence_count = sum(
        1 for value in flexible_structure_evidence.values() if value
    )
    flexible_base_valid = bool(
        bars >= 60 and flexible_evidence_count >= 2
    )
    long_base_evidence = {
        "status": "AVAILABLE" if qualified_widths or duration_candidates else "NO_QUALIFYING_BASE_EVIDENCE",
        "qualified_width_windows": qualified_widths,
        "width_window_gates": width_gates,
        "consolidation_duration_candidates": duration_candidates,
        "qualified_long_duration_candidates": qualified_long_duration_candidates,
        "medium_base_candidates_not_long_base": [
            item for item in duration_candidates if item["sessions"] < 120
        ],
        "rule": "250+ real sessions plus at least one independent width window or a measured consolidation lasting >=120 trading sessions; 60-119 session consolidations remain medium-base evidence, not long-base qualification",
    }

    ret20 = _number(technical.get("stock_ret20_pct"))
    ret60 = _number(technical.get("stock_ret60_pct"))
    pos250 = _number(technical.get("pos_in_250d_pct"))
    day_vol = _number(technical.get("day_volume_ratio_vs_20d")) or 0.0
    vcp = bool((technical.get("vcp") or {}).get("vcp_contracting"))
    false_reclaim = bool(technical.get("false_breakdown_reclaim"))
    ma_bull = bool(technical.get("ma_bullish_aligned"))
    ma20 = required["ma20"]
    ma60 = required["ma60"]
    close = required["adj_close"]

    # A range-only VCP can be mechanically narrow while the stock is still
    # far below its 250-session range high. Require price-location confirmation
    # for the VCP route; a causal false-breakdown reclaim remains an independent
    # alternative. This preserves early 2014/2023 near-high observations while
    # demoting the 2017 low-position false trigger to WATCH.
    vcp_trigger_position_gate = bool(pos250 is not None and pos250 >= 70.0)
    vcp_trigger_confirmed = bool(vcp and vcp_trigger_position_gate)

    exit_signal = bool(position_held and close < ma60 and ma20 < ma60 and (ret20 is None or ret20 < 0))
    if exit_signal:
        stage = "EXIT"
        reason = "Held position has a confirmed short/mid-term structure break."
    elif position_held:
        stage = "HOLD"
        reason = "Position context supplied; structural exit gate has not fired."
    elif base_valid and ma_bull and pos250 is not None and pos250 >= 80 and (ret20 or 0) > 0 and (ret60 or 0) > 0:
        stage = "TREND"
        reason = "Bullish moving-average alignment and positive 20/60-session returns near the 250-session range high."
    elif base_valid and (vcp_trigger_confirmed or false_reclaim) and day_vol >= 1.2 and ma20 > ma60:
        stage = "TRIGGER"
        reason = "Qualified base plus volume confirmation and either near-high VCP structure or a causal false-breakdown reclaim."
    elif base_valid and (vcp or false_reclaim or day_vol >= 1.2):
        stage = "WATCH"
        reason = "Qualified long base with an early structural or volume precursor; no trigger confirmation."
    elif flexible_base_valid and (
        (low_lift is not None and low_lift > 0)
        or (vol_ratio is not None and vol_ratio < 1.0)
        or bool(technical.get("false_breakdown_reclaim"))
        or (ret20 is not None and ret20 > 0 and close > ma20)
    ):
        stage = "WATCH"
        reason = (
            "Flexible-base observation: medium-term consolidation, rising-low, "
            "volatility-contraction or reclaim evidence is present. Long-base "
            "requirements are not met; this route cannot emit TRIGGER or a trade signal."
        )
    elif (
        radar is not None
        and radar.get("tier") in ("PRE_LAUNCH_RADAR", "OBSERVATION_POOL")
        and technical.get("status") == "COMPUTED_REAL_OHLCV"
        and bars >= 60
    ):
        # Evidence-led radar can observe shorter real histories; this remains
        # WATCH-only and does not relax the 250-session long-base requirement.
        stage = "WATCH"
        reason = (
            "Evidence radar identifies a pre-launch/observation candidate; "
            "retain it for monitoring while long-base geometry remains unqualified."
        )
    elif not base_valid:
        stage = None
        reason = ("Long-base observation not qualified: requires 250 real sessions and "
                  "at least one valid independent width window or measured consolidation.")
    else:
        stage = "BASE"
        reason = "Qualified long base; waiting for a verified precursor."

    # The long-base path and the established-trend continuation path are
    # separate observation routes. A failed long-base width gate must not
    # erase a valid continuation observation, but it must remain visible in
    # the audit fields and must never become a trigger/trade instruction.
    # Keep the long-base result distinct from an evidence-radar-only WATCH.
    long_base_stage = stage if base_valid else None
    continuation_path = evaluate_continuation_path(technical=technical, radar=radar)
    stage_path = (
        "LONG_BASE" if base_valid and stage is not None
        else ("FLEXIBLE_BASE" if flexible_base_valid and stage == "WATCH"
              else ("EVIDENCE_RADAR" if stage is not None else "NONE"))
    )
    if stage is None and continuation_path.get("eligible") is True:
        stage = "WATCH"
        stage_path = "CONTINUATION"
        reason = (
            "Independent continuation path qualifies for observation while "
            "the provisional long-base width gates remain unqualified; "
            "this is monitoring only."
        )

    technical_stage = stage
    evidence_gated = False
    radar_tier = (radar or {}).get("tier")
    radar_gates = (radar or {}).get("confirmation_gates") or {}
    required_confirmation_gates = (
        "policy_pit_available",
        "industry_pit_available",
        "policy_industry_chain_consistent",
        "beneficiary_authoritative",
        "financial_five_dimensions_available",
        "financial_quality_disclosed",
        "financial_quality_non_adverse",
        "institutional_pit_evidence_available",
        "technical_real_ohlcv",
        "ma_bullish_aligned",
        "volume_or_vcp_trigger",
        "no_risk_flags",
    )
    # Do not trust the summary tier alone: independently verify the complete
    # PIT evidence contract at the final stage boundary.
    radar_confirmation_valid = (
        radar is not None
        and radar_tier == "MAIN_WAVE_CONFIRMATION"
        and (radar or {}).get("pit_only_verified") is True
        and all(radar_gates.get(key) is True for key in required_confirmation_gates)
    )
    if radar is not None and not position_held:
        if radar_tier == "RISK_WARNING":
            stage = None
            reason = "Radar evidence layer reports RISK_WARNING; technical pattern is not promoted to a main-wave stage."
            evidence_gated = True
        elif stage in ("TRIGGER", "TREND") and not radar_confirmation_valid:
            stage = "WATCH"
            reason = (
                "Technical trigger/trend is downgraded to WATCH because policy, industry, "
                "beneficiary, financial, institutional or market evidence gates are not all confirmed."
            )
            evidence_gated = True
        elif radar_confirmation_valid and stage is None:
            # A fully verified policy/industry/company/financial/institutional
            # catalyst plus a real technical precursor deserves a watch state
            # even when the long-base and continuation geometries do not qualify.
            # This is not a trigger and never emits a trade instruction.
            stage = "WATCH"
            stage_path = "CATALYST_REPRICING"
            reason = (
                "Complete PIT catalyst evidence and technical precursor qualify for "
                "a catalyst-repricing watch; long-base/continuation geometry is not "
                "qualified, so this remains observation-only."
            )

    return {
        "stage": stage,
        "technical_stage_before_evidence_gate": technical_stage,
        "long_base_stage_before_continuation": long_base_stage,
        "stage_path": stage_path,
        "radar_tier": radar_tier,
        "radar_confirmation_gates": radar_gates,
        "radar_confirmation_valid": radar_confirmation_valid if radar is not None else None,
        "evidence_gated": evidence_gated,
        "status": (
            "BLOCKED_EVIDENCE_RISK" if radar is not None and radar_tier == "RISK_WARNING" and not position_held
            else (
                "EVIDENCE_GATED_DOWNGRADE" if evidence_gated
                else ("CONTINUATION_OBSERVATION" if stage_path == "CONTINUATION"
                      else ("CLASSIFIED" if stage else "BASE_NOT_QUALIFIED"))
            )
        ),
        "eligible": stage in STAGES,
        "asof_date": technical.get("asof_date"),
        "tradable_bars": bars,
        "base_widths_pct": widths,
        "base_width_limits_pct": limits,
        "base_width_gates": width_gates,
        "long_base_evidence": long_base_evidence,
        "base_valid": base_valid,
        "legacy_long_base_valid": base_valid,
        "flexible_base_valid": flexible_base_valid,
        "flexible_base_evidence_count": flexible_evidence_count,
        "flexible_base_evidence": flexible_structure_evidence,
        "signals": {
            "vcp_contracting": vcp,
            "vcp_trigger_position_gate": vcp_trigger_position_gate,
            "vcp_trigger_confirmed": vcp_trigger_confirmed,
            "pos_in_250d_pct": pos250,
            "false_breakdown_reclaim": false_reclaim,
            "day_volume_ratio_vs_20d": day_vol,
            "ma_bullish_aligned": ma_bull,
            "position_held": bool(position_held),
            "previous_stage": previous_stage,
        },
        "reason": reason,
        "threshold_profile": "PROVISIONAL_NOT_BACKTEST_VALIDATED",
        "continuation_path": continuation_path,
        "trade_signal": "NONE",
    }

def evaluate_dynamic_base_candidates(
    *,
    technical: Dict[str, Any],
    fundamental_events: Optional[list] = None,
) -> Dict[str, Any]:
    """Return parallel, observation-only base hypotheses without relaxing legacy gates.

    All evidence must be available as of technical.asof_date. Fundamental events
    require an explicit first_public_date and verified PIT provenance. This
    function intentionally does not create a trade signal or a single winner.
    """
    asof = str(technical.get("asof_date") or "")[:10]
    evidence = technical.get("technical_path_evidence") or {}
    available = technical.get("status") == "COMPUTED_REAL_OHLCV" and bool(asof)
    paths: Dict[str, Dict[str, Any]] = {}

    def put(name: str, status: str, reason: str, **metrics: Any) -> None:
        paths[name] = {
            "status": status,
            "asof_date": asof or None,
            "reason": reason,
            "evidence": metrics,
            "trade_signal": "NONE",
        }

    if not available or evidence.get("status") != "AVAILABLE":
        for name in ("BOX_BASE", "RISING_LOWS", "VOLATILITY_CONTRACTION",
                     "FALSE_BREAK_RECLAIM"):
            put(name, "UNAVAILABLE", "Causal technical history/evidence is unavailable.")
    else:
        duration_sets = [
            evidence.get("consolidation_duration_sensitivity") or {},
            evidence.get("prior_consolidation_duration_sensitivity") or {},
        ]
        box_candidates = []
        for source, duration_set in zip(("current", "prior"), duration_sets):
            for band_name, item in duration_set.items():
                sessions = item.get("sessions")
                width = _number(item.get("range_width_pct"))
                try:
                    band = float(str(band_name).removesuffix("pct"))
                except (TypeError, ValueError):
                    continue
                if (
                    isinstance(sessions, int) and sessions >= 60 and width is not None
                    and width >= 0.0 and band in (10.0, 15.0, 20.0, 30.0)
                    and width <= band
                ):
                    box_candidates.append({"source": source, "sessions": sessions,
                                           "range_width_pct": width, "band_pct": band})
        put("BOX_BASE", "CANDIDATE" if box_candidates else "NOT_OBSERVED",
            "At least 60 actual trading sessions within a measured price range; descriptive candidate only.",
            candidates=box_candidates)

        low_change = _number((evidence.get("downside_exhaustion") or {}).get(
            "recent_20d_low_vs_prior_60d_low_pct"))
        if low_change is None:
            put("RISING_LOWS", "UNAVAILABLE", "Insufficient causal low-price history.")
        else:
            put("RISING_LOWS", "CANDIDATE" if low_change > 0 else "NOT_OBSERVED",
                "Recent 20-session low compared with prior 60-session low; not a pivot-confirmed pattern.",
                recent_vs_prior_low_pct=low_change)

        vol = evidence.get("volatility") or {}
        vol_ratio = _number(vol.get("recent_to_prior_volatility_ratio"))
        if vol_ratio is None:
            put("VOLATILITY_CONTRACTION", "UNAVAILABLE",
                "Comparable recent/prior return-volatility windows are unavailable.")
        else:
            put("VOLATILITY_CONTRACTION", "CANDIDATE" if vol_ratio < 1 else "NOT_OBSERVED",
                "Recent 20-session return volatility compared with preceding 60 sessions.",
                recent_to_prior_volatility_ratio=vol_ratio)

        reclaim = technical.get("false_breakdown_reclaim")
        # The current market_engine emits a causal boolean calculated from bars
        # through this exact as-of session. Accept that established schema and
        # stamp the snapshot date; richer event objects remain supported.
        if isinstance(reclaim, dict):
            reclaim_date = str(reclaim.get("confirmed_asof_date") or "")[:10]
            reclaim_valid = (
                reclaim.get("confirmed") is True and bool(reclaim_date)
                and reclaim_date <= asof
            )
            reclaim_unavailable = False
        elif isinstance(reclaim, bool):
            reclaim_date = asof if reclaim else ""
            reclaim_valid = reclaim is True
            reclaim_unavailable = False
        else:
            reclaim_date = ""
            reclaim_valid = False
            reclaim_unavailable = reclaim is None
        put("FALSE_BREAK_RECLAIM", "CANDIDATE" if reclaim_valid else
            ("UNAVAILABLE" if reclaim_unavailable else "NOT_OBSERVED"),
            "Uses the causal market_engine reclaim flag computed only from bars through this as-of date.",
            confirmation_date=reclaim_date or None)

    events = []
    for event in fundamental_events or []:
        if not isinstance(event, dict):
            continue
        public_date = str(event.get("first_public_date") or "")[:10]
        if (public_date and asof and public_date <= asof
                and event.get("pit_verified") is True
                and event.get("beneficiary_verified") is True):
            events.append({
                "first_public_date": public_date,
                "event_type": event.get("event_type"),
                "source_id": event.get("source_id"),
            })
    put("FUNDAMENTAL_REVALUATION", "CANDIDATE" if events else
        ("UNAVAILABLE" if fundamental_events is None else "NOT_OBSERVED"),
        "Requires PIT-verified public disclosure and separately verified company-benefit linkage.",
        qualifying_events=events)

    candidates = [name for name, item in paths.items() if item["status"] == "CANDIDATE"]
    return {
        "status": "AVAILABLE" if available else "BLOCKED_DATA_GAP",
        "asof_date": asof or None,
        "candidate_paths": candidates,
        "paths": paths,
        "legacy_base_gate_unchanged": True,
        "trade_signal": "NONE",
        "interpretation": "Parallel research hypotheses only; candidate count is not a score, ranking, or trading instruction.",
    }

