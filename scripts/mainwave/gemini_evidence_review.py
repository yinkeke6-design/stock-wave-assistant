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
            "source_url": p.get("source_url"), "excerpt": (p.get("text_excerpt") or "")[:2200],
            "keywords": (p.get("policy_keywords") or [])[:20],
            "target_sectors": (p.get("target_sectors") or [])[:12],
            "confidence": p.get("confidence_level"),
        })
    ben = modules.get("beneficiary_evidence") or {}
    evidence = []
    for e in (ben.get("evidence_records") or [])[:10]:
        evidence.append({
            "source": e.get("source"), "evidence_grade": e.get("evidence_grade"),
            "published_date": e.get("published_date"), "title": e.get("title"),
            "url": e.get("url"), "excerpt": (e.get("body_excerpt") or "")[:1500],
            "report_period": e.get("extracted_report_period"),
            "keyword_hits": (e.get("body_keyword_hits") or [])[:15],
            "text_extraction_status": e.get("text_extraction_status"),
        })
    fin = modules.get("pit_financials") or {}
    inst = modules.get("institutional_flow") or {}
    tech = modules.get("technical_features") or {}
    radar = modules.get("main_wave_radar") or {}
    sim = modules.get("forward_execution_simulation") or {}
    horizons = sim.get("horizons") or {}
    top10 = inst.get("top10_freeholders_pit") or {}
    conc = inst.get("shareholder_concentration_pit") or {}
    lhb = inst.get("dragon_tiger_list_pit") or {}
    return {
        "case_id": case.get("case_id"), "stock_code": case.get("code"),
        "company": case.get("company_name"), "asof_date": case.get("event_date"),
        "event_id": case.get("event_id"), "hypothesis": case.get("notes"),
        "chain_status": case.get("overall_chain_status"),
        "policy_status": policy.get("status"), "policy_sources": policies,
        "pit_industry": (modules.get("pit_industry") or {}).get("industry_code"),
        "issuer_linkage": {
            "status": ben.get("beneficiary_status"), "confidence": ben.get("confidence_level"),
            "matched_revenue_ratio_pct": ben.get("matched_revenue_ratio_pct"),
            "announcement_count": ben.get("cninfo_announcements_pit_count"),
            "extraction_summary": ben.get("content_extraction_summary"),
            "records": evidence,
        },
        "financial_status": fin.get("status"), "financial_metrics": fin.get("metrics"),
        "financial_pit_audit": fin.get("pit_audit"),
        "institutional_status": inst.get("status"),
        "institutional_evidence": {
            "top10_report_date": top10.get("report_date"), "top10_notice_date": top10.get("notice_date"),
            "institutional_count": top10.get("institutional_count"),
            "institutional_hold_ratio_pct": top10.get("institutional_hold_ratio_pct"),
            "previous_institutional_count": top10.get("prev_institutional_count"),
            "previous_institutional_hold_ratio_pct": top10.get("prev_institutional_hold_ratio_pct"),
            "shareholder_count": conc.get("holder_total_num"),
            "shareholder_qoq_change_pct": conc.get("holder_qoq_chg_pct"),
            "lhb_events_last_180d": lhb.get("events_last_180d"),
            "lhb_events": (lhb.get("latest_events") or [])[:5],
            "unavailable_subsources": inst.get("unavailable_subsources"),
        },
        "technical_features": {
            k: tech.get(k) for k in (
                "status", "base_120d_width_pct", "base_250d_width_pct",
                "base_6_to_24m_width_pct", "pos_in_250d_pct", "vcp",
                "false_breakdown_reclaim", "pre_breakout_unusual_activity",
                "volume_ratio_5_20", "amount_ratio_5_20", "ma_bullish_aligned",
                "stock_ret20_pct", "stock_ret60_pct", "industry_strength_pit",
                "market_breadth", "ohlcv_amount_proxy_note",
            )
        },
        "radar": radar,
        "forward_simulation": {
            "status": sim.get("status"), "signal_date": sim.get("signal_date"),
            "actual_entry_date": sim.get("actual_entry_date"),
            "horizons": {
                h: {k: v.get(k) for k in (
                    "status", "actual_exit_date", "net_return_pct",
                    "gross_return_pct", "max_drawdown_pct", "mfe_pct",
                    "mae_pct", "exit_note"
                )} for h, v in horizons.items()
            },
        },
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
        "你是本项目的首席量化研究员、A股产业研究员和严格的反证审计员。任务不是写摘要或荐股，而是用极有限的Gemini额度，帮助龙行天下模型找到可证伪、可编码、可回测的主升浪优势。"
        "本轮仅分析输入中的10个历史案例，必须把每个案例的asof_date当作信息截止日。只允许使用输入中published_date/notice_date不晚于asof_date的证据；任何后来公告、后来财报、后来股价表现都不能用于解释当时决策。"
        "关键：先检查输入字段是否真实存在；不得把缺失字段脑补成有。每个结论必须指出对应输入证据或明确标记UNKNOWN。AI不能提升原始数据等级，不能把C_PARTIAL/UNVERIFIED说成已验证。"
        "研究重点按优先级："
        "A.政策到公司传导：区分政策目标行业、历史时点公司真实产品/业务、公告直接证据、订单/客户/收入兑现；指出概念沾边与主营不匹配的反例。"
        "B.财务兑现与质量：结合当时可见的营收、扣非利润、现金流、负债、应收/存货；辨别收入增长但利润/现金流恶化、资本开支压力、财务风险。"
        "C.机构证据：区分机构持股比例变化、股东户数变化、龙虎榜席位和真实连续资金流；严禁把龙虎榜或成交量代理写成机构净买入。说明当前数据究竟能证明什么、不能证明什么。"
        "D.主升浪预启动：检查120/250日及6-24个月底部、波动收缩VCP、假跌破收复、量价异动、均线结构、行业强度和市场广度。横盘只进入观察池，不等于买入。识别哪些信号可能滞后、互相矛盾或造成幸存者偏差。"
        "E.实际交易结果：参考输入中的20/60/120日净收益、最大回撤、MAE/MFE。不要只看收益；指出亏损、回撤、错过启动、涨停买不到等执行风险。"
        "本轮必须给出：1)10个案例逐案的政策相关性、公司受益证据等级、财务兑现、机构证据、雷达特征和交易结果判断；2)跨案例共同缺口；3)最值得优先攻关的3个问题，按预期信息增益/可获得性/额度成本排序；4)每个问题对应的可执行数据任务，写明数据源类型、所需字段、历史可得性、公告时间字段、去重/复权/PIT陷阱、通过标准；5)提出最多3个可编码假设，给出明确的入场观察条件、触发条件、退出/失效条件和反例；6)下一轮最小实验设计，避免一次性全市场大回测。"
        "额度策略：不要重复描述背景；不要求泛泛联网搜索；不提出需要付费大模型多轮调用的任务。把一次输出集中在最有价值的研究决策上。不要声称你执行了代码、查询了外部数据库或验证了事实。"
        "研究纪律：不得挑选事后涨幅最大的股票反推规则；必须纳入失败案例；明确样本数太小不能证明有效；未来数据泄漏、财务重述、行业分类漂移、停牌涨跌停和交易成本必须列为风险。"
        "仅返回严格JSON，不要Markdown代码围栏。顶层结构：{model_scope_note:string, executive_findings:[string], cross_case_gaps:[{gap:string, evidence_from_cases:[string], why_it_matters:string, priority:1|2|3}], cases:[{case_id:string, policy_relevance:direct|indirect|weak|none|unknown, issuer_link:direct|indirect|concept_only|contradicted|unknown, evidence_grade:A|B|C|UNVERIFIED, financial_quality:positive|mixed|negative|unknown, institutional_evidence:positive|mixed|negative|unavailable, radar_assessment:string, forward_result_assessment:string, supporting_facts:[string], counter_evidence:[string], pit_violations:[string], missing_primary_evidence:[string], confidence:0-1}], priority_tasks:[{rank:1|2|3, task:string, rationale:string, source_types:[string], required_fields:[string], pit_constraints:[string], feasibility:high|medium|low, expected_information_gain:high|medium|low, acceptance_test:string}], testable_hypotheses:[{name:string, observation_conditions:[string], trigger_conditions:[string], invalidation_conditions:[string], counterexamples_to_include:[string], required_fields:[string]}], next_minimal_experiment:string, forbidden_conclusions:[string]}. "
        "cited_input_urls如需出现，只能逐字引用输入中出现的URL，不得编造链接。没有证据就写UNKNOWN，不得输出股票买卖建议。\n"
        + json.dumps(cases, ensure_ascii=False, separators=(",", ":"))
    )
