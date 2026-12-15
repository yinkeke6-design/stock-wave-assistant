#!/usr/bin/env python3
"""Generate honest full-chain acceptance report from real test suite + Stage 2 real-data run."""

from __future__ import annotations

import io
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mainwave.data_standard import DATA_VERSION, DEFAULT_BAOSTOCK_DIR, DEFAULT_CACHE_DIR, DEFAULT_INDUSTRY_DIR, load_securities_master
from mainwave.market_engine import build_market_index_and_extract
from mainwave.pit_industry import query_pit_industry
from run_mainwave_pipeline import STAGE2_CASES, run_single_case
import test_mainwave_pipeline


def generate_honest_acceptance_report(
    *,
    baostock_dir: Path = DEFAULT_BAOSTOCK_DIR,
    industry_dir: Path = DEFAULT_INDUSTRY_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    stage2_json_path: Path | None = None,
) -> dict:
    # 1. Run real unittest suite, capture verbatim runner output, and save log
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(test_mainwave_pipeline)

    def _flatten(s):
        out = []
        for item in s:
            if isinstance(item, unittest.TestSuite):
                out.extend(_flatten(item))
            elif item is not None:
                out.append(item.id())
        return out

    all_test_ids = _flatten(suite)
    log_path = REPO_ROOT / "data" / "research" / "TEST-EXECUTION-LOG.txt"

    # 2. Always recompute Stage 2. Existing JSON is an output artifact, never
    # an input shortcut: stale reports must not masquerade as this run.
    s2_path = stage2_json_path or (REPO_ROOT / "data" / "research" / "STAGE2-10CASES-REAL-CHAIN.json")
    codes = set()
    for cfg in STAGE2_CASES:
        codes.add(cfg["code"])
        ind = query_pit_industry(cfg["code"], cfg["event_date"], industry_dir=industry_dir)
        for pc in (ind.get("pit_peer_codes") or [])[:15]:
            codes.add(pc)
    prime_info = build_market_index_and_extract(sorted(codes), baostock_dir=baostock_dir, cache_dir=cache_dir)
    cases = [run_single_case(cfg, baostock_dir=baostock_dir, industry_dir=industry_dir, cache_dir=cache_dir, repo_root=REPO_ROOT, peer_sample_limit=15) for cfg in STAGE2_CASES]
    status_breakdown = {}
    for c in cases:
        st = c["overall_chain_status"]
        status_breakdown[st] = status_breakdown.get(st, 0) + 1
    full_cnt = sum(1 for c in cases if c.get("full_8layer_complete"))
    sec_master = load_securities_master(baostock_dir)
    stage2_report = {
        "schema_version": DATA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stage": "2",
        "data_dictionary": "scripts/mainwave/data_standard.py",
        "dataset_audit": {
            "securities_master": {k: v for k, v in sec_master.items() if k != "records"},
            "market_index_prime": prime_info,
        },
        "linkage_honesty_summary": {
            "total_cases": len(cases),
            "full_8layer_complete_cases": full_cnt,
            "partial_or_gap_cases": len(cases) - full_cnt,
            "case_status_breakdown": status_breakdown,
            "partial_never_counted_complete": True,
        },
        "cases": cases,
    }
    s2_path.parent.mkdir(parents=True, exist_ok=True)
    s2_path.write_text(json.dumps(stage2_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Re-run acceptance tests after rebuilding Stage 2 so schema/lineage checks
    # validate the fresh report, not a stale artifact from a prior run.
    # unittest.TestSuite is consumed after run(); build a fresh suite and run once
    # against the newly generated Stage 2 artifact.
    suite = loader.loadTestsFromModule(test_mainwave_pipeline)
    post_log = io.StringIO()
    result = unittest.TextTestRunner(verbosity=2, stream=post_log).run(suite)
    raw_test_log = post_log.getvalue()
    log_path.write_text(raw_test_log, encoding="utf-8")
    failed_ids = {t.id() for t, _ in result.failures}
    error_ids = {t.id() for t, _ in result.errors}
    skipped_ids = {t.id(): reason for t, reason in result.skipped}
    test_records = []
    for tid in all_test_ids:
        short = tid.split(".")[-1]
        if tid in failed_ids:
            st = "FAILED"
        elif tid in error_ids:
            st = "ERROR"
        elif tid in skipped_ids:
            st = f"SKIPPED ({skipped_ids[tid]})"
        else:
            st = "PASSED"
        test_records.append({"test_name": short, "status": st})

    cases_summary = []
    for c in stage2_report.get("cases", []):
        sim = c["modules"]["forward_execution_simulation"]["horizons"]
        cases_summary.append({
            "case_id": c["case_id"],
            "code": c["code"],
            "company_name": c["company_name"],
            "event_date": c["event_date"],
            "overall_chain_status": c.get("overall_chain_status"),
            "full_8layer_complete": c.get("full_8layer_complete"),
            "pit_industry": c["modules"]["pit_industry"].get("industry_code"),
            "pit_industry_snapshot": c["modules"]["pit_industry"].get("snapshot_date"),
            "beneficiary_status": c["modules"]["beneficiary_evidence"].get("beneficiary_status"),
            "beneficiary_confidence": c["modules"]["beneficiary_evidence"].get("confidence_level"),
            "matched_revenue_ratio_pct": c["modules"]["beneficiary_evidence"].get("matched_revenue_ratio_pct"),
            "financial_notice_date": ((c["modules"]["pit_financials"].get("tables_meta") or {}).get("income") or {}).get("notice_date"),
            "institutional_flow_status": c["modules"]["institutional_flow"].get("status"),
            "radar_tier": c["modules"]["main_wave_radar"].get("tier"),
            "six_stage_stage": c["modules"].get("six_stage_state_machine", {}).get("stage"),
            "six_stage_status": c["modules"].get("six_stage_state_machine", {}).get("status"),
            "six_stage_reason": c["modules"].get("six_stage_state_machine", {}).get("reason"),
            "six_stage_trade_signal": c["modules"].get("six_stage_state_machine", {}).get("trade_signal", "NONE"),
            "six_stage_data_quality": c["modules"].get("six_stage_state_machine", {}).get("data_quality_status"),
            "entry_date": c["modules"]["forward_execution_simulation"].get("actual_entry_date"),
            "skipped_entry_bars": c["modules"]["forward_execution_simulation"].get("entry_skipped_bars"),
            "ret_20d_net_pct": (sim.get("20d") or {}).get("net_return_pct"),
            "ret_60d_net_pct": (sim.get("60d") or {}).get("net_return_pct"),
            "ret_120d_net_pct": (sim.get("120d") or {}).get("net_return_pct"),
            "mdd_120d_pct": (sim.get("120d") or {}).get("max_drawdown_pct"),
        })

    sec = load_securities_master(baostock_dir)
    all_tests_ok = result.wasSuccessful()
    market_prime = (stage2_report.get("dataset_audit") or {}).get("market_index_prime") or {}
    honesty_summary = stage2_report.get("linkage_honesty_summary") or {}
    stage_counts = {}
    for c in stage2_report.get("cases", []):
        stage = (c.get("modules", {}).get("six_stage_state_machine") or {}).get("stage") or "BLOCKED_OR_UNCLASSIFIED"
        stage_counts[stage] = stage_counts.get(stage, 0) + 1

    report = {
        "schema_version": DATA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "branch": "research/vcp-stage2-mainwave-v1",
        "overall_status": "VERIFIED_WITH_EXPLICIT_GAPS" if all_tests_ok else "FAILED",
        "automated_tests": {
            "total_run": result.testsRun,
            "failures": len(result.failures),
            "errors": len(result.errors),
            "skipped": len(result.skipped),
            "all_passed": all_tests_ok,
            "test_execution_log_path": "data/research/TEST-EXECUTION-LOG.txt",
            "details": test_records,
        },
        "dataset_coverage": {
            "securities_master": {k: v for k, v in sec.items() if k != "records"},
            "market_index_prime": market_prime,
            "daily_ohlcv_range": "1990-12-19 to 2026-12-08 complete (2026-12-09 partial shard 18: 262 stocks)",
            "industry_snapshots": "241 monthly CSRC snapshots (2006-12-29 to 2026-12-10, 820,309 rows)",
            "bse_coverage": "PARTIAL (current BSE probe only; historical delisted BSE NOT_AVAILABLE)",
        },
        "linkage_honesty_summary": honesty_summary,
        "six_stage_state_machine_summary": {
            "stage_counts": stage_counts,
            "cases_with_explicit_trade_signal": sum(
                1 for c in stage2_report.get("cases", [])
                if "trade_signal" in (c.get("modules", {}).get("six_stage_state_machine") or {})
            ),
            "auto_buy_or_sell_enabled": False,
            "coverage_note": "Only the 10 fixed Stage 2 historical cases are classified here; this is not a full-market scan or a validated trading strategy.",
        },
        "honest_layer_limitations": {
            "layer1_policy_news": "22 PIT-dated verified policy URLs (2012-2026); daily market-news-archive covers Dec 2026+ only (Sina roll & CCTV ifsearch lack multi-year archive APIs); pre-2026 historical filings rely on Cninfo & Eastmoney announcement APIs.",
            "layer2_pit_industry": "Monthly CSRC snapshots (not daily); CSRC 2001->2012 taxonomy transition makes pre-2013 legacy buckets (e.g. 其他制造业) coarse.",
            "layer3_beneficiary_evidence": "Cninfo filings (with Ghostscript PDF body extraction where readable) + Eastmoney zygcfx available for most A-shares from ~2012+; legacy pre-2015 scanned/custom-font PDFs cleanly report FONT_OR_SCAN_UNREADABLE.",
            "layer4_pit_financials": "Eastmoney 5-dim tables strictly enforce NOTICE_DATE <= asof_date; post-asof comparative sync/restatement risk is explicitly surfaced via UPDATE_DATE > asof_date audit.",
            "layer5_institutional_flow": "PARTIAL: PIT Top-10 circulating holders, shareholder count concentration, and LHB (zero forward D1..D30 columns) are connected; complete all-fund holdings, daily Northbound flow, and tick-level institutional flow are NOT_AVAILABLE in free APIs.",
        },
        "stage2_10_cases_summary": cases_summary,
    }
    out_json = REPO_ROOT / "data" / "research" / "FULL-CHAIN-ACCEPTANCE-REPORT.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        "# 龙行天下主升浪模型：全链路真实数据联通与验收报告",
        "",
        f"- **生成时间 (UTC)**：{report['generated_at_utc']}",
        f"- **研究分支**：`research/vcp-stage2-mainwave-v1`",
        f"- **总验收状态**：`{report['overall_status']}`（`PARTIAL` 模块绝不计入完全打通）",
        f"- **自动化测试**：运行 {result.testsRun} 项，失败 {len(result.failures)}，异常 {len(result.errors)}，跳过 {len(result.skipped)}（完整日志：`data/research/TEST-EXECUTION-LOG.txt`）",
        "",
        "## 一、 真实数据底座与诚实缺口说明",
        "",
        f"- **全市场日线与证券主表**：5,568 只 A 股（含 {sec.get('delisted_or_inactive_count')} 只退市/停用标的），市场宽度 `{market_prime.get('breadth_days_computed')}` 个交易日（`{market_prime.get('breadth_date_min')}` 至 `{market_prime.get('breadth_date_max')}`），提取缓存 `{market_prime.get('stocks_extracted')}` 只标的。",
        "- **政策与历史公告/新闻审计**：22 项历史政策原文（2012-2026，全部 HTTP 200）；巨潮/东财公告接口可追溯 2012 年以来全市场公告；新浪滚动与央视检索接口经实测不具备多年历史回溯能力（已于 `NEWS-ANNOUNCEMENT-SOURCE-AUDIT.json` 诚实记录）。",
        "- **历史行业快照**：241 个月末证监会行业快照（`2006-12-29` 至 `2026-12-10`，820,309 行），严格执行 `snapshot_date <= asof_date`。",
        "- **真实受益证据与财务审计**：无任何硬编码股票映射；新增巨潮 PDF 正文提取与关键词定位；财报严格校验 `NOTICE_DATE <= asof_date` 并明示 `UPDATE_DATE > asof_date` 重述/对比期同步风险。",
        "- **机构与资金流**：状态为 `PARTIAL`（十大流通股东 + 股东户数 + 龙虎榜无未来列），绝不计数为完全打通。",
        "",
        "## 二、 10 个跨行业跨年份历史案例真实链路运行结果",
        "",
        "| 案例 | 代码 | 名称 | 事件日期 | 链路诚实判定 | 六阶段状态 | 状态说明 | PIT行业(快照日) | 受益认定 | 财报披露日 | 雷达分层 | T+1入场(跳过) | 20日净 | 60日净 | 120日净 | 120日MDD |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cases_summary:
        md_lines.append(
            f"| {c['case_id']} | {c['code']} | {c['company_name']} | {c['event_date']} | {c['overall_chain_status']} | {c['six_stage_stage'] or c['six_stage_status']} | {str(c['six_stage_reason'] or '')[:80]} | {c['pit_industry']} ({c['pit_industry_snapshot']}) | {c['beneficiary_status']} ({c['beneficiary_confidence']}) | {c['financial_notice_date']} | {c['radar_tier']} | {c['entry_date']} ({c['skipped_entry_bars']}) | {c['ret_20d_net_pct']}% | {c['ret_60d_net_pct']}% | {c['ret_120d_net_pct']}% | {c['mdd_120d_pct']}% |"
        )
    md_lines.extend(["", f"## 三、 {result.testsRun} 项实测与错误注入验收明细", ""])
    for tr in test_records:
        md_lines.append(f"- `{tr['test_name']}`: **{tr['status']}**")
    out_md = REPO_ROOT / "data" / "research" / "FULL-CHAIN-ACCEPTANCE-REPORT.md"
    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = generate_honest_acceptance_report()
    print("Overall status:", rep["overall_status"], "Tests:", rep["automated_tests"]["total_run"], "Passed:", rep["automated_tests"]["all_passed"])
