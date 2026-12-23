#!/usr/bin/env python3
"""Fail-closed validation for the Longxing core-data coverage ledger."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

REQUIRED_DATASETS = {
    "daily_ohlcv_all_a",
    "corporate_actions_adjustment_factors",
    "historical_announcements",
    "financial_statements_3_tables",
    "security_master_lifecycle",
    "historical_industry_membership",
    "historical_concept_membership",
    "market_news_policy_archive",
    "shareholders_institutions_funds",
    "company_products_technology_patents",
    "customers_suppliers_orders_capacity_yield",
    "industry_supply_demand_profit_chain",
    "pit_evidence_chain",
    "company_domain_event_candidates",
    "exchange_trading_calendar",
    "historical_suspension_resumption",
    "historical_price_limit_rules",
    "historical_st_board_rules",
    "announcement_fulltext_pdf_archive",
    "announcement_correction_version_history",
    "shareholder_top10_and_control_changes",
    "institutional_fund_holdings",
    "research_visits_history",
    "pledge_reduction_unlocks_history",
    "lhb_institutional_trading_history",
    "company_product_patent_certification_history",
    "company_customer_supplier_order_history",
    "production_capacity_mass_production_yield_history",
    "industry_price_inventory_capacity_history",
    "industry_supply_demand_profit_pool_history",
    "policy_news_original_source_archive",
    "financial_statement_restatement_versions",
    "corporate_action_event_history",
    "issuer_legal_entity_control_asset_history",
    "security_listing_delisting_name_change_history",
    "security_identifier_crosswalk_history",
    "security_board_st_risk_status_history",
    "macro_industry_market_time_series",
    "historical_index_constituents_weights",
    "margin_financing_short_selling_history",
    "block_trade_history",
    "share_capital_free_float_history",
    "insider_management_share_trade_history",
    "market_daily_breadth_turnover_sentiment_history",
}
STATUSES = {"not_implemented", "blocked_credentials", "running", "partial",
            "verified", "not_pit_ready", "failed", "not_verified"}
VERIFIED_FIELDS = ("actual_range", "security_universe_count", "record_count",
                   "file_count", "sha256", "captured_at")

def validate(data: dict) -> list[str]:
    errors = []
    datasets = data.get("datasets")
    if not isinstance(datasets, list):
        return ["datasets must be an array"]
    by_id = {}
    for i, item in enumerate(datasets):
        if not isinstance(item, dict) or not item.get("dataset_id"):
            errors.append(f"datasets[{i}] missing dataset_id")
            continue
        key = item["dataset_id"]
        if key in by_id:
            errors.append(f"duplicate dataset_id: {key}")
        by_id[key] = item
        status = item.get("status")
        if status not in STATUSES:
            errors.append(f"{key}: invalid status {status!r}")
        if status == "running" and not item.get("run_id"):
            errors.append(f"{key}: running requires run_id")
        if status == "verified":
            for field in VERIFIED_FIELDS:
                value = item.get(field)
                if value is None or value == "":
                    errors.append(f"{key}: verified requires {field}")
            for field in ("security_universe_count", "record_count", "file_count"):
                value = item.get(field)
                if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                    errors.append(f"{key}: verified requires positive integer {field}")
            digest = item.get("sha256")
            if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest.lower()):
                errors.append(f"{key}: verified requires a 64-character SHA-256")
        if item.get("first_public_at") is None and item.get("known_at") is not None:
            errors.append(f"{key}: known_at cannot be asserted without first_public_at provenance")
        if item.get("status") == "not_implemented" and item.get("run_id"):
            errors.append(f"{key}: not_implemented cannot claim a run_id")
    missing = sorted(REQUIRED_DATASETS - set(by_id))
    extra = sorted(set(by_id) - REQUIRED_DATASETS)
    if missing:
        errors.append("missing required datasets: " + ", ".join(missing))
    if extra:
        errors.append("unregistered dataset ids: " + ", ".join(extra))
    policy = data.get("policy", {})
    if policy.get("live_strategy_approval") is not False:
        errors.append("live_strategy_approval must remain false in the foundation ledger")
    if policy.get("report_period_is_not_publication_time") is not True:
        errors.append("report_period_is_not_publication_time must be true")
    if policy.get("query_date_is_not_source_event_date") is not True:
        errors.append("query_date_is_not_source_event_date must be true")
    return errors

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("ledger", nargs="?", default="data/core-data-coverage-ledger.json")
    args = parser.parse_args()
    try:
        data = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"LEDGER_READ_ERROR: {exc}", file=sys.stderr)
        return 2
    errors = validate(data)
    if errors:
        print("CORE_DATA_LEDGER_INVALID")
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"CORE_DATA_LEDGER_VALID datasets={len(data['datasets'])}; completeness is not implied")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
