#!/usr/bin/env python3
"""Reuse the preserved BaoStock artifact to audit long and short-history paths."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mainwave.data_standard import DEFAULT_BAOSTOCK_DIR, DEFAULT_CACHE_DIR, load_securities_master
from mainwave.market_engine import build_market_index_and_extract, load_stock_bars
from scan_mainwave_history import run_scan


def select_recent_codes(records: Dict[str, Dict[str, Any]], limit: int) -> List[str]:
    candidates = []
    for code, row in records.items():
        ipo = str(row.get("ipoDate") or "")
        if not ipo or code.startswith("bj.") or row.get("status") != "1":
            continue
        candidates.append((ipo, code))
    candidates.sort(reverse=True)
    return [code for _, code in candidates[:limit]]


def summarize_scan(report: Dict[str, Any]) -> Dict[str, Any]:
    summary = report["daily_state_summary"]
    states = report.get("daily_states") or []
    first_evidence_watch = next(
        (row for row in states if row.get("stage_path") == "EVIDENCE_RADAR"), None
    )
    first_consolidation_candidate = next(
        (
            row for row in states
            if (row.get("long_base_evidence") or {}).get("consolidation_duration_candidates")
            or (row.get("long_base_evidence") or {}).get("qualified_width_windows")
        ),
        None,
    )
    first_qualified_long_base = next(
        (row for row in states if row.get("base_valid") is True), None
    )
    return {
        "code": report["code"],
        "scan_start": report["scan_start"],
        "scan_end": report["scan_end"],
        "sessions_scanned": summary["sessions_scanned"],
        "stage_days": summary["stage_days"],
        "status_days": summary["status_days"],
        # This rolling audit deliberately supplies no policy/industry/beneficiary/
        # financial/institutional radar object. A missing radar WATCH is therefore
        # NOT evidence that the real evidence radar failed to detect a candidate.
        "radar_input_status": "NOT_SUPPLIED_TECHNICAL_ONLY_AUDIT",
        "first_evidence_radar_watch": first_evidence_watch.get("date") if first_evidence_watch else None,
        # Separate a measured consolidation candidate from an actually qualified
        # 250-session long base. The former alone is not a qualified base.
        "first_consolidation_candidate_evidence": (
            first_consolidation_candidate.get("date") if first_consolidation_candidate else None
        ),
        "first_qualified_long_base": (
            first_qualified_long_base.get("date") if first_qualified_long_base else None
        ),
        "continuation_observation_days": summary["continuation_observation_days"],
        "explicit_trade_signals": summary["explicit_trade_signals"],
        "price_acceleration_candidates_60d_ge_30pct": summary.get(
            "price_acceleration_candidates_60d_ge_30pct", []
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--recent-universe", type=int, default=30)
    parser.add_argument("--recent-scan-limit", type=int, default=8)
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    master = load_securities_master(DEFAULT_BAOSTOCK_DIR)
    if master.get("status") != "AVAILABLE":
        raise RuntimeError(f"BaoStock securities master unavailable: {master}")

    recent_universe = select_recent_codes(master["records"], args.recent_universe)
    targets = list(dict.fromkeys(["sh.600584", *recent_universe]))
    extraction = build_market_index_and_extract(targets, baostock_dir=DEFAULT_BAOSTOCK_DIR,
                                                cache_dir=DEFAULT_CACHE_DIR)
    if extraction.get("target_extraction_status") != "AVAILABLE":
        raise RuntimeError(f"Target OHLCV extraction incomplete: {extraction}")

    short_history = []
    for code in recent_universe:
        bars = load_stock_bars(code, baostock_dir=DEFAULT_BAOSTOCK_DIR, cache_dir=DEFAULT_CACHE_DIR)
        tradable = [bar for bar in bars if bar.get("tradestatus") == "1" and (bar.get("adj_close") or 0) > 0]
        if 60 <= len(tradable) < 250:
            short_history.append((len(tradable), code))
    short_history.sort(reverse=True)
    short_codes = [code for _, code in short_history[:args.recent_scan_limit]]

    scan_codes = list(dict.fromkeys(["sh.600584", *short_codes]))
    scans = []
    for code in scan_codes:
        report_path = output_dir / f"{code.replace('.', '-')}-rolling-scan.json"
        report = run_scan(code, report_path)
        scans.append(summarize_scan(report))

    result = {
        "schema_version": "mainwave-path-audit-v1",
        "research_only": True,
        "dataset": {
            "source": "reused baostock-full-dataset Actions artifact",
            "directory": str(DEFAULT_BAOSTOCK_DIR),
            "master_status": master.get("status"),
            "securities_in_master": master.get("total_securities"),
            "candidate_recent_ipo_universe": len(recent_universe),
            "short_history_60_to_249_sessions": [
                {"code": code, "tradable_sessions": count} for count, code in short_history
            ],
            "cache_directory": str(DEFAULT_CACHE_DIR),
            "extraction_status": extraction.get("target_extraction_status"),
            "newly_extracted": extraction.get("stocks_newly_extracted"),
            "already_cached": extraction.get("stocks_already_cached"),
        },
        "scans": scans,
        "interpretation": (
            "Causal as-of observation audit only. A short-history EVIDENCE_RADAR WATCH is not a long-base "
            "qualification, a confirmed main-wave launch, or a tradable strategy result. No trade signals."
        ),
    }
    (output_dir / "MAINWAVE-PATH-AUDIT.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"scanned_codes": scan_codes, "short_history_codes": short_codes,
                      "summaries": scans}, ensure_ascii=False))


if __name__ == "__main__":
    main()
