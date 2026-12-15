#!/usr/bin/env python3
"""Budgeted Gemini evidence audit for Main-Wave research (one request per unique dataset)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def compact_case(case: dict[str, Any]) -> dict[str, Any]:
    modules = case.get("modules") or {}
    policy = modules.get("policy_events") or {}
    policies = []
    for p in (policy.get("verified_policies") or [])[:3]:
        policies.append({
            "event_id": p.get("event_id"), "title": p.get("title"),
            "published_date": p.get("published_date"), "source_org": p.get("source_org"),
            "source_url": p.get("source_url"), "excerpt": (p.get("text_excerpt") or "")[:1800],
            "keywords": (p.get("policy_keywords") or [])[:20],
            "target_sectors": (p.get("target_sectors") or [])[:12],
            "confidence": p.get("confidence_level"),
        })
    ben = modules.get("beneficiary_evidence") or {}
    evidence = []
    for e in (ben.get("evidence_records") or [])[:8]:
        evidence.append({
            "source": e.get("source"), "published_date": e.get("published_date"),
            "title": e.get("title"), "url": e.get("url"),
            "text_excerpt": (e.get("text_excerpt") or e.get("excerpt") or "")[:1200],
            "text_extraction_status": e.get("text_extraction_status"),
        })
    fin = modules.get("pit_financials") or {}
    inst = modules.get("institutional_flow") or {}
    radar = modules.get("radar_signal") or {}
    return {
        "case_id": case.get("case_id"), "stock_code": case.get("code"),
        "company": case.get("company_name"), "asof_date": case.get("event_date"),
        "event_id": case.get("event_id"), "hypothesis": case.get("notes"),
        "existing_beneficiary_status": ben.get("beneficiary_status"),
        "existing_beneficiary_confidence": ben.get("confidence_level"),
        "beneficiary_evidence_records": evidence,
        "policy_status": policy.get("status"), "policy_sources": policies,
        "pit_industry": (modules.get("pit_industry") or {}).get("industry_code"),
        "financial_status": fin.get("status"),
        "financial_metrics": fin.get("metrics"),
        "institutional_status": inst.get("status"),
        "radar_tier": radar.get("tier"),
        "radar_unmet_criteria": radar.get("unmet_criteria"),
        "chain_status": case.get("overall_chain_status"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/research/STAGE2-10CASES-REAL-CHAIN.json")
    ap.add_argument("--output", default="output/GEMINI-EVIDENCE-REVIEW.json")
    ap.add_argument("--cache-dir", default=".cache/gemini-mainwave")
    args = ap.parse_args()
    source = Path(args.input)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        output.write_text(json.dumps({"status": "SKIPPED_INPUT_MISSING"}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    raw = json.loads(source.read_text(encoding="utf-8"))
    cases = [compact_case(c) for c in raw.get("cases", [])]
    prompt = (
        "你是A股历史研究的证据审计员，不是荐股员。请逐案审核政策事件是否真实、公司是否在当时确实受益。"
        "严格遵守每案asof_date：只能使用输入中发布日期不晚于asof_date的材料；晚于该日期的内容一律不得用于当时判断。"
        "不要联网补事实，不要编造公告、订单、客户、收入比例或资金流。缺少证据就明确写UNKNOWN。"
        "把政策相关性、公司直接业务证据、财务兑现证据、反证/冲突、缺失的关键原始材料分开。"
        "特别区分概念沾边、间接受益、直接产品收入、已披露订单；不能把行业代理当成公司受益。"
        "机构持仓/龙虎榜/量价代理不得混称机构净买入。AI判断不得提升原始数据的可信等级。"
        "仅返回JSON对象，结构为 {model_scope_note:string, cases:[{case_id:string, "
        "policy_relevance:direct|indirect|weak|none|unknown, issuer_link:direct|indirect|concept_only|contradicted|unknown, "
        "evidence_grade:A|B|C|UNVERIFIED, supporting_facts:[string], counter_evidence:[string], "
        "pit_violations:[string], missing_primary_evidence:[string], next_best_research_step:string, "
        "confidence:0-1, cited_input_urls:[string]}]}。"
        "cited_input_urls只能逐字选自输入URL；无证据不得给高置信度。不要输出买卖建议。\n"
        + json.dumps(cases, ensure_ascii=False, separators=(",", ":"))
    )
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{digest}.json"
    if cache_file.exists():
        result = json.loads(cache_file.read_text(encoding="utf-8"))
        result["status"] = "CACHED"
        result["input_sha256"] = digest
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("Gemini evidence review reused from cache; no API quota consumed.")
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        result = {"status": "SKIPPED_NO_GEMINI_API_KEY", "input_sha256": digest,
                  "note": "Set repository Actions secret GEMINI_API_KEY; key value is never printed."}
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(result["status"])
        return 0

    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 5000, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text = "".join(part.get("text", "") for part in payload["candidates"][0]["content"]["parts"])
        cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
        parsed = json.loads(cleaned)
        result = {
            "status": "COMPLETED", "model": model, "input_sha256": digest,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "quota_policy": "one Gemini request per unique compact Stage2 evidence payload",
            "case_count": len(cases), "review": parsed,
        }
        cache_file.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Gemini evidence review completed: {len(cases)} cases; one API request.")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, ValueError, json.JSONDecodeError) as exc:
        result = {"status": "API_ERROR", "model": model, "input_sha256": digest,
                  "error_type": type(exc).__name__, "error": str(exc)[:1000],
                  "note": "AI review failed safely; quantitative pipeline and evidence grades are unchanged."}
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Gemini review unavailable ({type(exc).__name__}); main validation remains unaffected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
