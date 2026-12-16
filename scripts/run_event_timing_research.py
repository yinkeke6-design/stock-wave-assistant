#!/usr/bin/env python3
"""Run event/publication-time alignment on a freshly generated Stage 2 case report."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from mainwave.data_standard import DEFAULT_BAOSTOCK_DIR
from mainwave.event_timing import analyze_event_timing, summarize_event_timing, summarize_placebo_controls
from mainwave.market_engine import load_stock_bars


def extract_events(case):
    code = case.get("code")
    modules = case.get("modules") or {}
    events = []
    policy = modules.get("policy_events") or {}
    for item in policy.get("verified_policies") or []:
        events.append({
            "code": code, "event_type": "POLICY",
            "public_date": item.get("published_date"),
            "occurred_date": item.get("event_occurred_date"),
            "title": item.get("title"), "source_url": item.get("source_url"),
            "evidence_grade": item.get("confidence_level"),
        })
    for item in (modules.get("beneficiary_evidence") or {}).get("evidence_records") or []:
        grade = item.get("evidence_grade")
        # Static IPO/profile text and unverified structured data are not public event nodes.
        if grade == "C_PROFILE_STATIC_CONTEXT" or grade == "A_STRUCTURED_REVENUE_PIT":
            continue
        events.append({
            "code": code, "event_type": "ORDER_OR_ISSUER_FILING",
            "public_date": item.get("published_date"), "title": item.get("title"),
            "source_url": item.get("url"), "evidence_grade": grade,
        })
    fin = modules.get("pit_financials") or {}
    for table, meta in (fin.get("tables_meta") or {}).items():
        if meta.get("notice_date"):
            events.append({
                "code": code, "event_type": "FINANCIAL_DISCLOSURE",
                "public_date": meta.get("notice_date"), "title": f"PIT financial table: {table}",
                "source_url": meta.get("source_url"),
                "evidence_grade": meta.get("status"),
            })
    return events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage2-report", default=str(ROOT / "data/research/STAGE2-10CASES-REAL-CHAIN.json"))
    ap.add_argument("--baostock-dir", default=str(DEFAULT_BAOSTOCK_DIR))
    ap.add_argument("--output", default=str(ROOT / "data/research/EVENT-TIMING-PHASE2-PILOT.json"))
    args = ap.parse_args()
    report = json.loads(Path(args.stage2_report).read_text(encoding="utf-8"))
    case_reports, all_events, bars_by_code = [], [], {}
    for case in report.get("cases", []):
        code = case.get("code")
        events = extract_events(case)
        all_events.extend(events)
        bars = load_stock_bars(code, baostock_dir=Path(args.baostock_dir))
        bars_by_code[code] = bars
        result = analyze_event_timing(events, bars)
        result.update({"code": code, "company_name": case.get("company_name"), "case_event_date": case.get("event_date")})
        case_reports.append(result)
    out = {
        "schema_version": "event-timing-phase2-pilot-1.0",
        "research_status": "PILOT_CASES_ONLY_NOT_FULL_MARKET",
        "source_stage2_generated_at": report.get("generated_at_utc"),
        "case_count": len(case_reports),
        "event_input_count": len(all_events),
        "summary_by_event_type": summarize_event_timing(case_reports),
        "placebo_control": summarize_placebo_controls(case_reports, bars_by_code),
        "cases": case_reports,
        "limitations": [
            "Only the fixed Stage 2 historical cases are analyzed; not a full-market event database.",
            "Disclosure public_date is used for PIT alignment; occurrence/report periods are retained separately.",
            "The launch label is a fixed causal price rule, not a validated buy signal.",
            "Institutional holdings are not treated as daily flow; holder filing dates require separate PIT verification.",
            "Unverified static issuer profiles and unverified structured revenue rows are excluded as event nodes.",
        ],
    }
    p = Path(args.output); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"case_count": out["case_count"], "event_input_count": out["event_input_count"], "summary": out["summary_by_event_type"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
