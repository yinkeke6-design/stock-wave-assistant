#!/usr/bin/env python3
"""End-to-end real-data Main-Wave Linkage Pipeline (Stage 1 / Stage 2 / Custom Case).

Historical policy case dates are the public-information as-of dates, not later signing dates.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mainwave.beneficiary_evidence import trace_beneficiary_evidence
from mainwave.data_standard import (
    DATA_DICTIONARY,
    DATA_VERSION,
    DEFAULT_BAOSTOCK_DIR,
    DEFAULT_CACHE_DIR,
    DEFAULT_INDUSTRY_DIR,
    load_securities_master,
    norm_code,
)
from mainwave.institutional_flow import query_institutional_and_capital_flow
from mainwave.institutional_research import query_institutional_research
from mainwave.market_engine import (
    build_market_index_and_extract,
    compute_technical_features,
    simulate_forward_execution,
)
from mainwave.pit_financials import apply_cninfo_pdf_cross_verification, query_pit_financials
from mainwave.pit_industry import evaluate_policy_industry_chain, query_pit_industry
from mainwave.policy_events import query_policy_events
from mainwave.radar_signal import generate_main_wave_signal
from mainwave.stage_machine import evaluate_stage

STAGE1_CASES: List[Dict[str, str]] = [
    {
        "case_id": "STAGE1-CASE-01",
        "code": "sh.600584",
        "event_date": "2014-06-26",
        "event_id": "EVENT-20140626-IC-GUIDELINE",
        "notes": "2014-06-26已公开的国家集成电路产业发展推进纲要；以公开日为研究截点",
    },
    {
        "case_id": "STAGE1-CASE-02",
        "code": "sz.002594",
        "event_date": "2012-07-09",
        "event_id": "EVENT-20120709-NEV-PLAN",
        "notes": "国务院印发节能与新能源汽车产业发展规划（2012―2020年）",
    },
]

STAGE2_CASES: List[Dict[str, str]] = [
    {"case_id": "CASE-01", "code": "sz.002594", "event_date": "2012-07-09", "event_id": "EVENT-20120709-NEV-PLAN", "notes": "新能源汽车规划-比亚迪"},
    {"case_id": "CASE-02", "code": "sh.600584", "event_date": "2014-06-26", "event_id": "EVENT-20140626-IC-GUIDELINE", "notes": "2014-06-26集成电路推进纲要-长电科技；按政策公开日截取PIT信息"},
    {"case_id": "CASE-03", "code": "sz.300024", "event_date": "2015-05-19", "event_id": "EVENT-20150519-MIC2025", "notes": "中国制造2025-机器人"},
    {"case_id": "CASE-04", "code": "sh.600276", "event_date": "2015-08-19", "event_id": "EVENT-20150819-PHARMA-REFORM", "notes": "药品审评审批改革-恒瑞医药"},
    {"case_id": "CASE-05", "code": "sz.000401", "event_date": "2017-04-01", "event_id": "EVENT-20170401-XIONGAN", "notes": "雄安新区设立-冀东水泥"},
    {"case_id": "CASE-06", "code": "sh.600406", "event_date": "2018-09-08", "event_id": "EVENT-20180908-UHV-GRID", "notes": "特高压输变电规划-国电南瑞"},
    {"case_id": "CASE-07", "code": "sz.000063", "event_date": "2019-06-06", "event_id": "EVENT-20190606-5G-LICENSE", "notes": "5G商用牌照发放-中兴通讯"},
    {"case_id": "CASE-08", "code": "sh.601012", "event_date": "2021-10-24", "event_id": "EVENT-20211024-DUAL-CARBON", "notes": "双碳顶层意见-隆基绿能"},
    {"case_id": "CASE-09", "code": "sz.002030", "event_date": "2023-05-29", "event_id": "EVENT-20230529-WATER-NETWORK", "notes": "反例证伪检查:国家水网规划 vs 达安基因(体外诊断非水利)"},
    {"case_id": "CASE-10", "code": "sz.000099", "event_date": "2024-04-01", "event_id": "EVENT-20240401-LOW-ALTITUDE", "notes": "通用航空与低空经济方案-中信海直"},
]


def _classify_case_honesty(
    *,
    policy_res: Dict[str, Any],
    pit_ind: Dict[str, Any],
    beneficiary: Dict[str, Any],
    financials: Dict[str, Any],
    inst_flow: Dict[str, Any],
    tech: Dict[str, Any],
    radar: Dict[str, Any],
    forward_sim: Dict[str, Any],
) -> Dict[str, Any]:
    partial_layers: List[str] = []
    unverified_layers: List[str] = []

    if policy_res.get("status") != "AVAILABLE":
        unverified_layers.append("layer1_policy_news")
    if pit_ind.get("status") != "AVAILABLE":
        unverified_layers.append("layer2_pit_industry")

    b_stat = beneficiary.get("beneficiary_status")
    b_conf = beneficiary.get("confidence_level")
    if b_stat == "UNVERIFIED" or b_conf == "NOT_AVAILABLE":
        unverified_layers.append("layer3_beneficiary_evidence")
    elif b_conf == "C_PARTIAL" or b_stat == "CONCEPT_ONLY":
        partial_layers.append("layer3_beneficiary_evidence")

    fin_stat = financials.get("status")
    if fin_stat == "PARTIAL":
        partial_layers.append("layer4_pit_financials")
    elif fin_stat != "AVAILABLE":
        unverified_layers.append("layer4_pit_financials")

    inst_stat = inst_flow.get("status")
    if inst_stat == "PARTIAL":
        partial_layers.append("layer5_institutional_flow")
    elif inst_stat != "AVAILABLE":
        unverified_layers.append("layer5_institutional_flow")

    if tech.get("status") != "COMPUTED_REAL_OHLCV":
        unverified_layers.append("layer6_technical_ohlcv")

    # Layer 7 is a computed decision output, not a requirement for a bullish
    # tier. RISK_WARNING / NO_SIGNAL are valid computed outcomes; a missing or
    # unknown tier means the radar layer itself did not link successfully.
    radar_tier = radar.get("tier")
    valid_radar_tiers = {
        "RISK_WARNING", "MAIN_WAVE_CONFIRMATION", "OBSERVATION_POOL",
        "PRE_LAUNCH_RADAR", "NO_SIGNAL",
    }
    if radar_tier not in valid_radar_tiers:
        unverified_layers.append("layer7_radar_signal")

    if forward_sim.get("status") != "SIMULATED":
        unverified_layers.append("layer8_forward_simulation")

    core_layers_ok = (
        policy_res.get("status") == "AVAILABLE"
        and pit_ind.get("status") == "AVAILABLE"
        and fin_stat == "AVAILABLE"
        and tech.get("status") == "COMPUTED_REAL_OHLCV"
        and forward_sim.get("status") == "SIMULATED"
    )
    full_8layer_complete = (not partial_layers) and (not unverified_layers) and core_layers_ok

    if not core_layers_ok:
        overall_status = "INCOMPLETE_CORE_GAP"
    elif "layer3_beneficiary_evidence" in unverified_layers:
        overall_status = "PARTIAL_UNVERIFIED_BENEFICIARY"
    elif "layer3_beneficiary_evidence" in partial_layers:
        overall_status = "PARTIAL_WEAK_BENEFICIARY_AND_INSTITUTIONAL_GAP"
    elif partial_layers == ["layer5_institutional_flow"] and not unverified_layers:
        overall_status = "PARTIAL_INSTITUTIONAL_GAP"
    elif partial_layers or unverified_layers:
        overall_status = "PARTIAL_WITH_EXPLICIT_GAPS"
    else:
        overall_status = "COMPLETE"

    return {
        "overall_chain_status": overall_status,
        "full_8layer_complete": full_8layer_complete,
        "core_layers_pit_verified": core_layers_ok,
        "partial_layers": partial_layers,
        "unverified_or_unavailable_layers": unverified_layers,
        "honesty_rule_note": "PARTIAL layers (such as layer5_institutional_flow or C_PARTIAL beneficiary) NEVER count toward full_8layer_complete.",
    }


def _build_raw_lineage(
    *,
    code: str,
    baostock_dir: Path,
    cache_dir: Path,
    policy_res: Dict[str, Any],
    pit_ind: Dict[str, Any],
    beneficiary: Dict[str, Any],
    financials: Dict[str, Any],
    inst_flow: Dict[str, Any],
    inst_research: Dict[str, Any],
    tech: Dict[str, Any],
    forward_sim: Dict[str, Any],
) -> Dict[str, Any]:
    primary_policy = (policy_res.get("verified_policies") or [None])[0]
    tables_meta = financials.get("tables_meta") or {}
    return {
        "policy_source": {
            "event_id": primary_policy.get("event_id") if primary_policy else None,
            "published_date": primary_policy.get("published_date") if primary_policy else None,
            "source_url": primary_policy.get("source_url") if primary_policy else None,
            "http_status": primary_policy.get("http_status") if primary_policy else None,
        },
        "industry_source": {
            "snapshot_date": pit_ind.get("snapshot_date"),
            "industry_code": pit_ind.get("industry_code"),
            "snapshot_file": pit_ind.get("source_file"),
        },
        "beneficiary_sources": {
            "cninfo_announcements_pit_count": beneficiary.get("cninfo_announcements_pit_count"),
            "content_extraction_summary": beneficiary.get("content_extraction_summary"),
            "eastmoney_zygcfx_report_date": beneficiary.get("eastmoney_zygcfx_report_date"),
            "top_evidence_urls": [
                {
                    "source": r.get("source"),
                    "published_date": r.get("published_date"),
                    "url": r.get("url"),
                    "text_extraction_status": r.get("text_extraction_status"),
                }
                for r in (beneficiary.get("evidence_records") or [])[:4]
            ],
        },
        "financial_sources": {
            "eastmoney_tables": {
                tbl: {
                    "report_date": meta.get("report_date"),
                    "notice_date": meta.get("notice_date"),
                    "update_date": meta.get("update_date"),
                    "restatement_after_asof_warning": meta.get("restatement_after_asof_warning"),
                }
                for tbl, meta in tables_meta.items()
            },
            "baostock_pit_supplement": {
                "status": (financials.get("baostock_pit_supplement") or {}).get("status"),
                "tables": {
                    tbl: {
                        "status": meta.get("status"),
                        "report_date": meta.get("report_date"),
                        "notice_date": meta.get("notice_date"),
                        "rows_pit_available": meta.get("rows_pit_available"),
                    }
                    for tbl, meta in ((financials.get("baostock_pit_supplement") or {}).get("tables") or {}).items()
                },
            },
        },
        "institutional_sources": {
            "status": inst_flow.get("status"),
            "top10_report_date": (inst_flow.get("top10_freeholders_pit") or {}).get("report_date"),
            "top10_notice_date": (inst_flow.get("top10_freeholders_pit") or {}).get("notice_date"),
            "holdernum_notice_date": (inst_flow.get("shareholder_concentration_pit") or {}).get("notice_date"),
            "lhb_events_le_asof": (inst_flow.get("dragon_tiger_list_pit") or {}).get("total_events_le_asof"),
        },
        "institutional_research_sources": {
            "provider": inst_research.get("provider"),
            "provider_role": inst_research.get("provider_role"),
            "status": inst_research.get("status"),
            "raw_rows_scanned": inst_research.get("raw_rows_scanned"),
            "pit_rows_accepted": inst_research.get("pit_rows_accepted"),
            "latest_publish_date": inst_research.get("latest_publish_date"),
            "pagination_complete": inst_research.get("pagination_complete"),
            "activity_grouping_confidence": inst_research.get("activity_grouping_confidence"),
            "official_cninfo_crosscheck": "NOT_YET_PERFORMED",
            "source_url": inst_research.get("source_url"),
        },
        "market_ohlcv_source": {
            "daily_gz": str(baostock_dir / "daily_all.csv.gz"),
            "cached_stock_csv": str(cache_dir / "stocks" / f"{code}.csv"),
            "latest_trade_date": tech.get("latest_trade_date"),
            "tradable_bars_le_asof": tech.get("tradable_bars_le_asof"),
            "breadth_trade_date": (tech.get("market_breadth") or {}).get("trade_date"),
        },
        "forward_simulation_source": {
            "actual_entry_date": forward_sim.get("actual_entry_date"),
            "horizon_exits": {
                hk: hv.get("actual_exit_date")
                for hk, hv in (forward_sim.get("horizons") or {}).items()
            },
        },
    }


def run_single_case(
    case_cfg: Dict[str, str],
    *,
    baostock_dir: Path = DEFAULT_BAOSTOCK_DIR,
    industry_dir: Path = DEFAULT_INDUSTRY_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    repo_root: Path = REPO_ROOT,
    include_peer_strength: bool = True,
    peer_sample_limit: int = 40,
) -> Dict[str, Any]:
    code = norm_code(case_cfg["code"])
    asof = case_cfg["event_date"]
    event_id = case_cfg.get("event_id")
    if not code:
        raise ValueError(f"Invalid code: {case_cfg['code']}")

    # 1. Policy / News / Announcements
    policy_res = query_policy_events(asof, event_id=event_id, code=code, repo_root=repo_root, cache_dir=cache_dir / "http")
    primary_policy = (policy_res.get("verified_policies") or [None])[0]
    keywords = primary_policy.get("policy_keywords", []) if primary_policy else []

    # 2. PIT Industry & Chain
    pit_ind = query_pit_industry(code, asof, industry_dir=industry_dir)
    chain = evaluate_policy_industry_chain(primary_policy, pit_ind)

    # 3. PIT Financials (5 dimensions, strict NOTICE_DATE <= asof)
    financials = query_pit_financials(code, asof, cache_dir=cache_dir / "http")
    max_fin_rd = ((financials.get("tables_meta") or {}).get("income") or {}).get("report_date")

    # 4. Verified Beneficiary Evidence (no hardcoded stock map, guarded by NOTICE_DATE-verified report_date)
    beneficiary = trace_beneficiary_evidence(
        code,
        asof,
        policy_keywords=keywords,
        max_disclosed_report_date=max_fin_rd,
        cache_dir=cache_dir / "http",
    )

    # Admit BaoStock ratios only when all five dimensions reconcile to the matching original CNINFO PDF.
    financials = apply_cninfo_pdf_cross_verification(financials, beneficiary, asof)

    # 5. Institutional & Capital Flow (strict PIT)
    inst_flow = query_institutional_and_capital_flow(code, asof, cache_dir=cache_dir / "http")
    # Independent survey evidence layer. Missing/partial survey data never blocks radar confirmation.
    inst_research = query_institutional_research(code, asof, cache_dir=cache_dir / "http")

    # 6. Technical Features & Market Environment (causal backAdjustFactor, real breadth B20/B60)
    peer_codes = (pit_ind.get("pit_peer_codes") or [])[:peer_sample_limit] if (include_peer_strength and pit_ind.get("status") == "AVAILABLE") else None
    tech = compute_technical_features(
        code,
        asof,
        peer_codes=peer_codes,
        baostock_dir=baostock_dir,
        cache_dir=cache_dir,
    )

    # 7. Main-Wave 4-tier Radar (strictly PIT inputs)
    radar = generate_main_wave_signal(
        policy=policy_res,
        pit_industry=pit_ind,
        beneficiary=beneficiary,
        financials=financials,
        institutional_flow=inst_flow,
        institutional_research=inst_research,
        technical=tech,
        industry_chain=chain,
    )

    # Six-stage state machine is an explicit, separate layer from the legacy
    # evidence radar. No stage is assigned when real history is insufficient.
    stage_machine = evaluate_stage(technical=tech, radar=radar)

    # 8. Historical Trade Simulation (strictly after asof: T+1, limit locks, suspensions, causal adjust)
    forward_sim = simulate_forward_execution(
        code,
        asof,
        horizons=(20, 60, 120),
        baostock_dir=baostock_dir,
        cache_dir=cache_dir,
    )

    layer_statuses = {
        "layer1_policy_news": policy_res.get("status"),
        "layer2_pit_industry": pit_ind.get("status"),
        "layer3_beneficiary_evidence": f"{beneficiary.get('beneficiary_status')} ({beneficiary.get('confidence_level')})",
        "layer4_pit_financials": financials.get("status"),
        "layer5_institutional_flow": inst_flow.get("status"),
        "layer5b_institutional_research": inst_research.get("status"),
        "layer6_technical_ohlcv": tech.get("status"),
        "layer7_radar_signal": radar.get("tier"),
        "layer7_six_stage_machine": stage_machine.get("stage") or stage_machine.get("status"),
        "layer8_forward_simulation": forward_sim.get("status"),
    }

    honesty = _classify_case_honesty(
        policy_res=policy_res,
        pit_ind=pit_ind,
        beneficiary=beneficiary,
        financials=financials,
        inst_flow=inst_flow,
        tech=tech,
        radar=radar,
        forward_sim=forward_sim,
    )

    raw_lineage = _build_raw_lineage(
        code=code,
        baostock_dir=baostock_dir,
        cache_dir=cache_dir,
        policy_res=policy_res,
        pit_ind=pit_ind,
        beneficiary=beneficiary,
        financials=financials,
        inst_flow=inst_flow,
        inst_research=inst_research,
        tech=tech,
        forward_sim=forward_sim,
    )

    return {
        "case_id": case_cfg.get("case_id", f"CUSTOM-{code}-{asof}"),
        "code": code,
        "company_name": beneficiary.get("company_name") or pit_ind.get("code_name"),
        "event_date": asof,
        "event_id": event_id,
        "notes": case_cfg.get("notes"),
        "overall_chain_status": honesty["overall_chain_status"],
        "full_8layer_complete": honesty["full_8layer_complete"],
        "honesty_audit": honesty,
        "layer_statuses": layer_statuses,
        "raw_data_lineage": raw_lineage,
        "modules": {
            "policy_events": policy_res,
            "pit_industry": pit_ind,
            "industry_chain": chain,
            "beneficiary_evidence": beneficiary,
            "pit_financials": financials,
            "institutional_flow": inst_flow,
            "institutional_research": {**{k: v for k, v in inst_research.items() if k != "records"}, "records_sample": (inst_research.get("records") or [])[:20]},
            "technical_features": tech,
            "main_wave_radar": radar,
            "six_stage_state_machine": stage_machine,
            "forward_execution_simulation": forward_sim,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("1", "2", "custom"), default="1")
    parser.add_argument("--code")
    parser.add_argument("--date")
    parser.add_argument("--event-id")
    parser.add_argument("--rebuild-breadth", action="store_true")
    parser.add_argument("--baostock-dir", default=str(DEFAULT_BAOSTOCK_DIR))
    parser.add_argument("--industry-dir", default=str(DEFAULT_INDUSTRY_DIR))
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--output", default=str(REPO_ROOT / "data" / "research" / "STAGE1-REAL-CHAIN-REPORT.json"))
    args = parser.parse_args()

    baostock_dir = Path(args.baostock_dir)
    industry_dir = Path(args.industry_dir)
    cache_dir = Path(args.cache_dir)

    if args.stage == "custom":
        if not args.code or not args.date:
            raise SystemExit("--code and --date are required with --stage custom")
        cases_cfg = [{"case_id": "CUSTOM-01", "code": args.code, "event_date": args.date, "event_id": args.event_id}]
    elif args.stage == "2":
        cases_cfg = list(STAGE2_CASES)
    else:
        cases_cfg = list(STAGE1_CASES)

    sec_master = load_securities_master(baostock_dir)
    from mainwave.pit_industry import query_pit_industry as _qind
    codes_to_prime = set()
    for c in cases_cfg:
        nc = norm_code(c["code"])
        if nc:
            codes_to_prime.add(nc)
            ind_pre = _qind(nc, c["event_date"], industry_dir=industry_dir)
            peer_limit = 15 if args.stage == "2" else 40
            for pc in (ind_pre.get("pit_peer_codes") or [])[:peer_limit]:
                codes_to_prime.add(pc)

    prime_info = build_market_index_and_extract(
        sorted(codes_to_prime),
        baostock_dir=baostock_dir,
        cache_dir=cache_dir,
        force_rebuild_breadth=args.rebuild_breadth,
    )

    results = []
    for cfg in cases_cfg:
        results.append(
            run_single_case(
                cfg,
                baostock_dir=baostock_dir,
                industry_dir=industry_dir,
                cache_dir=cache_dir,
                repo_root=REPO_ROOT,
                peer_sample_limit=15 if args.stage == "2" else 40,
            )
        )

    status_breakdown: Dict[str, int] = {}
    for c in results:
        st = c["overall_chain_status"]
        status_breakdown[st] = status_breakdown.get(st, 0) + 1
    full_cnt = sum(1 for c in results if c["full_8layer_complete"])

    report = {
        "schema_version": DATA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stage": args.stage,
        "data_dictionary": DATA_DICTIONARY,
        "dataset_audit": {
            "securities_master": {k: v for k, v in sec_master.items() if k != "records"},
            "market_index_prime": prime_info,
        },
        "linkage_honesty_summary": {
            "total_cases": len(results),
            "full_8layer_complete_cases": full_cnt,
            "partial_or_gap_cases": len(results) - full_cnt,
            "case_status_breakdown": status_breakdown,
            "partial_never_counted_complete": True,
        },
        "cases": results,
    }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(results)} cases) | full_complete={full_cnt}/{len(results)} | breakdown={status_breakdown}")
    for c in results:
        print("===", c["case_id"], c["code"], c["company_name"], c["event_date"], "->", c["overall_chain_status"], "===")
        print("  Layer statuses:", json.dumps(c["layer_statuses"], ensure_ascii=False))
        sim = c["modules"]["forward_execution_simulation"]
        for hk, hv in sim.get("horizons", {}).items():
            print(f"  Sim {hk}: entry={hv.get('actual_entry_date')} exit={hv.get('actual_exit_date')} net={hv.get('net_return_pct')}% gross={hv.get('gross_return_pct')}% MFE={hv.get('mfe_pct')}% MAE={hv.get('mae_pct')}% MDD={hv.get('max_drawdown_pct')}%")


if __name__ == "__main__":
    main()
