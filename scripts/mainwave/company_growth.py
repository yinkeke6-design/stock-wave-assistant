"""Point-in-time company-growth trajectory engine for main-wave research.

This is a normalized evidence engine, not a headline keyword classifier and not
a trading signal. It deliberately separates technology, customer, production,
financial and capital events. Financing/capex alone cannot establish growth.
"""
from __future__ import annotations

from datetime import date
from typing import Any

PILLARS = ("technology", "customer", "production", "financial", "industry", "asset")
SUPPORT_ONLY = {"financing", "capex", "acquisition", "policy", "acquisition_completed", "asset_injection_completed", "business_transformation_executed", "control_change_completed", "material_asset_restructuring_completed"}
NEGATIVE_TYPES = {
    "customer_validation_failed", "order_cancelled", "production_delay",
    "profit_quality_deteriorated", "operating_cashflow_declined", "dilution_risk",
    "capacity_underutilized", "customer_loss", "guidance_cut",
    "profit_decline", "impairment", "project_suspended",
}

# Explicit normalized event types. Unknown types are retained as unclassified;
# free-text titles are never allowed to promote an event into a growth milestone.
EVENT_PILLAR = {
    "technology_breakthrough": "technology",
    "prototype_completed": "technology",
    "customer_sample_started": "technology",
    "customer_qualification_passed": "customer",
    "order_activity_increased": "customer",
    "product_reliability_qualified": "technology",
    "design_win": "customer",
    "new_customer_added": "customer",
    "customer_demand_increased": "customer",
    "order_confirmed": "customer",
    "repeat_order": "customer",
    "mass_production_started": "production",
    "capacity_ramp": "production",
    "capacity_utilization_improved": "production",
    "revenue_growth": "financial",
    "profit_growth": "financial",
    "earnings_guidance_raised": "financial",
    "deducted_profit_recovery": "financial",
    "margin_improvement": "financial",
    "operating_cashflow_improved": "financial",
    "industry_demand_recovery": "industry",
    "industry_supply_tightening": "industry",
    "industry_price_recovery": "industry",
    "industry_inventory_decline": "industry",
    "industry_share_gain": "industry",
    "asset_contribution_verified": "asset",
    "synergy_realized": "asset",
}
MATURITY = {
    "technology_breakthrough": 1,
    "prototype_completed": 1,
    "customer_sample_started": 2,
    "customer_qualification_passed": 2,
    "order_activity_increased": 3,
    "product_reliability_qualified": 2,
    "design_win": 2,
    "new_customer_added": 2,
    "customer_demand_increased": 2,
    "order_confirmed": 3,
    "repeat_order": 4,
    "mass_production_started": 3,
    "capacity_ramp": 4,
    "capacity_utilization_improved": 4,
    "revenue_growth": 4,
    "profit_growth": 4,
    "earnings_guidance_raised": 3,
    "deducted_profit_recovery": 4,
    "margin_improvement": 4,
    "operating_cashflow_improved": 4,
    "industry_demand_recovery": 1,
    "industry_supply_tightening": 1,
    "industry_price_recovery": 2,
    "industry_inventory_decline": 2,
    "industry_share_gain": 3,
    "asset_contribution_verified": 4,
    "synergy_realized": 4,
}


def _as_date(value: Any):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _verified_asof_events(events: list | None, asof_date: str):
    asof = _as_date(asof_date)
    accepted, excluded = [], []
    for event in events or []:
        if not isinstance(event, dict):
            excluded.append({"reason": "INVALID_EVENT"})
            continue
        public_date = _as_date(event.get("first_public_date"))
        reason = None
        if not asof or not public_date:
            reason = "MISSING_ASOF_OR_PUBLIC_DATE"
        elif public_date > asof:
            reason = "NOT_PUBLIC_ASOF"
        elif event.get("pit_verified") is not True:
            reason = "PIT_NOT_VERIFIED"
        elif event.get("beneficiary_verified") is not True:
            reason = "COMPANY_BENEFIT_NOT_VERIFIED"
        elif not event.get("source_url"):
            reason = "SOURCE_URL_MISSING"
        elif event.get("evidence_grade") not in ("A", "B"):
            reason = "EVIDENCE_GRADE_BELOW_B"
        if reason:
            excluded.append({
                "event_id": event.get("event_id"),
                "event_type": event.get("event_type"),
                "reason": reason,
            })
            continue
        accepted.append(event)
    return accepted, excluded


def evaluate_company_growth(*, asof_date: str, events: list | None) -> dict:
    """Evaluate verified growth milestones known by asof_date.

    The output is a research state, not a probability or buy/sell instruction.
    Financing, capex, M&A and policy events are supporting context only.
    """
    accepted, excluded = _verified_asof_events(events, asof_date)
    by_pillar = {pillar: [] for pillar in PILLARS}
    support, risks, unclassified = [], [], []

    for event in accepted:
        event_type = str(event.get("event_type") or "")
        row = {
            "event_id": event.get("event_id"),
            "event_type": event_type,
            "first_public_date": str(event.get("first_public_date"))[:10],
            "occurred_date": event.get("occurred_date"),
            "evidence_grade": event.get("evidence_grade"),
            "source_url": event.get("source_url"),
            "business_line": event.get("business_line"),
            "commercial_stage": event.get("commercial_stage"),
        }
        if event_type in NEGATIVE_TYPES or event.get("direction") == "negative":
            risks.append(row)
        elif event_type in SUPPORT_ONLY:
            support.append(row)
        elif event_type in EVENT_PILLAR:
            row["maturity"] = MATURITY[event_type]
            by_pillar[EVENT_PILLAR[event_type]].append(row)
        else:
            unclassified.append(row)

    active_pillars = [key for key, rows in by_pillar.items() if rows]
    max_maturity = max(
        (row["maturity"] for rows in by_pillar.values() for row in rows),
        default=0,
    )
    has_customer_commercial = any(
        row["event_type"] in {"order_confirmed", "order_activity_increased", "repeat_order", "design_win"}
        for row in by_pillar["customer"]
    )
    has_production = bool(by_pillar["production"])
    has_financial = bool(by_pillar["financial"])
    # Earnings-quality risks are not cleared by revenue growth alone. A later
    # disclosed profit recovery / guidance upgrade can refresh the financial
    # leg, but same-day positive and negative disclosures remain unresolved.
    quality_risk_types = {
        "profit_quality_deteriorated", "operating_cashflow_declined",
        "profit_decline", "guidance_cut", "impairment",
    }
    quality_risk_dates = [
        _as_date(row.get("first_public_date"))
        for row in risks if row.get("event_type") in quality_risk_types
    ]
    positive_financial_dates = [
        _as_date(row.get("first_public_date"))
        for row in by_pillar["financial"]
        if row.get("event_type") in {
            "profit_growth", "deducted_profit_recovery",
            "earnings_guidance_raised", "margin_improvement",
        }
    ]
    latest_quality_risk = max((d for d in quality_risk_dates if d), default=None)
    latest_positive_financial = max((d for d in positive_financial_dates if d), default=None)
    latest_positive_financial_row = max(
        (
            row for row in by_pillar["financial"]
            if row["event_type"] in {
                "profit_growth", "deducted_profit_recovery",
                "earnings_guidance_raised", "margin_improvement",
            }
        ),
        key=lambda row: str(row.get("first_public_date") or ""),
        default=None,
    )
    latest_financial_evidence_type = (
        latest_positive_financial_row.get("event_type")
        if latest_positive_financial_row else None
    )
    financial_quality_current = (
        latest_quality_risk is None
        or (latest_positive_financial is not None and latest_positive_financial > latest_quality_risk)
    )
    has_technology_or_customer = bool(by_pillar["technology"] or by_pillar["customer"])

    if latest_quality_risk is not None and not financial_quality_current:
        stage = (
            "GROWTH_VALIDATION_WITH_FINANCIAL_QUALITY_RISK"
            if has_technology_or_customer or has_production
            else "STALLED_OR_AT_RISK"
        )
    elif risks and not (has_customer_commercial or has_production or has_financial):
        stage = "STALLED_OR_AT_RISK"
    elif latest_financial_evidence_type == "earnings_guidance_raised" and (has_production or has_customer_commercial):
        stage = "GROWTH_ACCELERATION"
    elif has_financial and (has_production or has_customer_commercial):
        stage = "GROWTH_REALIZATION"
    elif has_customer_commercial and (has_production or has_financial):
        stage = "GROWTH_ACCELERATION"
    elif has_technology_or_customer:
        stage = "GROWTH_VALIDATION"
    elif by_pillar["industry"]:
        stage = "GROWTH_POTENTIAL"
    else:
        stage = "INSUFFICIENT_VERIFIED_GROWTH_EVIDENCE"

    # A valuation-repricing candidate needs independent business evidence and
    # commercial/financial progression. Capital announcements alone never pass.
    repricing_readiness = bool(
        len(active_pillars) >= 2
        and (has_customer_commercial or has_production)
        and (has_financial or max_maturity >= 4)
        and financial_quality_current
    )

    return {
        "schema_version": "company-growth-trajectory-v1",
        "asof_date": str(asof_date)[:10],
        "status": "AVAILABLE" if accepted else "INSUFFICIENT_VERIFIED_EVIDENCE",
        "growth_stage": stage,
        "active_growth_pillars": active_pillars,
        "pillar_event_counts": {key: len(rows) for key, rows in by_pillar.items()},
        "pillar_evidence": by_pillar,
        "supporting_capital_and_policy_events": support,
        "risk_events": risks,
        "unclassified_verified_events": unclassified,
        "excluded_events": excluded,
        "maximum_milestone_maturity": max_maturity,
        "financial_quality_current": financial_quality_current,
        "latest_financial_quality_risk_date": latest_quality_risk.isoformat() if latest_quality_risk else None,
        "latest_positive_financial_evidence_date": latest_positive_financial.isoformat() if latest_positive_financial else None,
        "latest_financial_evidence_type": latest_financial_evidence_type,
        "value_repricing_candidate": repricing_readiness,
        "interpretation": (
            "Company-growth state from A/B-grade PIT-verified evidence only. "
            "Financing, capex, M&A and policy are context, not proof of commercial "
            "success. This is not a valuation estimate, probability or trade signal."
        ),
        "trade_signal": "NONE",
    }
