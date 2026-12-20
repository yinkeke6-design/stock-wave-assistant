#!/usr/bin/env python3
"""Audit point-in-time evidence coverage for Changdian's growth-driver registry.

This is a research-data quality report only. It does not infer missing events,
promote a driver, alter candidate generation, or create a trading signal.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

PILLARS = {
    "technology": {"technology_breakthrough", "prototype_completed", "customer_sample_started", "product_reliability_qualified"},
    "customer": {"customer_qualification_passed", "order_activity_increased", "design_win", "new_customer_added", "customer_demand_increased", "order_confirmed", "repeat_order"},
    "production": {"mass_production_started", "capacity_ramp", "capacity_utilization_improved"},
    "financial": {"revenue_growth", "profit_growth", "earnings_guidance_raised", "deducted_profit_recovery", "margin_improvement", "operating_cashflow_improved"},
    "industry": {"industry_demand_recovery", "industry_supply_tightening", "industry_price_recovery", "industry_inventory_decline", "industry_share_gain"},
    "asset": {"asset_contribution_verified", "synergy_realized", "acquisition_completed", "asset_injection_completed", "business_transformation_executed", "control_change_completed", "material_asset_restructuring_completed"},
}
SUPPORT_ONLY = {"financing", "capex", "acquisition", "policy"}
NEGATIVE = {"customer_validation_failed", "order_cancelled", "production_delay", "profit_quality_deteriorated", "operating_cashflow_declined", "dilution_risk", "capacity_underutilized", "customer_loss", "guidance_cut", "profit_decline", "impairment", "project_suspended"}


def audit_registry(registry: dict, start_year: int = 2013, end_year: int = 2026) -> dict:
    by_year = Counter()
    by_type = Counter()
    by_pillar = Counter()
    event_dates = set()
    ids = Counter()
    issues = []
    total = 0
    for date_key, events in registry.items():
        try:
            bucket_day = date.fromisoformat(str(date_key)[:10])
        except ValueError:
            issues.append({"date": date_key, "issue": "INVALID_REGISTRY_DATE"})
            continue
        event_dates.add(bucket_day)
        for event in events if isinstance(events, list) else []:
            if not isinstance(event, dict):
                issues.append({"date": date_key, "issue": "INVALID_EVENT_ROW"})
                continue
            total += 1
            year = bucket_day.year
            by_year[year] += 1
            event_type = str(event.get("event_type") or "unknown")
            by_type[event_type] += 1
            ids[str(event.get("event_id") or "MISSING")] += 1
            pillar = next((name for name, types in PILLARS.items() if event_type in types), None)
            if pillar:
                by_pillar[pillar] += 1
            elif event_type in SUPPORT_ONLY:
                by_pillar["support_only"] += 1
            elif event_type in NEGATIVE or event.get("direction") == "negative":
                by_pillar["negative_or_risk"] += 1
            else:
                by_pillar["unclassified"] += 1
            try:
                public_day = date.fromisoformat(str(event.get("first_public_date"))[:10])
            except (TypeError, ValueError):
                public_day = None
            if public_day is None:
                issues.append({"event_id": event.get("event_id"), "issue": "MISSING_OR_INVALID_FIRST_PUBLIC_DATE"})
            elif public_day > bucket_day:
                issues.append({"event_id": event.get("event_id"), "issue": "PUBLIC_DATE_AFTER_REGISTRY_ASOF"})
            if event.get("pit_verified") is not True:
                issues.append({"event_id": event.get("event_id"), "issue": "PIT_NOT_VERIFIED"})
            if event.get("beneficiary_verified") is not True:
                issues.append({"event_id": event.get("event_id"), "issue": "BENEFICIARY_NOT_VERIFIED"})
            if not event.get("source_url"):
                issues.append({"event_id": event.get("event_id"), "issue": "SOURCE_URL_MISSING"})
            if not event.get("first_eligible_session"):
                issues.append({"event_id": event.get("event_id"), "issue": "FIRST_ELIGIBLE_SESSION_MISSING"})
    duplicate_ids = sorted(key for key, count in ids.items() if key == "MISSING" or count > 1)
    missing_years = [year for year in range(start_year, end_year + 1) if by_year[year] == 0]
    dates = sorted(event_dates)
    largest_gap = max(((b - a).days, a.isoformat(), b.isoformat()) for a, b in zip(dates, dates[1:]), default=(0, None, None))
    return {
        "schema_version": "changdian-pit-evidence-coverage-v1",
        "research_only": True,
        "candidate_generation_modified": False,
        "trade_signal": "NONE",
        "coverage": {
            "registry_date_count": len(event_dates),
            "event_count": total,
            "yearly_event_counts": {str(y): by_year[y] for y in range(start_year, end_year + 1)},
            "years_without_events": missing_years,
            "event_type_counts": dict(sorted(by_type.items())),
            "pillar_counts": dict(sorted(by_pillar.items())),
            "largest_calendar_gap_between_event_dates": {"days": largest_gap[0], "from": largest_gap[1], "to": largest_gap[2]},
        },
        "data_quality": {
            "issue_count": len(issues),
            "duplicate_or_missing_event_ids": duplicate_ids,
            "issues": issues,
        },
        "interpretation": "Sparse registry coverage is a data limitation, not evidence that a driver did not exist. Missing events are not imputed. This report does not change the unified main-wave model.",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    registry = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = audit_registry(registry)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({"event_count": report["coverage"]["event_count"], "years_without_events": report["coverage"]["years_without_events"], "issue_count": report["data_quality"]["issue_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
