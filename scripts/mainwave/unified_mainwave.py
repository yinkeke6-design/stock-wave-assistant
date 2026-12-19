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
) -> dict:
    """Fuse the existing evidence layers without requiring a rigid base shape.

    A strong technical/repricing confluence can surface a pre-ignition candidate
    even when issuer/industry PIT events are missing. Such a candidate is
    explicitly unconfirmed until causal evidence is verified.
    """
    repricing = early_repricing_observation or {}
    types = mainwave_type_classification or {}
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

    strong_confluence = (
        tier == "多类证据共振观察" and score >= 5.5 and group_count >= 5
    )
    driver_backed = bool(qualified_types)
    technical_observation_present = technical_stage in ("WATCH", "TREND", "TRIGGER")
    candidate = bool(
        technical_observation_present
        and (
            strong_confluence
            or (driver_backed and tier in ("增强观察", "多类证据共振观察"))
        )
    )

    if candidate and driver_backed:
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
        "schema_version": "unified-mainwave-observation-v1",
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
        "risk_review_required": counter_evidence_count > 0,
        "launch_point_confirmed": False,
        "trade_signal": "NONE",
        "interpretation": (
            "Unified pre-ignition research observation only. Strong repricing "
            "confluence may surface a candidate before a verified causal type; "
            "missing causal evidence remains explicitly unconfirmed. This is "
            "not a confirmed launch point, probability, or trading instruction."
        ),
    }
