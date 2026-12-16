#!/usr/bin/env python3
"""Publish a compact, honest Python main-wave linkage snapshot for the Pages UI."""
# CI integration smoke marker: this file is executed before publishing the Pages snapshot.
from __future__ import annotations
import argparse
import json
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]

def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value

def build_snapshot(acceptance: dict, stage2: dict, *, run_id: str = "", commit: str = "", event_timing: dict | None = None) -> dict:
    tests = acceptance.get("automated_tests") or {}
    coverage = acceptance.get("dataset_coverage") or {}
    prime = coverage.get("market_index_prime") or {}
    securities = coverage.get("securities_master") or {}
    cases = []
    for case in stage2.get("cases") or []:
        modules = case.get("modules") or {}
        machine = modules.get("six_stage_state_machine") or {}
        cases.append({
            "company_name": case.get("company_name"),
            "code": case.get("code"),
            "event_date": case.get("event_date"),
            "chain_status": case.get("overall_chain_status"),
            "stage": machine.get("stage"),
            "stage_status": machine.get("status"),
            "reason": machine.get("reason"),
        })
    summary = acceptance.get("six_stage_state_machine_summary") or {}
    return {
        "schema_version": "mainwave-linkage-snapshot-v1",
        "generated_at_utc": acceptance.get("generated_at_utc") or datetime.now(timezone.utc).isoformat(),
        "ci_run_id": str(run_id),
        "commit": commit,
        "branch": "research/vcp-stage2-mainwave-v1",
        "overall_status": acceptance.get("overall_status", "UNVERIFIED"),
        "automated_tests": {
            "total_run": int(tests.get("total_run") or 0),
            "failures": int(tests.get("failures") or 0),
            "errors": int(tests.get("errors") or 0),
            "skipped": int(tests.get("skipped") or 0),
            "all_passed": bool(tests.get("all_passed")),
        },
        "dataset_coverage": {
            "securities_master": {
                "total_securities": securities.get("total_securities"),
                "active_count": securities.get("active_count"),
                "delisted_or_inactive_count": securities.get("delisted_or_inactive_count"),
                "manifest_quality_status": securities.get("manifest_quality_status"),
            },
            "market_index_prime": {
                "status": prime.get("status"),
                "market_breadth_status": prime.get("market_breadth_status"),
                "stocks_requested": prime.get("stocks_requested"),
                "stocks_extracted": prime.get("stocks_extracted"),
                "stocks_total_cached_in_dir": prime.get("stocks_total_cached_in_dir"),
                "total_rows_scanned": prime.get("total_rows_scanned"),
                "breadth_days_computed": prime.get("breadth_days_computed"),
                "breadth_date_min": prime.get("breadth_date_min"),
                "breadth_date_max": prime.get("breadth_date_max"),
                "breadth_latest_date_active_stocks": prime.get("breadth_latest_date_active_stocks"),
            },
            "daily_ohlcv_range": coverage.get("daily_ohlcv_range"),
        },
        "industry_rows": (acceptance.get("industry_audit") or {}).get("rows"),
        "industry_snapshots": (acceptance.get("industry_audit") or {}).get("snapshot_count"),
        "linkage_honesty_summary": acceptance.get("linkage_honesty_summary") or {},
        "six_stage_state_machine_summary": summary,
        "event_timing_research": ({
            "research_status": (event_timing or {}).get("research_status"),
            "case_count": (event_timing or {}).get("case_count"),
            "event_input_count": (event_timing or {}).get("event_input_count"),
            "alignment_rule": (event_timing or {}).get("alignment_rule"),
            "multiple_testing_method": ((event_timing or {}).get("placebo_control") or {}).get("multiple_testing_method"),
            "number_of_hypotheses": ((event_timing or {}).get("placebo_control") or {}).get("number_of_hypotheses"),
            "summary_by_event_type": (event_timing or {}).get("summary_by_event_type") or {},
            "placebo_control": (event_timing or {}).get("placebo_control") or {},
            "trade_signal": "NONE",
        } if event_timing else None),
        "coverage_note": summary.get("coverage_note") or "Full-market scan has not been verified.",
        "cases": cases,
        "live_enabled": False,
        "auto_buy_or_sell_enabled": False,
    }

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--acceptance", type=Path, default=ROOT / "data/research/FULL-CHAIN-ACCEPTANCE-REPORT.json")
    parser.add_argument("--stage2", type=Path, default=ROOT / "data/research/STAGE2-10CASES-REAL-CHAIN.json")
    parser.add_argument("--industry-audit", type=Path, default=ROOT / "output/PIT-INDUSTRY-AUDIT.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data/research/mainwave-linkage-latest.json")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--commit", default="")
    parser.add_argument("--event-timing", type=Path, default=ROOT / "output/EVENT-TIMING-PHASE2-PILOT.json")
    args = parser.parse_args()
    acceptance = read_json(args.acceptance)
    stage2 = read_json(args.stage2)
    if args.industry_audit.exists():
        audit = read_json(args.industry_audit)
        acceptance["industry_audit"] = {
            "rows": (audit.get("totals") or {}).get("rows"),
            "snapshot_count": (audit.get("snapshot_dates") or {}).get("count"),
        }
    event_timing = read_json(args.event_timing) if args.event_timing.exists() else None
    snapshot = build_snapshot(acceptance, stage2, run_id=args.run_id, commit=args.commit, event_timing=event_timing)
    if snapshot["automated_tests"]["total_run"] < 1 or len(snapshot["cases"]) != 10:
        raise SystemExit("Refusing to publish incomplete acceptance snapshot.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Published {args.output} ({len(snapshot['cases'])} cases; live_enabled=false)")

if __name__ == "__main__":
    main()
