"""Unified observation gate connecting repricing evidence and causal main-wave types.

This is a research candidate layer, not a confirmed launch point or trade signal.
"""
from __future__ import annotations


def evaluate_unified_mainwave_observation(
    *,
    asof_date: str,
    technical_stage: str | None,
    early_repricing_observation: dict | None,
    mainwave_type_classification: dict | None,
    technical_context: dict | None = None,
) -> dict:
    """Fuse causal evidence, repricing, and point-in-time technical risk guards.

    The guards below do not use forward prices or retrospective outcome labels.
    They demote extreme late-stage extension and a weak/rolling trend to
    risk-blocked observations instead of allowing them through as launch
    candidates. This remains research-only, not a trade signal.
    """
    repricing = early_repricing_observation or {}
    types = mainwave_type_classification or {}
    technical_context = technical_context or {}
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
    risk_blockers = []

    # Point-in-time late-stage extension guard: very large recent gains while
    # already near the upper end of the 250-session range.
    if (
        isinstance(ret20, (int, float)) and ret20 >= 50
        and isinstance(ret60, (int, float)) and ret60 >= 80
        and isinstance(pos250, (int, float)) and pos250 >= 80
    ):
        risk_blockers.append("EXTREME_SHORT_TERM_EXTENSION")

    # A positive 60-session return alone is not enough if the short trend has
    # rolled below the medium trend and the latest 20-session impulse has stalled.
    if (
        isinstance(ma20, (int, float)) and isinstance(ma60, (int, float))
        and ma20 < ma60
        and isinstance(ret20, (int, float)) and ret20 <= 5
        and isinstance(ret60, (int, float)) and ret60 >= 20
    ):
        risk_blockers.append("BEARISH_MA_ALIGNMENT_WITH_STALLED_SHORT_MOMENTUM")

    strong_confluence = (
        tier == "多类证据共振观察" and score >= 5.5 and group_count >= 5
    )
    driver_backed = bool(qualified_types)
    technical_observation_present = technical_stage in ("WATCH", "TREND", "TRIGGER")
    candidate = bool(
        technical_observation_present
        and not risk_blockers
        and (
            strong_confluence
            or (driver_backed and tier in ("增强观察", "多类证据共振观察"))
        )
    )

    if risk_blockers:
        status = "RISK_BLOCKED_TECHNICAL_EXHAUSTION_OR_WEAK_TREND"
    elif candidate and driver_backed:
        status = "DRIVER_BACKED_MAINWAVE_CANDIDATE"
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

    if qualified_types:
        causal_status = "VERIFIED_CAUSAL_TYPE"
    elif driver_candidates or verified_event_count:
        causal_status = "PARTIAL_PIT_CAUSAL_EVIDENCE"
    else:
        causal_status = "NO_VERIFIED_CAUSAL_DRIVER"

    return {
        "schema_version": "unified-mainwave-observation-v2",
        "asof_date": repricing.get("asof_date") or asof_date,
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
            else "WATCH_ONLY" if technical_stage == "WATCH"
            else "NO_TECHNICAL_STAGE"
        ),
        "causal_confirmation_status": causal_status,
        "driver_candidates": driver_candidates,
        "qualified_mainwave_types": qualified_types,
        "verified_pit_event_count": verified_event_count,
        "counter_evidence_count": counter_evidence_count,
        "risk_review_required": counter_evidence_count > 0 or bool(risk_blockers),
        "technical_risk_blockers": risk_blockers,
        "technical_context_asof": {
            "ret20_pct": ret20, "ret60_pct": ret60, "ma20": ma20,
            "ma60": ma60, "pos250_pct": pos250,
        },
        "launch_point_confirmed": False,
        "trade_signal": "NONE",
        "interpretation": (
            "Unified PIT research observation only. A candidate may be blocked "
            "by point-in-time technical exhaustion or weak-trend guards. Missing "
            "causal evidence remains explicitly unconfirmed. No forward outcome "
            "or retrospective price label is used in this decision."
        ),
    }
