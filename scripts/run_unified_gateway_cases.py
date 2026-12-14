#!/usr/bin/env python3
"""Run deterministic, evidence-backed PIT case checks from real Actions artifacts."""
from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

from unified_research_engine import UnifiedResearchGateway, norm_code, read_json, as_date


def select_cases(linkage, limit=10):
    edges = [e for e in linkage.get("edges", [])
             if e.get("event_date") and as_date(e.get("event_date")) and norm_code(e.get("linked_code"))]
    edges.sort(key=lambda e: (e["event_date"], norm_code(e["linked_code"]), e.get("event_id", "")))
    chosen, used_codes, used_groups = [], set(), set()
    for edge in edges:
        groups = edge.get("sectors") or edge.get("matched_sectors") or [edge.get("industry") or "unclassified"]
        group = str(groups[0])
        code = norm_code(edge["linked_code"])
        if group in used_groups or code in used_codes:
            continue
        chosen.append(edge)
        used_groups.add(group)
        used_codes.add(code)
        if len(chosen) >= limit:
            return chosen
    for edge in edges:
        code = norm_code(edge["linked_code"])
        if code in used_codes:
            continue
        chosen.append(edge)
        used_codes.add(code)
        if len(chosen) >= limit:
            break
    return chosen


def run(args):
    linkage = read_json(Path(args.linkage))
    selected = select_cases(linkage, args.limit)
    gateway = UnifiedResearchGateway(
        data_root=args.data_root,
        industry_glob=args.industry_glob,
        financial_file=args.financial,
        daily_file=args.daily,
        news_dir=args.news_dir,
        linkage_file=args.linkage,
    )
    gateway.prime_market_cache([e["linked_code"] for e in selected])
    cases = []
    for edge in selected:
        code = norm_code(edge["linked_code"])
        view = gateway.get_point_in_time_view(edge["event_date"], code)
        modules = view["modules"]
        required = ("policy_events", "industry_snapshot", "issuer_linkage", "financial_pit", "market_state")
        statuses = {name: modules[name]["status"] for name in required}
        complete = all(status == "AVAILABLE" for status in statuses.values())
        cases.append({
            "case_id": f"REAL-LINK-{len(cases)+1:02d}",
            "event_id": edge.get("event_id"),
            "event_date": edge.get("event_date"),
            "event_title": edge.get("title"),
            "source": edge.get("source"),
            "source_url": edge.get("source_url"),
            "code": code,
            "company_name": edge.get("linked_name"),
            "industry": edge.get("industry"),
            "link_method": edge.get("link_method"),
            "link_confidence": edge.get("link_confidence"),
            "beneficiary_verification": "UNVERIFIED; linkage is not proof of business exposure",
            "module_statuses": statuses,
            "case_status": "COMPLETE_DATA_VIEW" if complete else "PARTIAL",
            "pit_view": view,
        })
    status_counts = Counter(c["case_status"] for c in cases)
    module_counts = {name: dict(Counter(c["module_statuses"][name] for c in cases))
                     for name in ("policy_events", "industry_snapshot", "issuer_linkage",
                                  "financial_pit", "market_state")}
    report = {
        "schema_version": 1,
        "report_status": "PARTIAL" if len(cases) < args.limit or status_counts.get("PARTIAL", 0) else "COMPLETE_DATA_VIEW_NOT_BENEFICIARY_VALIDATION",
        "selection_method": "earliest available event/issuer edges; one per sector group where possible, then unique issuers",
        "requested_cases": args.limit,
        "executed_cases": len(cases),
        "case_status_counts": dict(status_counts),
        "module_status_counts": module_counts,
        "capital_flow": "NOT_AVAILABLE: no verified historical institutional capital-flow source",
        "beneficiary_validation": "NOT_PERFORMED: exact-code and sector links do not prove products/orders/revenue/profit exposure",
        "trade_signal": "NONE_RESEARCH_DATA_ONLY",
        "source_artifacts": {
            "linkage": str(args.linkage),
            "financial": str(args.financial),
            "daily": str(args.daily),
            "industry_glob": args.industry_glob,
            "news_dir": args.news_dir,
        },
        "cases": cases,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, ensure_ascii=False, indent=2))
    if not cases:
        raise SystemExit("No real event/issuer edges were available; no case study was fabricated.")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--linkage", required=True)
    p.add_argument("--financial", required=True)
    p.add_argument("--daily", required=True)
    p.add_argument("--industry-glob", required=True)
    p.add_argument("--news-dir", default="data/market-news-archive")
    p.add_argument("--data-root", default=".")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--output", default="output/unified-gateway-real-cases.json")
    run(p.parse_args())


if __name__ == "__main__":
    main()
