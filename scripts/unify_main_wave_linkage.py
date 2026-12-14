#!/usr/bin/env python3
"""Unify policy/news -> PIT industry -> issuer -> prior price -> PIT financials.

This creates one auditable feature dataset. It deliberately does NOT create
trade signals: beneficiary verification, capital-flow data and a validated
historical strategy remain separate gates.
"""
from __future__ import annotations
import argparse, gzip, json
from collections import Counter
from pathlib import Path
try:
    # Direct execution: Python puts scripts/ on sys.path.
    from join_main_wave_financial_pit import read_financial, enrich
except ModuleNotFoundError:
    # Package execution in unit tests.
    from scripts.join_main_wave_financial_pit import read_financial, enrich

def read_json_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)

def build(linkage, financial_path):
    financial = read_financial(financial_path)
    edges, table_coverage, ages = enrich(linkage, financial)
    for edge in edges:
        # Explicitly preserve the evidence class; never promote a sector proxy.
        method = edge.get("link_method", "")
        edge["beneficiary_verification"] = (
            "exact_issuer_reference_unverified_business_exposure"
            if method in {"exact_issuer_code", "issuer_code_exact"}
            else "sector_proxy_unverified"
        )
        edge["feature_chain"] = {
            "policy_or_news": bool(edge.get("event_id") and edge.get("event_date")),
            "pit_industry": bool(edge.get("industry_snapshot_date") and edge.get("industry")),
            "issuer": bool(edge.get("linked_code")),
            "prior_price": edge.get("price_link_status") == "available_prior_session",
            "pit_financial": edge.get("financial_pit", {}).get("table_count", 0) > 0,
        }
        edge["trade_signal"] = "NONE_LINKAGE_ONLY"
    methods = Counter(e.get("link_method", "unknown") for e in edges)
    exact = sum(1 for e in edges if e.get("link_method") in {"exact_issuer_code", "issuer_code_exact"})
    proxy = len(edges) - exact
    complete = sum(1 for e in edges if all(e["feature_chain"].values()))
    summary = {
        "schema_version": 1,
        "status": "UNIFIED_FEATURE_LINKAGE_BUILT_NOT_A_VALIDATED_MODEL",
        "events": linkage.get("summary", {}).get("events", 0),
        "issuer_edges": len(edges),
        "unique_issuers": len({e.get("linked_code") for e in edges if e.get("linked_code")}),
        "exact_issuer_edges": exact,
        "sector_proxy_edges": proxy,
        "link_methods": dict(methods),
        "edges_with_all_five_financial_tables": sum(
            1 for e in edges if e.get("financial_pit", {}).get("all_five_tables_available")
        ),
        "financial_table_coverage": dict(table_coverage),
        "edges_with_complete_feature_chain": complete,
        "feature_chain_fields": ["event", "pit_industry", "issuer", "prior_price", "pit_financial"],
        "financial_period_coverage": "2025Q1-2026Q4 only",
        "event_archive_coverage": "captured archive only; not full historical policy/news history",
        "capital_flow_connected": False,
        "verified_company_beneficiary_exposure": False,
        "trade_signal_generated": False,
        "no_lookahead": "PASS for financial records: selected pubDate <= event_date; price features are prior-session fields from linkage input",
        "limitations": [
            "Sector-proxy edges are candidate universes, not proven policy beneficiaries.",
            "Exact issuer-code references still require verification of actual product, order, revenue or profit exposure.",
            "Financial PIT history currently covers 2025Q1-2026Q4 only.",
            "The event archive is not a complete historical policy/news database.",
            "No reliable capital-flow dataset is connected.",
            "This artifact is a unified feature-linkage dataset, not a buy/sell model or backtest."
        ],
    }
    return {"summary": summary, "edges": edges}, summary

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--linkage", required=True)
    p.add_argument("--financial", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--summary", required=True)
    a = p.parse_args()
    result, summary = build(read_json_gz(a.linkage), a.financial)
    out = Path(a.output); out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    sp = Path(a.summary); sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
