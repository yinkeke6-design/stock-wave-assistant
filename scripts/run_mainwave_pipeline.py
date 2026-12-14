#!/usr/bin/env python3
"""End-to-end real-data Main-Wave Linkage Pipeline (Stage 1 / Stage 2 / Custom Case)."""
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
from mainwave.market_engine import (
    build_market_index_and_extract,
    compute_technical_features,
    simulate_forward_execution,
)
from mainwave.pit_financials import query_pit_financials
from mainwave.pit_industry import evaluate_policy_industry_chain, query_pit_industry
from mainwave.policy_events import query_policy_events
from mainwave.radar_signal import generate_main_wave_signal

STAGE1_CASES: List[Dict[str, str]] = [
    {
        "case_id": "STAGE1-CASE-01",
        "code": "sh.600584",
        "event_date": "2014-09-24",
        "event_id": "EVENT-20140924-IC-FUND",
        "notes": "国家集成电路产业投资基金设立及推进纲要落地",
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
    {"case_id": "CASE-02", "code": "sh.600584", "event_date": "2014-09-24", "event_id": "EVENT-20140924-IC-FUND", "notes": "国家集成电路大基金-长电科技"},
    {"case_id": "CASE-03", "code": "sz.300024", "event_date": "2015-05-19", "event_id": "EVENT-20150519-MIC2025", "notes": "中国制造2025-机器人"},
    {"case_id": "CASE-04", "code": "sh.600276", "event_date": "2015-08-19", "event_id": "EVENT-20150819-PHARMA-REFORM", "notes": "药品审评审批改革-恒瑞医药"},
    {"case_id": "CASE-05", "code": "sz.000401", "event_date": "2017-04-01", "event_id": "EVENT-20170401-XIONGAN", "notes": "雄安新区设立-冀东水泥"},
    {"case_id": "CASE-06", "code": "sh.600406", "event_date": "2018-09-08", "event_id": "EVENT-20180908-UHV-GRID", "notes": "特高压输变电规划-国电南瑞"},
    {"case_id": "CASE-07", "code": "sz.000063", "event_date": "2019-06-06", "event_id": "EVENT-20190606-5G-LICENSE", "notes": "5G商用牌照发放-中兴通讯"},
    {"case_id": "CASE-08", "code": "sh.601012", "event_date": "2021-10-24", "event_id": "EVENT-20211024-DUAL-CARBON", "notes": "双碳顶层意见-隆基绿能"},
    {"case_id": "CASE-09", "code": "sz.002030", "event_date": "2023-05-29", "event_id": "EVENT-20230529-WATER-NETWORK", "notes": "反例证伪检查:国家水网规划 vs 达安基因(体外诊断非水利)"},
    {"case_id": "CASE-10", "code": "sz.000099", "event_date": "2024-04-01", "event_id": "EVENT-20240401-LOW-ALTITUDE", "notes": "通用航空与低空经济方案-中信海直"},
]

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

    # 5. Institutional & Capital Flow (strict PIT)
    inst_flow = query_institutional_and_capital_flow(code, asof, cache_dir=cache_dir / "http")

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
        technical=tech,
    )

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
        "layer6_technical_ohlcv": tech.get("status"),
        "layer7_radar_signal": radar.get("tier"),
        "layer8_forward_simulation": forward_sim.get("status"),
    }

    return {
        "case_id": case_cfg.get("case_id", f"CUSTOM-{code}-{asof}"),
        "code": code,
        "company_name": beneficiary.get("company_name") or pit_ind.get("code_name"),
        "event_date": asof,
        "event_id": event_id,
        "notes": case_cfg.get("notes"),
        "layer_statuses": layer_statuses,
        "modules": {
            "policy_events": policy_res,
            "pit_industry": pit_ind,
            "industry_chain": chain,
            "beneficiary_evidence": beneficiary,
            "pit_financials": financials,
            "institutional_flow": inst_flow,
            "technical_features": tech,
            "main_wave_radar": radar,
            "forward_execution_simulation": forward_sim,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("1", "2", "custom"), default="1")
    parser.add_argument("--code")
    parser.add_argument("--date")
    parser.add_argument("--event-id")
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
    # Pre-collect target codes + up to 40 PIT industry peers per case so daily_all.csv.gz is scanned ONCE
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

    report = {
        "schema_version": DATA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stage": args.stage,
        "data_dictionary": DATA_DICTIONARY,
        "dataset_audit": {
            "securities_master": {k: v for k, v in sec_master.items() if k != "records"},
            "market_index_prime": prime_info,
        },
        "cases": results,
    }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(results)} cases)")
    for c in results:
        print("===", c["case_id"], c["code"], c["company_name"], c["event_date"], "===")
        print("  Layer statuses:", json.dumps(c["layer_statuses"], ensure_ascii=False))
        sim = c["modules"]["forward_execution_simulation"]
        for hk, hv in sim.get("horizons", {}).items():
            print(f"  Sim {hk}: entry={hv.get('actual_entry_date')} exit={hv.get('actual_exit_date')} net={hv.get('net_return_pct')}% gross={hv.get('gross_return_pct')}% MFE={hv.get('mfe_pct')}% MAE={hv.get('mae_pct')}% MDD={hv.get('max_drawdown_pct')}%")


if __name__ == "__main__":
    main()
