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
    """Build deduplicated, typed public events; one issuer/date/type is one observation."""
    code = case.get("code")
    modules = case.get("modules") or {}
    raw = []
    policy = modules.get("policy_events") or {}
    for item in policy.get("verified_policies") or []:
        raw.append({
            "code": code, "event_type": "POLICY",
            "public_date": item.get("published_date"),
            "occurred_date": item.get("event_occurred_date"),
            "title": item.get("title"), "source_url": item.get("source_url"),
            "evidence_grade": item.get("confidence_level"),
        })
    for item in (modules.get("beneficiary_evidence") or {}).get("evidence_records") or []:
        grade = item.get("evidence_grade")
        if grade in ("C_PROFILE_STATIC_CONTEXT", "A_STRUCTURED_REVENUE_PIT"):
            continue
        title = str(item.get("title") or "")
        if item.get("order_body_verified") is True:
            kind = "ORDER"
        elif any(k in title for k in ("年度报告", "半年度报告", "季度报告", "第一季度报告", "第二季度报告", "第三季度报告", "第四季度报告", "财务报告")) and not any(k in title for k in ("说明会", "问询函", "更正公告", "提示性公告")):
            kind = "FINANCIAL_DISCLOSURE"
        else:
            kind = "ISSUER_FILING"
        raw.append({
            "code": code, "event_type": kind,
            "public_date": item.get("published_date"), "title": title,
            "source_url": item.get("url"), "evidence_grade": grade,
        })
    fin = modules.get("pit_financials") or {}
    by_notice = {}
    for table, meta in (fin.get("tables_meta") or {}).items():
        notice = meta.get("notice_date")
        if notice:
            row = by_notice.setdefault(str(notice)[:10], {"tables": [], "urls": []})
            row["tables"].append(str(table))
            if meta.get("source_url") and meta["source_url"] not in row["urls"]:
                row["urls"].append(meta["source_url"])
    for notice, grouped in by_notice.items():
        raw.append({
            "code": code, "event_type": "FINANCIAL_DISCLOSURE", "public_date": notice,
            "title": "PIT financial disclosure: " + ", ".join(sorted(grouped["tables"])),
            "source_url": grouped["urls"][0] if grouped["urls"] else None,
            "source_urls": grouped["urls"], "evidence_grade": "PIT_TABLES_GROUPED_BY_NOTICE_DATE",
        })
    # Same-day duplicate PDFs/tables are one event, not independent observations.
    merged = {}
    for item in raw:
        public_date = str(item.get("public_date") or "")[:10]
        if not public_date or not item.get("source_url"):
            continue
        key = (str(code), public_date, item.get("event_type"))
        if key not in merged:
            merged[key] = dict(item)
            merged[key]["source_urls"] = list(item.get("source_urls") or [item["source_url"]])
            merged[key]["titles"] = [str(item.get("title") or "")]
            merged[key]["source_record_count"] = 1
        else:
            target = merged[key]
            target["source_record_count"] += 1
            if item.get("source_url") not in target["source_urls"]:
                target["source_urls"].append(item["source_url"])
            for url in item.get("source_urls") or []:
                if url not in target["source_urls"]:
                    target["source_urls"].append(url)
            title = str(item.get("title") or "")
            if title and title not in target["titles"]:
                target["titles"].append(title)
    out = []
    for item in merged.values():
        item["title"] = " | ".join(item.pop("titles"))[:500]
        item["source_url"] = item["source_urls"][0]
        out.append(item)
    return sorted(out, key=lambda x: (x["public_date"], x["event_type"]))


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
        "alignment_rule": next((item.get("alignment_rule") for item in case_reports if item.get("alignment_rule")), None),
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
