"""Multi-path main-wave taxonomy: four independent drivers plus compound waves.

This classifies verified PIT business/industry evidence together with separate
price confirmation. It is an observation label, never a trade signal.
"""
from __future__ import annotations

from datetime import date
from typing import Any

TYPE_EVENTS = {
    "TECHNICAL_BREAKTHROUGH": {
        "technology_breakthrough", "prototype_completed",
        "customer_qualification_passed", "product_reliability_qualified", "design_win",
        "customer_sample_started", "mass_production_started",
    },
    "EARNINGS_ACCELERATION": {
        "order_confirmed", "order_activity_increased", "repeat_order", "revenue_growth",
        "profit_growth", "margin_improvement",
        "operating_cashflow_improved", "capacity_utilization_improved",
        "earnings_guidance_raised", "deducted_profit_recovery",
    },
    "INDUSTRY_CYCLE": {
        "industry_demand_recovery", "industry_supply_tightening",
        "industry_price_recovery", "industry_inventory_decline",
        "industry_share_gain",
    },
    "ASSET_REPRICING": {
        # Proposal/signing/approval are expectation-stage repricing catalysts;
        # completed milestones remain separately required for a qualified type.
        "acquisition", "acquisition_completed", "asset_injection_proposed",
        "asset_injection_completed", "business_transformation_proposed",
        "business_transformation_executed", "control_change_proposed",
        "control_change_completed", "material_asset_restructuring_proposed",
        "material_asset_restructuring_completed",
    },
}
PIT_REQUIRED = ("pit_verified", "beneficiary_verified", "source_url", "evidence_grade")
EARNINGS_RISK_TYPES = {
    "profit_quality_deteriorated", "operating_cashflow_declined",
    "profit_decline", "guidance_cut", "impairment",
}

# Evidence refresh cadence is event/lifecycle-specific, not one universal TTL.
# These are conservative revalidation intervals for an event to support a
# CURRENT driver candidate. Historical evidence is retained separately.
MAX_ACTIVE_AGE_SESSIONS = {
    # Supporting events also expire as live catalysts unless refreshed by a
    # later project/transaction milestone; they remain in the historical ledger.
    "financing": 126,
    "capex": 252,
    "acquisition": 252,
    "policy": 126,
    "technology_breakthrough": 504,
    "prototype_completed": 252,
    "customer_sample_started": 126,
    "customer_qualification_passed": 252,
    "product_reliability_qualified": 504,
    "design_win": 252,
    "new_customer_added": 252,
    "customer_demand_increased": 126,
    "order_activity_increased": 126,
    "order_confirmed": 126,
    "repeat_order": 126,
    "mass_production_started": 252,
    "capacity_ramp": 126,
    "capacity_utilization_improved": 126,
    "revenue_growth": 252,
    "profit_growth": 252,
    "earnings_guidance_raised": 126,
    "deducted_profit_recovery": 252,
    "margin_improvement": 252,
    "operating_cashflow_improved": 252,
    "industry_demand_recovery": 126,
    "industry_supply_tightening": 126,
    "industry_price_recovery": 126,
    "industry_inventory_decline": 126,
    "industry_share_gain": 252,
    "asset_contribution_verified": 252,
    "synergy_realized": 252,
    "acquisition_completed": 252,
    "asset_injection_completed": 252,
    "business_transformation_executed": 252,
    "control_change_completed": 252,
    "material_asset_restructuring_completed": 252,
    # Negative financial evidence also needs periodic revalidation. It remains
    # in the historical risk ledger after expiry, but cannot suppress current
    # earnings evidence forever without a newer disclosure.
    "profit_quality_deteriorated": 252,
    "operating_cashflow_declined": 252,
    "profit_decline": 252,
    "guidance_cut": 126,
    "impairment": 252,
    # Operational/capital risks are historical facts, not permanent live blockers.
    "customer_validation_failed": 126,
    "order_cancelled": 126,
    "production_delay": 126,
    "dilution_risk": 252,
    "capacity_underutilized": 126,
    "customer_loss": 252,
    "project_suspended": 252,
}


def split_current_driver_events(events: list | None):
    """Separate current driver evidence from historical milestones needing refresh.

    Events without session-age metadata remain usable for direct unit/API
    callers; the historical scanner always supplies session-age metadata.
    """
    current, stale = [], []
    for event in events or []:
        if not isinstance(event, dict):
            continue
        event_type = str(event.get("event_type") or "")
        max_age = MAX_ACTIVE_AGE_SESSIONS.get(event_type)
        age = event.get("_age_sessions")
        if max_age is not None and isinstance(age, int) and age > max_age:
            stale.append({
                "event_id": event.get("event_id"),
                "event_type": event_type,
                "first_public_date": event.get("first_public_date"),
                "age_sessions": age,
                "refresh_after_sessions": max_age,
                "status": "HISTORICAL_MILESTONE_REQUIRES_REFRESH",
            })
        else:
            current.append(event)
    return current, stale


def earnings_acceleration_is_current(events: list | None) -> bool:
    """Require positive earnings evidence to be newer than every disclosed risk.

    Same-day positive and negative disclosures are treated conservatively as
    unresolved; a later verified positive disclosure can restore the candidate.
    """
    positives = [
        _day(event.get("first_public_date"))
        for event in events or []
        if isinstance(event, dict)
        and event.get("event_type") in {"revenue_growth", "profit_growth", "earnings_guidance_raised", "deducted_profit_recovery"}
    ]
    risks = [
        _day(event.get("first_public_date"))
        for event in events or []
        if isinstance(event, dict)
        and (
            event.get("event_type") in EARNINGS_RISK_TYPES
            or event.get("direction") == "negative"
            and event.get("event_type") in {
                "revenue_growth", "profit_growth", "margin_improvement",
                "operating_cashflow_improved",
            }
        )
    ]
    positives = [day for day in positives if day is not None]
    risks = [day for day in risks if day is not None]
    if not positives:
        return False
    return not risks or max(positives) > max(risks)


def _day(value: Any):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def classify_mainwave_types(
    *,
    asof_date: str,
    events: list | None,
    technical_confirmation: dict | None = None,
    company_operating_confirmation: dict | None = None,
    industry_confirmation: dict | None = None,
) -> dict:
    """Classify one as-of snapshot from normalized, verified evidence.

    The caller supplies only evidence inside its chosen lookback window.
    Every event is independently PIT-gated here as a second line of defense.
    """
    asof = _day(asof_date)
    current_events, stale_driver_evidence = split_current_driver_events(events)
    accepted, excluded = [], []
    for event in current_events:
        if not isinstance(event, dict):
            excluded.append({"reason": "INVALID_EVENT"})
            continue
        public_day = _day(event.get("first_public_date"))
        reason = None
        if asof is None or public_day is None:
            reason = "MISSING_ASOF_OR_PUBLIC_DATE"
        elif public_day > asof:
            reason = "NOT_PUBLIC_ASOF"
        elif any(event.get(key) is not True for key in PIT_REQUIRED[:2]):
            reason = "PIT_OR_BENEFICIARY_NOT_VERIFIED"
        elif not event.get("source_url"):
            reason = "SOURCE_URL_MISSING"
        elif event.get("evidence_grade") not in ("A", "B"):
            reason = "EVIDENCE_GRADE_BELOW_B"
        if reason:
            excluded.append({"event_id": event.get("event_id"), "reason": reason})
        else:
            accepted.append(event)

    types = {name: [] for name in TYPE_EVENTS}
    for event in accepted:
        event_type = str(event.get("event_type") or "")
        for wave_type, event_types in TYPE_EVENTS.items():
            if event_type in event_types:
                types[wave_type].append({
                    "event_id": event.get("event_id"),
                    "event_type": event_type,
                    "first_public_date": str(event.get("first_public_date"))[:10],
                    "evidence_grade": event.get("evidence_grade"),
                    "source_url": event.get("source_url"),
                    "commercial_stage": event.get("commercial_stage"),
                    "transaction_status": event.get("transaction_status"),
                    "proposal_only": event.get("proposal_only") is True,
                })

    tech = technical_confirmation or {}
    ops = company_operating_confirmation or {}
    industry = industry_confirmation or {}

    # Separate causal driver candidates from a price-confirmed main-wave type.
    # No shared base-shape gate is imposed, but every confirmed wave must show
    # market recognition in price action.
    price_confirmed = tech.get("price_trend_confirmed") is True
    earnings_evidence_current = earnings_acceleration_is_current(accepted)
    # An announced/approved asset transaction can be an expectation-stage
    # catalyst before contribution is realized. It is never promoted to a
    # qualified ASSET_REPRICING type until contribution/synergy is verified.
    asset_expectation_stages = {
        "acquisition_proposed", "related_party_asset_proposal",
        "M&A_SIGNED_PENDING_CLOSING", "conditional_regulatory_approval",
        "equity_issuance_approved", "CONTROL_TRANSFER_COMPLETED",
        "CONTROL_CHANGE_COMPLETED",
    }
    asset_expectation_evidence = any(
        row.get("event_type") == "acquisition"
        and (row.get("commercial_stage") in asset_expectation_stages
             or row.get("transaction_status") in {"PENDING_CLOSING", "CONDITIONAL_APPROVAL", "CLOSED"}
             or row.get("proposal_only") is True)
        for row in types["ASSET_REPRICING"]
    )
    driver_candidates = {
        "TECHNICAL_BREAKTHROUGH": bool(
            types["TECHNICAL_BREAKTHROUGH"]
            and (ops.get("customer_or_production_validation") is True)
        ),
        "EARNINGS_ACCELERATION": bool(
            types["EARNINGS_ACCELERATION"]
            and (ops.get("orders_or_production_confirmed") is True)
            and (ops.get("earnings_acceleration_confirmed") is True)
            and earnings_evidence_current
        ),
        "INDUSTRY_CYCLE": bool(
            types["INDUSTRY_CYCLE"]
            and (industry.get("company_exposure_verified") is True)
            and (industry.get("supply_demand_improving") is True)
        ),
        "ASSET_REPRICING": bool(
            types["ASSET_REPRICING"]
            and (ops.get("asset_contribution_or_synergy_verified") is True
                 or asset_expectation_evidence)
        ),
    }
    qualified = {
        name: candidate and price_confirmed
        and (name != "ASSET_REPRICING"
             or ops.get("asset_contribution_or_synergy_verified") is True)
        for name, candidate in driver_candidates.items()
    }
    active = [name for name, passed in qualified.items() if passed]
    compound = len(active) >= 2
    if compound:
        label = "COMPOUND_MAIN_WAVE"
    elif active:
        label = active[0]
    else:
        label = "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE"

    return {
        "schema_version": "mainwave-multi-type-v1",
        "asof_date": str(asof_date)[:10],
        "mainwave_type": label,
        "driver_candidates": [name for name, passed in driver_candidates.items() if passed],
        "qualified_types": active,
        "compound": compound,
        "type_evidence_counts": {name: len(rows) for name, rows in types.items()},
        "type_evidence": types,
        "qualification_gates": qualified,
        "driver_candidate_gates": driver_candidates,
        "asset_repricing_expectation_evidence": asset_expectation_evidence,
        "asset_contribution_or_synergy_verified": ops.get("asset_contribution_or_synergy_verified") is True,
        "excluded_events": excluded,
        "stale_driver_evidence": stale_driver_evidence,
        "technical_confirmation": {
            "price_trend_confirmed": tech.get("price_trend_confirmed") is True,
        },
        "earnings_evidence_current": earnings_evidence_current,
        "interpretation": (
            "Four independent causal paths plus compound classification. "
            "A causal driver candidate is distinct from a price-confirmed main-wave type; "
            "every qualified type requires price trend confirmation but no fixed base shape; "
            "this is not a probability or trading signal."
        ),
        "trade_signal": "NONE",
    }
