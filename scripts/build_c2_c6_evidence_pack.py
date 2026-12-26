#!/usr/bin/env python3
"""Build a reproducible, fail-closed C2/C6 evidence pack from a frozen Actions artifact."""
from __future__ import annotations
import argparse, csv, hashlib, json, os
from collections import defaultdict, Counter
from datetime import datetime
from pathlib import Path
try:
    from scripts.strict_pit_filter import strict_pit_filter
except ModuleNotFoundError:
    from strict_pit_filter import strict_pit_filter

SOURCE_RUN_ID = os.environ.get("GITHUB_RUN_ID", "unknown")
SOURCE_ARTIFACT_ID = os.environ.get("SOURCE_ARTIFACT_ID")
SOURCE_ARTIFACT_SHA256 = os.environ.get("SOURCE_ARTIFACT_SHA256")

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def load_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def build(source_root, output_dir):
    root, out = Path(source_root), Path(output_dir)
    bse = root / "bse-current"
    recon_path = bse / "daily-reconciliation" / "bse_session_reconciliation.jsonl"
    recon_manifest_path = bse / "daily-reconciliation" / "bse_session_reconciliation_manifest.json"
    bars_path = bse / "official-kline-history" / "bse_official_daily_bars.jsonl"
    identity_path = bse / "bse_historical_identity.jsonl"
    events_path = bse / "suspension-resumption" / "bse_suspension_resumption_events.jsonl"
    normalized_path = root / "output" / "normalized.jsonl"
    csv_path = bse / "bse_securities.csv"
    cross_audit_path = bse / "c2-c6-cross-audit.json"
    for required in (identity_path, normalized_path, csv_path, cross_audit_path):
        if not required.is_file():
            raise FileNotFoundError(f"required frozen evidence input missing: {required}")
    out.mkdir(parents=True, exist_ok=True)
    recon = load_jsonl(recon_path) if recon_path.is_file() else []
    bars = load_jsonl(bars_path) if bars_path.is_file() else []
    identity = load_jsonl(identity_path)
    events = load_jsonl(events_path) if events_path.is_file() else []
    normalized = load_jsonl(normalized_path)
    recon_manifest = load_json(recon_manifest_path) if recon_manifest_path.is_file() else {}
    cross_audit = load_json(cross_audit_path)
    by_day = defaultdict(set)
    for row in bars:
        by_day[str(row["trade_date"])].add(str(row["code"]))
    roster = {str(row["code"]): row for row in identity}

    # Only verified, dated suspension/resumption notices can produce a suspension label.
    events_by_code = defaultdict(list)
    for event in events:
        if (event.get("event_date_verified") is True and event.get("source_public_at_verified") is True
                and event.get("event_date") and event.get("event_type") in ("suspension", "resumption")):
            events_by_code[str(event.get("code"))].append((str(event["event_date"]), event["event_type"]))
    intervals = defaultdict(list)
    for code, items in events_by_code.items():
        active = None
        for day, kind in sorted(items):
            if kind == "suspension" and active is None:
                active = day
            elif kind == "resumption" and active is not None:
                intervals[code].append((active, day))
                active = None

    mismatches = sorted((r for r in recon if r.get("turnover_match") is False
                         and r.get("official_turnover_cny") is not None), key=lambda r: r["trade_date"])
    sample = mismatches[:50]
    mismatch_rows, suspension_rows = [], []
    for rec in sample:
        day = str(rec["trade_date"])
        breadth_codes = by_day.get(day, set())
        universe_codes = set()
        for code, life in roster.items():
            ipo = str(life.get("ipoDate") or "").replace("-", "")[:8]
            out_date = str(life.get("outDate") or "").replace("-", "")[:8]
            day_key = day.replace("-", "")
            if ipo.isdigit() and ipo <= day_key and (not out_date or not out_date.isdigit() or day_key < out_date):
                universe_codes.add(code)
        breadth_only = sorted(breadth_codes - universe_codes)
        universe_only = sorted(universe_codes - breadth_codes)
        kinds = ["turnover_mismatch"]
        if breadth_only or universe_only:
            kinds.append("code_set_gap")
        mismatch_rows.append({
            "trade_date": day,
            "codes_only_in_breadth": breadth_only,
            "codes_only_in_universe": universe_only,
            "codes_intersection_count": len(breadth_codes & universe_codes),
            "mismatch_type": "+".join(kinds),
            "breadth_code_count": len(breadth_codes),
            "provisional_universe_code_count": len(universe_codes),
            "turnover_difference_cny": rec.get("turnover_difference_cny")
        })
        for side, codes in (("breadth_only", breadth_only), ("universe_only", universe_only)):
            for code in codes:
                life = roster.get(code, {})
                ipo = str(life.get("ipoDate") or "").replace("-", "")[:8]
                out_date = str(life.get("outDate") or "").replace("-", "")[:8]
                suspended = any(start <= day < end for start, end in intervals.get(code, []))
                if suspended:
                    label = "suspended"
                elif ipo.isdigit() and day.replace("-", "") < ipo:
                    label = "not_listed_yet"
                elif out_date.isdigit() and day.replace("-", "") >= out_date:
                    label = "delisted"
                else:
                    label = "unknown"
                suspension_rows.append({
                    "trade_date": day, "code": code, "difference_side": side,
                    "explanation_label": label,
                    "label_evidence": ("verified CNINFO suspension/resumption interval" if suspended else
                        "verified IPO/outDate lifecycle date" if label in ("not_listed_yet", "delisted") else
                        "no verified lifecycle/suspension evidence"),
                    "universe_source_status": "provisional_candidate_roster_not_exhaustive"
                })

    jsonl_path = out / "mismatch_1019_sample50.jsonl"
    jsonl_path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in mismatch_rows), encoding="utf-8")
    csv_out = out / "mismatch_1019_sample50.csv"
    with csv_out.open("w", encoding="utf-8-sig", newline="") as f:
        mismatch_fields = list(mismatch_rows[0]) if mismatch_rows else ["trade_date", "codes_only_in_breadth", "codes_only_in_universe", "codes_intersection_count", "mismatch_type", "breadth_code_count", "provisional_universe_code_count", "turnover_difference_cny"]
        writer = csv.DictWriter(f, fieldnames=mismatch_fields)
        writer.writeheader()
        for row in mismatch_rows:
            cooked = dict(row)
            cooked["codes_only_in_breadth"] = json.dumps(cooked["codes_only_in_breadth"], ensure_ascii=False)
            cooked["codes_only_in_universe"] = json.dumps(cooked["codes_only_in_universe"], ensure_ascii=False)
            writer.writerow(cooked)
    (out / "suspension_link_sample50.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in suspension_rows), encoding="utf-8")

    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        current_rows = list(reader)
    bse_manifest = load_json(bse / "bse_probe_manifest.json")
    history_manifest = load_json(bse / "bse_historical_identity_manifest.json")
    field_notes = {"code": "证券代码", "name": "证券简称", "list_date": "来源映射的挂牌/上市日期"}
    universe_note = {
        "schema": "longxing.c2-universe-source-note.v1",
        "source_name": "北京证券交易所官网当前挂牌公司名录",
        "source_url": bse_manifest.get("source_url"),
        "referer": bse_manifest.get("referer"),
        "snapshot_date": bse_manifest.get("snapshot_date"),
        "retrieval_run_id": SOURCE_RUN_ID,
        "source_authenticity_verified": bse_manifest.get("source_authenticity_verified"),
        "pages_expected": bse_manifest.get("pages_expected"),
        "pages_fetched": bse_manifest.get("pages_fetched"),
        "reported_rows": bse_manifest.get("reported_rows"),
        "unique_rows": bse_manifest.get("unique_rows"),
        "includes_delisted": False,
        "is_historical_full_roster": False,
        "file": "bse_securities.csv",
        "file_sha256": digest(csv_path),
        "file_rows": len(current_rows),
        "source_fields": fieldnames,
        "field_dictionary": {name: field_notes.get(name, "源文件字段；未获得官方完整字段字典，保留原字段名") for name in fieldnames},
        "listing_date_field_mapping": bse_manifest.get("listing_date_field_mapping"),
        "historical_candidate_rows": len(identity),
        "historical_candidate_coverage_complete": history_manifest.get("coverage_complete") is True,
        "historical_candidate_manifest": history_manifest,
        "gap": "官方当前名录不含完整退市历史；历史候选名册不是穷尽全集，不能声称完整官方历史证券名册。"
    }
    write_json(out / "universe_source.json", universe_note)

    pit_notes = {"schema": "longxing.c6-source-pit-notes.v1", "sources": [
        {"source": "BSE official per-issuer daily K-line", "url": "https://www.bse.cn/companyEchartsController/getKLine/list/{code}.do",
         "official_publication_time_available": False, "evidence_url_or_field": "source payload has jsrq/trade date only; no explicit publication timestamp",
         "verification": "0 row-matched verified publication timestamps; trade_date is not source_published_at"},
        {"source": "BSE official daily market report", "url": "https://www.bse.cn/marketStatController/dailyReport.do",
         "official_publication_time_available": False, "evidence_url_or_field": "rq/hqcjje and market aggregates; no verified publication timestamp field",
         "verification": "not verified; retrieval known_at/captured_at are not publication time"},
        {"source": "BaoStock daily source", "url": "https://www.baostock.com/",
         "official_publication_time_available": False, "evidence_url_or_field": "trade date only in sampled rows",
         "verification": "0/105 normalized rows have verified official source_public_at"},
        {"source": "Eastmoney limit-pool feeds", "url": "https://quote.eastmoney.com/",
         "official_publication_time_available": False, "evidence_url_or_field": "feed trade date; no row-matched official publication provenance",
         "verification": "source_public_at remains UNKNOWN absent separate official evidence"},
        {"source": "CNINFO official issuer notices", "url": "https://www.cninfo.com.cn/new/hisAnnouncement/query",
         "official_publication_time_available": True, "evidence_url_or_field": "announcementTime + announcementId + static.cninfo PDF URL and payload hash",
         "verification": "some issuer lifecycle/notice rows verified; not a publication timestamp for market K-line rows"}
    ]}
    write_json(out / "source_pit_note.json", pit_notes)
    strict = strict_pit_filter(normalized)
    (out / "strict_pit_eligible.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in strict), encoding="utf-8")
    unknown = []
    for row in normalized:
        if row not in strict:
            unknown.append({
                "primary_key": row.get("primary_key"),
                "trade_date": row.get("trade_date"),
                "source_published_at": "UNKNOWN",
                "source_public_at": "UNKNOWN",
                "known_at": row.get("known_at"),
                "known_at_precision": "microsecond" if "." in str(row.get("known_at") or "") else "second",
                "captured_at": row.get("captured_at"),
                "pit_eligibility": "EXCLUDED_STRICT_PIT"
            })
    (out / "c6_record_pit_status.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in unknown), encoding="utf-8")

    files = {}
    for p in sorted(out.iterdir()):
        if p.is_file() and p.name != "manifest.json":
            if p.suffix == ".csv":
                row_count = max(0, sum(1 for line in p.open(encoding="utf-8-sig")) - 1)
            elif p.suffix == ".jsonl":
                row_count = sum(1 for line in p.open(encoding="utf-8") if line.strip())
            elif p.name == "source_pit_note.json":
                row_count = len(load_json(p).get("sources", []))
            else:
                row_count = 1
            files[p.name] = {"rows": row_count, "bytes": p.stat().st_size, "sha256": digest(p)}
    manifest = {
        "schema": "longxing.c2-c6-evidence-pack.v1",
        "source_run_id": SOURCE_RUN_ID, "source_artifact_id": SOURCE_ARTIFACT_ID,
        "source_artifact_zip_sha256": SOURCE_ARTIFACT_SHA256,
        "total_mismatch_days": len(mismatches), "sampled": len(sample),
        "sample_rule": "optional daily-bar reconciliation sample when such an artifact is supplied; it is not a C2 acceptance requirement",
        "sample_date_start": sample[0]["trade_date"] if sample else None,
        "sample_date_end": sample[-1]["trade_date"] if sample else None,
        "reconciliation_sessions": len(recon),
        "official_report_sessions": recon_manifest.get("sessions_with_official_report"),
        "turnover_exact_match_sessions": recon_manifest.get("turnover_exact_match_sessions"),
        "universe_basis": f"historical BSE issuer lifecycle manifest: coverage_complete={history_manifest.get('coverage_complete')}; rows={len(identity)}; current_roster_rows={len(current_rows)}; verified_delisted_rows={len([r for r in identity if r.get('outDate') and r.get('outDate_verified') is True])}",
        "suspension_link_rows": len(suspension_rows),
        "suspension_labels": dict(Counter(r["explanation_label"] for r in suspension_rows)),
        "normalized_records": len(normalized), "strict_pit_mode": True,
        "strict_pit_eligible_records": len(strict),
        "unknown_records_excluded": len(unknown), "C2": "YES" if (cross_audit.get("C2") or {}).get("pass") is True else "NO", "C6": "YES" if (cross_audit.get("C6") or {}).get("pass") is True else "NO", "contract_pass": cross_audit.get("contract_pass") is True, "cross_audit_sha256": digest(cross_audit_path), "files": files
    }
    write_json(out / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(args.source_root, args.output_dir)

if __name__ == "__main__":
    main()
