#!/usr/bin/env python3
"""Fail-closed cross-check of current BSE universe and live publication-time evidence."""
from __future__ import annotations
import argparse, csv, json
from pathlib import Path

PUBLICATION_FIELDS = {"source_public_at", "first_public_at", "publish_time", "publishdate",
                      "publication_time", "官方发布时间", "发布时间", "公告时间"}

def load_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]

def audit(source_dir, bse_dir, market_dir):
    source_dir, bse_dir, market_dir = map(Path, (source_dir, bse_dir, market_dir))
    master = load_jsonl(source_dir / "security-master-all-instruments.jsonl")
    equity = load_jsonl(source_dir / "equity-universe.jsonl")
    bse_manifest = json.loads((bse_dir / "bse_probe_manifest.json").read_text(encoding="utf-8"))
    with (bse_dir / "bse_securities.csv").open(encoding="utf-8-sig", newline="") as f:
        bse_rows = list(csv.DictReader(f))
    bse_codes = {str(r.get("code", "")).strip() for r in bse_rows if r.get("code")}
    master_codes = {str(r.get("code", "")).strip() for r in master}
    equity_codes = {str(r.get("code", "")).strip() for r in equity}
    bao_bse_codes = {c for c in master_codes if c.lower().startswith("bj.")}
    normalized = load_jsonl(market_dir / "normalized.jsonl")
    pit_present = sum(1 for row in normalized if row.get("source_public_at") or row.get("first_public_at"))
    explicit_time_fields = set()
    for row in normalized:
        source = row.get("source_record") or row.get("fields") or {}
        if isinstance(source, dict):
            explicit_time_fields.update(k for k in source if k in PUBLICATION_FIELDS)
    c2_blockers = [
        "Eastmoney endpoint returned the current BSE universe only; no authoritative historical/delisted-BSE issuer master was supplied.",
        "BaoStock master has no BSE code rows, so it cannot bridge historical BSE identities or outDate intervals.",
        "No complete per-session expected/observed/suspended/missing reconciliation artifact was supplied."
    ]
    if bse_manifest.get("current_universe_complete") is not True:
        c2_blockers.insert(0, "Current BSE pagination itself is incomplete.")
    c6_pass = bool(normalized) and pit_present == len(normalized)
    report = {
        "schema": "longxing.market-breadth-c2-c6-cross-audit.v1",
        "bse_source": bse_manifest.get("source"),
        "bse_current_rows": len(bse_rows),
        "bse_current_unique_codes": len(bse_codes),
        "bse_current_list_complete": bse_manifest.get("current_universe_complete") is True,
        "baostock_all_instruments": len(master),
        "baostock_equities": len(equity),
        "baostock_bse_codes": len(bao_bse_codes),
        "baostock_equity_codes": len(equity_codes),
        "historical_delisted_bse_coverage": False,
        "per_session_reconciliation_present": False,
        "C2": {"pass": False, "blockers": c2_blockers},
        "official_publication_fields_seen_in_live_records": sorted(explicit_time_fields),
        "live_records": len(normalized),
        "records_with_source_public_at": pit_present,
        "C6": {"pass": c6_pass, "blocker": None if c6_pass else "No verified per-record official publication timestamp is present; retrieval known_at/captured_at are not substitutes."},
        "contract_pass": False,
        "decision": "PARTIAL_NOT_ACCEPTED"
    }
    out = bse_dir / "c2-c6-cross-audit.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source-audit", required=True)
    p.add_argument("--bse-dir", required=True)
    p.add_argument("--market-dir", required=True)
    args = p.parse_args()
    audit(args.source_audit, args.bse_dir, args.market_dir)

if __name__ == "__main__":
    main()
