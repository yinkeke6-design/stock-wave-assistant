#!/usr/bin/env python3
"""Batch PIT CNINFO headline audit around retrospectively segmented Changdian waves.

Metadata/title screening only. Headlines are leads, not proof of causation;
PDF text and first-publication timing must be reviewed before assigning causes.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_cninfo_issuer_history import audit_issuer

KEYWORDS = {
    "financing_capital": ["非公开发行", "定向增发", "募集资金", "融资", "可转债", "配股", "增资"],
    "capex_expansion": ["扩产", "建设项目", "项目投资", "产能", "设备", "厂房", "投资计划"],
    "advanced_packaging": ["先进封装", "晶圆级", "凸块", "Bumping", "Flip Chip", "倒装", "封装技术"],
    "customer_order": ["客户", "订单", "采购", "供货", "合同", "认证", "验证", "试样", "样品"],
    "production_ramp": ["投产", "试生产", "量产", "产线", "产能利用率", "达产"],
    "earnings_guidance": ["业绩预增", "业绩预告", "业绩快报", "季度报告", "年度报告", "半年报", "净利润"],
    "restructuring_mna": ["重组", "收购", "并购", "资产购买", "股权转让"],
    "shareholder_institution": ["股东", "机构调研", "投资者关系", "持股", "增持", "减持"],
}

def categories(title):
    t = str(title or "")
    return [k for k, words in KEYWORDS.items() if any(w.lower() in t.lower() for w in words)]

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scan", required=True)
    p.add_argument("--waves", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--max-pages", type=int, default=120)
    p.add_argument("--delay", type=float, default=0.2)
    a = p.parse_args()
    scan = json.loads(Path(a.scan).read_text(encoding="utf-8"))
    wave_report = json.loads(Path(a.waves).read_text(encoding="utf-8"))
    rows = scan["daily_states"]
    idx = {r["date"]: i for i, r in enumerate(rows)}
    intervals = []
    for w in wave_report["waves"]:
        ai = idx[w["anchor_date"]]
        ci = idx[w["retracement_confirmation_date"]]
        intervals.append({"start": rows[max(0, ai-60)]["date"],
                          "end": rows[min(len(rows)-1, ci+20)]["date"],
                          "wave_ids": [w["wave_id"]]})
    intervals.sort(key=lambda x: x["start"])
    merged = []
    for item in intervals:
        if merged and item["start"] <= merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], item["end"])
            merged[-1]["wave_ids"].extend(item["wave_ids"])
        else:
            merged.append(dict(item))
    batches, all_records = [], {}
    for n, win in enumerate(merged, 1):
        try:
            result = audit_issuer("600584", win["start"], win["end"],
                                  page_size=30, max_pages=a.max_pages, delay=a.delay)
            batches.append({k: result.get(k) for k in (
                "status", "start_date", "end_date", "api_total_announcement",
                "planned_pages", "pages_fetched", "unique_announcement_ids",
                "missing_timestamp_records", "pdf_path_timestamp_date_mismatches",
                "request_errors") } | {"wave_ids": sorted(set(win["wave_ids"]))})
            for rec in result.get("records", []):
                key = rec.get("announcementId") or (rec.get("published_date"), rec.get("title"))
                if key not in all_records:
                    all_records[key] = dict(rec, wave_ids=[])
                all_records[key]["wave_ids"] = sorted(set(all_records[key]["wave_ids"] + win["wave_ids"]))
                all_records[key]["headline_keyword_hints"] = categories(rec.get("title"))
        except Exception as exc:
            batches.append({"status": "ERROR", "start_date": win["start"], "end_date": win["end"],
                            "wave_ids": sorted(set(win["wave_ids"])),
                            "error": f"{type(exc).__name__}: {exc}"[:500]})
    records = sorted(all_records.values(), key=lambda x: (x.get("published_date") or "", x.get("announcementId") or ""))
    out = {
        "schema_version": "changdian-wave-pit-cninfo-headline-audit-v1",
        "research_only": True, "code": "600584", "wave_count": len(wave_report["waves"]),
        "merged_query_window_count": len(merged), "batch_status": batches,
        "unique_announcement_count": len(records), "records": records,
        "interpretation": "Headline keyword hints only. No cause is confirmed until PDF body, first-publication timestamp, company-benefit linkage and timing versus price move are verified.",
        "limitations": ["CNINFO metadata completeness is relative to API-reported totals.",
                        "Title keyword matching is a retrieval aid, not causal classification.",
                        "No external industry demand, customer data, sector-relative performance or daily institutional-flow evidence is included."]
    }
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"wave_count": out["wave_count"], "query_windows": len(merged),
                      "unique_announcements": len(records),
                      "batch_status_counts": {s: sum(1 for b in batches if b["status"] == s)
                                              for s in sorted({b["status"] for b in batches})}}, ensure_ascii=False))

if __name__ == "__main__":
    main()
