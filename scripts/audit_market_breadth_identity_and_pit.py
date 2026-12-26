#!/usr/bin/env python3
"""Fail-closed C2/C6 evidence audit for market breadth data."""
from __future__ import annotations
import argparse, csv, json
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

OFFICIAL_HOSTS = (".bse.cn", ".sse.com.cn", ".szse.cn", ".cninfo.com.cn", ".csrc.gov.cn")

def load_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]

def official_url(value):
    try:
        host = (urlparse(str(value)).hostname or "").lower()
        return any(host == item.lstrip(".") or host.endswith(item) for item in OFFICIAL_HOSTS)
    except Exception:
        return False

def aware_timestamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except (TypeError, ValueError):
        return False

def parse_lifecycle_date(value):
    raw = str(value or "").strip()
    if len(raw) == 8 and raw.isdigit():
        return datetime.strptime(raw, "%Y%m%d").date()
    return date.fromisoformat(raw)

def lifecycle_date_order_valid(row):
    status = row.get("row_status")
    if status == "current":
        # A current issuer must have a verified IPO/admission date and no
        # effective delisting date. Unknown statuses never count as lifecycle.
        return not row.get("outDate") and row.get("outDate_verified") is not True
    if status != "delisted" or not row.get("outDate") or row.get("outDate_verified") is not True:
        return False
    try:
        return parse_lifecycle_date(row.get("ipoDate")) <= parse_lifecycle_date(row.get("outDate"))
    except (TypeError, ValueError):
        return False

def sha256_file(path):
    import hashlib
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def publisher_matches_url(publisher, url):
    host = (urlparse(str(url)).hostname or "").lower()
    expected = {
        "bse": (".bse.cn",),
        "sse": (".sse.com.cn",),
        "szse": (".szse.cn",),
        "cninfo": (".cninfo.com.cn",),
        "csrc": (".csrc.gov.cn",),
    }
    key = str(publisher or "").strip().lower()
    return key in expected and any(host.endswith(suffix) for suffix in expected[key])

def audit(source_dir, bse_dir, market_dir):
    source_dir, bse_dir, market_dir = map(Path, (source_dir, bse_dir, market_dir))
    # BaoStock full-universe coverage is a separate data-domain audit, not a
    # prerequisite for this PR's BSE lifecycle C2 or market-observation C6 gates.
    master_path = source_dir / "security-master-all-instruments.jsonl"
    equity_path = source_dir / "equity-universe.jsonl"
    master = load_jsonl(master_path) if master_path.is_file() else []
    equity = load_jsonl(equity_path) if equity_path.is_file() else []
    bse_manifest_path = bse_dir / "bse_probe_manifest.json"
    bse_manifest = json.loads(bse_manifest_path.read_text(encoding="utf-8")) if bse_manifest_path.exists() else {}
    bse_csv_path = bse_dir / "bse_securities.csv"
    if bse_csv_path.exists():
        with bse_csv_path.open(encoding="utf-8-sig", newline="") as f:
            bse_rows = list(csv.DictReader(f))
    else:
        bse_rows = []
    bse_codes = {str(r.get("code", "")).strip() for r in bse_rows if r.get("code")}
    master_codes = {str(r.get("code", "")).strip() for r in master}
    equity_codes = {str(r.get("code", "")).strip() for r in equity}
    bao_bse_codes = {c for c in master_codes if c.lower().startswith(("bj.", "bj"))}
    normalized = load_jsonl(market_dir / "normalized.jsonl")

    cninfo_candidates_path = bse_dir / "bse_delisted_candidates.jsonl"
    cninfo_candidates = load_jsonl(cninfo_candidates_path) if cninfo_candidates_path.exists() else []
    cninfo_manifest_path = bse_dir / "bse_delisted_candidates_manifest.json"
    cninfo_manifest = json.loads(cninfo_manifest_path.read_text(encoding="utf-8")) if cninfo_manifest_path.exists() else {}
    historical_path = bse_dir / "bse_historical_identity.jsonl"
    historical_rows = load_jsonl(historical_path) if historical_path.exists() else []
    historical_manifest_path = bse_dir / "bse_historical_identity_manifest.json"
    historical_manifest = json.loads(historical_manifest_path.read_text(encoding="utf-8")) if historical_manifest_path.exists() else {}
    bse_daily_manifest_path = bse_dir / "daily-turnover" / "bse_daily_turnover_manifest.json"
    bse_daily_manifest = json.loads(bse_daily_manifest_path.read_text(encoding="utf-8")) if bse_daily_manifest_path.exists() else {}
    current_rows = [r for r in historical_rows if r.get("row_status") == "current"]
    delisted_rows = [r for r in historical_rows if r.get("row_status") == "delisted"]
    current_lifecycle_rows = [
        r for r in current_rows
        if r.get("ipoDate_verified") is True and r.get("ipoDate") and lifecycle_date_order_valid(r)
    ]
    delisted_lifecycle_rows = [
        r for r in delisted_rows
        if r.get("ipoDate_verified") is True and r.get("ipoDate")
        and r.get("outDate_verified") is True and r.get("outDate")
        and lifecycle_date_order_valid(r)
    ]
    lifecycle_verified_rows = current_lifecycle_rows + delisted_lifecycle_rows
    historical_codes = [str(r.get("code") or "").strip() for r in historical_rows]
    unique_historical_codes = {code for code in historical_codes if code}
    historical_rows_have_provenance = all(
        r.get("code")
        and r.get("source_payload_sha256")
        and len(str(r.get("source_payload_sha256"))) == 64
        and r.get("known_at") and aware_timestamp(r.get("known_at"))
        and r.get("source_url") and official_url(r.get("source_url"))
        and (not r.get("source_public_at_verified") or aware_timestamp(r.get("source_public_at")))
        for r in historical_rows
    )
    # Do not trust the aggregate coverage_complete flag alone: verify the
    # component gates and reconcile their counts against the actual row set.
    required_lifecycle_gates = (
        "current_lifecycle_complete",
        "delisted_lifecycle_complete",
        "official_delisting_search_pagination_complete",
        "delisted_search_pagination_complete",
        "cninfo_delisted_search_evidence_complete",
        "cninfo_delisted_page_payload_hashes_valid",
        "cninfo_delisted_enrichment_output_hash_valid",
        "cninfo_delisted_query_pagination_valid",
        "lifecycle_coverage_complete",
        "range_discovery_complete",
        "range_lifecycle_complete",
    )
    lifecycle_gates_complete = all(historical_manifest.get(key) is True for key in required_lifecycle_gates)
    expected_pages = historical_manifest.get("current_roster_pages_expected")
    fetched_pages = historical_manifest.get("current_roster_pages_fetched")
    historical_official = (
        bool(historical_rows)
        and historical_manifest.get("source_authenticity_verified") is True
        and historical_manifest.get("coverage_complete") is True
        and lifecycle_gates_complete
        and isinstance(expected_pages, int) and expected_pages > 0
        and fetched_pages == expected_pages
        and historical_manifest.get("combined_unique_codes") == len(historical_rows)
        and len(unique_historical_codes) == len(historical_rows)
        and historical_manifest.get("current_roster_unique_codes") == len(current_rows)
        and historical_manifest.get("delisted_lifecycle_rows_with_verified_ipo_and_out_dates") == len(delisted_lifecycle_rows)
        and historical_rows_have_provenance
        and len(lifecycle_verified_rows) == len(historical_rows)
    )
    reconciliation_path = bse_dir / "daily-reconciliation" / "bse_session_reconciliation_manifest.json"
    if reconciliation_path.exists():
        reconciliation = json.loads(reconciliation_path.read_text(encoding="utf-8"))
        raw_hashes = reconciliation.get("raw_report_hashes") or []
        inputs = reconciliation.get("inputs") or {}
        reconciliation_ok = (
            reconciliation.get("source_authenticity_verified") is True
            and reconciliation.get("all_sessions_turnover_reconciled") is True
            and reconciliation.get("all_observed_lifecycle_intervals_gap_free") is True
            and reconciliation.get("independent_historical_roster_verified") is True
            and reconciliation.get("suspension_classification_verified") is True
            and reconciliation.get("unexplained_missing_rows") == 0
            and reconciliation.get("turnover_mismatch_sessions") == 0
            and reconciliation.get("sessions_with_official_report") == reconciliation.get("sessions_expected")
            and len(raw_hashes) == reconciliation.get("sessions_expected")
            and all(x.get("sha256") and len(x["sha256"]) == 64 for x in raw_hashes)
            and inputs.get("bse_official_daily_bars", {}).get("sha256")
            and len(inputs["bse_official_daily_bars"]["sha256"]) == 64
            and reconciliation.get("output_jsonl", {}).get("sha256")
            and len(reconciliation["output_jsonl"]["sha256"]) == 64
        )
    else:
        legacy_path = bse_dir / "session_reconciliation.json"
        reconciliation = json.loads(legacy_path.read_text(encoding="utf-8")) if legacy_path.exists() else {}
        reconciliation_ok = (
            reconciliation.get("all_sessions_reconciled") is True
            and reconciliation.get("missing_unexplained") == 0
            and reconciliation.get("unexpected_total") == 0
            and reconciliation.get("source_authenticity_verified") is True
            and all((v.get("sha256") and len(v["sha256"]) == 64) for v in reconciliation.get("inputs", {}).values())
        )
    c2_blockers = []
    probe_status_path = bse_dir.parent / "bse-probe-command-status.tsv"
    failed_probe_commands = []
    if probe_status_path.is_file():
        for line_no, line in enumerate(probe_status_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            parts = line.split("\t", 1)
            try:
                exit_code = int(parts[0])
            except (ValueError, IndexError):
                failed_probe_commands.append(f"line {line_no}: malformed status record")
                continue
            if exit_code != 0:
                command = parts[1] if len(parts) > 1 else "unknown command"
                failed_probe_commands.append(f"exit={exit_code} {command}")
    # Command exit codes are diagnostics only; C2 is decided from the final
    # hash-backed lifecycle manifests below. Optional probes may fail without
    # invalidating independently complete issuer lifecycle evidence.
    if not historical_official:
        c2_blockers.append(
            f"Historical BSE issuer lifecycle evidence is incomplete: {len(historical_rows)} rows "
            f"({len(current_lifecycle_rows)}/{len(current_rows)} current rows with verified IPO dates; "
            f"{len(delisted_lifecycle_rows)}/{len(delisted_rows)} delisted rows with verified IPO and effective out dates; "
            f"{len(historical_rows) - len(lifecycle_verified_rows)} rows fail lifecycle classification/date checks). "
            "C2 requires unique issuer codes, complete component pagination, and verified dates for each current or delisted issuer."
        )
    c2_pass = not c2_blockers

    verified_publications = 0
    verified_derived = 0
    verified_observations = 0
    strict_pit_eligible = 0
    invalid_publication_examples = []
    for index, row in enumerate(normalized):
        data_class = row.get("data_class") or row.get("record_class")
        if not data_class:
            data_class = "official_source_event" if row.get("source_public_at") else "unclassified"
        evidence = row.get("source_publication_evidence") or {}
        valid = False
        if data_class == "official_source_event":
            timestamp = row.get("source_public_at")
            payload_path = market_dir / str(evidence.get("source_payload_path") or "__missing_source_payload__")
            try:
                payload_hash_matches = (
                    payload_path.is_file()
                    and evidence.get("source_payload_sha256") == sha256_file(payload_path)
                )
            except OSError:
                payload_hash_matches = False
            valid = (
                row.get("source_public_at_verified") is True
                and aware_timestamp(timestamp)
                and evidence.get("published_at") == timestamp
                and evidence.get("document_id")
                and evidence.get("source_field")
                and payload_hash_matches
                and official_url(evidence.get("url"))
                and publisher_matches_url(evidence.get("publisher"), evidence.get("url"))
            )
            if valid:
                verified_publications += 1
        elif data_class == "market_observation":
            payload_path = market_dir / str(row.get("source_payload_path") or "__missing_source_payload__")
            try:
                payload_hash_matches = payload_path.is_file() and row.get("source_payload_sha256") == sha256_file(payload_path)
            except OSError:
                payload_hash_matches = False
            valid = (
                bool(row.get("trade_date"))
                and bool(row.get("source") or row.get("provider"))
                and aware_timestamp(row.get("captured_at"))
                and aware_timestamp(row.get("available_at"))
                and aware_timestamp(row.get("known_at"))
                and payload_hash_matches
            )
            if valid:
                verified_observations += 1
        elif data_class == "derived_metric":
            payload_path = market_dir / str(row.get("input_snapshot_path") or "__missing_input_snapshot__")
            try:
                snapshot_hash_matches = payload_path.is_file() and row.get("input_snapshot_sha256") == sha256_file(payload_path)
            except OSError:
                snapshot_hash_matches = False
            inputs = row.get("input_dataset_ids")
            valid = (
                bool(row.get("observation_date"))
                and bool(row.get("formula_id"))
                and bool(row.get("formula_version"))
                and isinstance(inputs, list) and len(inputs) > 0
                and snapshot_hash_matches
                and aware_timestamp(row.get("computed_at"))
                and aware_timestamp(row.get("available_at"))
                and aware_timestamp(row.get("known_at"))
            )
            if valid:
                verified_derived += 1
        if valid:
            decision_at = row.get("pit_decision_at")
            available_at = row.get("available_at") or row.get("known_at")
            if aware_timestamp(decision_at) and aware_timestamp(available_at):
                try:
                    if datetime.fromisoformat(str(available_at).replace("Z", "+00:00")) <= datetime.fromisoformat(str(decision_at).replace("Z", "+00:00")):
                        strict_pit_eligible += 1
                except (TypeError, ValueError):
                    pass
        if not valid and len(invalid_publication_examples) < 5:
            invalid_publication_examples.append({"row": index, "data_class": data_class, "evidence": evidence})
    c6_pass = bool(normalized) and (
        verified_publications + verified_observations + verified_derived == len(normalized)
    )
    strict_pit_ready = bool(normalized) and strict_pit_eligible == len(normalized)
    report = {
        "schema": "longxing.market-breadth-c2-c6-cross-audit.v2",
        "bse_source": bse_manifest.get("source"),
        "bse_current_rows": len(bse_rows),
        "bse_current_unique_codes": len(bse_codes),
        "bse_daily_turnover_rows": bse_daily_manifest.get("success_rows", 0),
        "bse_daily_turnover_coverage_complete": bse_daily_manifest.get("coverage_complete") is True,
        "bse_daily_turnover_source_public_at_verified_rows": bse_daily_manifest.get("source_public_at_verified_rows", 0),
        "bse_current_list_complete": bse_manifest.get("current_universe_complete") is True,
        "baostock_all_instruments": len(master),
        "baostock_equities": len(equity),
        "baostock_bse_codes": len(bao_bse_codes),
        "baostock_equity_codes": len(equity_codes),
        "cninfo_delisted_candidate_rows": len(cninfo_candidates),
        "cninfo_delisted_candidate_unique_codes": len({r.get("code") for r in cninfo_candidates if r.get("code")}),
        "cninfo_candidates_with_official_publication_time": sum(bool(r.get("source_public_at_verified")) for r in cninfo_candidates),
        "cninfo_candidate_pagination_complete": cninfo_manifest.get("pagination_complete") is True,
        "cninfo_candidate_coverage_complete": cninfo_manifest.get("coverage_complete") is True,
        "cninfo_candidate_manifest": cninfo_manifest,
        "historical_bse_roster_rows": len(historical_rows),
        "historical_bse_current_rows": len(current_rows),
        "historical_bse_delisted_rows": len(delisted_rows),
        "historical_bse_current_rows_with_verified_ipoDate": len(current_lifecycle_rows),
        "historical_bse_delisted_rows_with_verified_ipo_and_out_dates": len(delisted_lifecycle_rows),
        "historical_bse_rows_with_verified_lifecycle_dates": len(lifecycle_verified_rows),
        # Backward-compatible field now has its literal meaning: both IPO and out dates.
        "historical_bse_lifecycle_rows_with_verified_ipo_out_dates": len(delisted_lifecycle_rows),
        "historical_bse_rows_with_invalid_lifecycle_status_or_dates": len(historical_rows) - len(lifecycle_verified_rows),
        "historical_bse_duplicate_code_rows": len(historical_rows) - len(unique_historical_codes),
        "historical_bse_current_rows_missing_verified_ipoDate": len(current_rows) - len(current_lifecycle_rows),
        "historical_bse_roster_official_and_timestamped": historical_official,
        "historical_bse_manifest": historical_manifest,
        "per_session_reconciliation_present": reconciliation_ok,
        "bse_daily_reconciliation_summary": {k:reconciliation.get(k) for k in ("sessions_expected","sessions_with_official_report","turnover_exact_match_sessions","turnover_mismatch_sessions","zero_volume_rows","zero_volume_rows_covered_by_verified_suspension","zero_volume_rows_unclassified","unexplained_missing_rows","independent_historical_roster_verified","suspension_classification_verified","verified_suspension_notice_rows")},
        "bse_daily_reconciliation_manifest": reconciliation,
        "C2": {"pass": c2_pass, "blockers": c2_blockers},
        "failed_probe_commands_diagnostic_only": failed_probe_commands,
        "live_records": len(normalized),
        "records_with_verified_official_source_public_at": verified_publications,
        "records_with_verified_market_observation_lineage": verified_observations,
        "records_with_verified_derived_metric_lineage": verified_derived,
        "strict_pit_eligible_records": strict_pit_eligible,
        "strict_pit_ready": strict_pit_ready,
        "records_missing_verified_official_source_public_at": len(normalized) - verified_publications,
        "invalid_publication_examples": invalid_publication_examples,
        "C6": {"pass": c6_pass, "blocker": None if c6_pass else "Each row must satisfy provenance rules for its data class: official event, source market observation, or reproducible derived metric. Official publication timestamps are required only for official publication events; derived metrics use input lineage and computation/availability timestamps."},
        "contract_pass": c2_pass and c6_pass,
        "decision": "PASS" if c2_pass and c6_pass else "PARTIAL_NOT_ACCEPTED"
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
    report = audit(args.source_audit, args.bse_dir, args.market_dir)
    return 0 if report.get("contract_pass") is True else 2

if __name__ == "__main__":
    raise SystemExit(main())
