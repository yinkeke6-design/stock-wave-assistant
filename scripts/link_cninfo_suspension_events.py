#!/usr/bin/env python3
"""Link CNINFO primary announcement evidence to AkShare suspension candidates.

This is an evidence linker, not an event-date or PIT inference engine. It preserves
CNINFO's raw publication timestamp and PDF hash, and only links by exact security
code. Missing publication semantics and event dates remain UNKNOWN.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

SUSPEND_TERMS = ("停牌", "暂停交易", "暂停上市", "停牌核查")
RESUME_TERMS = ("复牌", "恢复交易", "恢复上市")
EXIT_TERMS = ("终止上市", "摘牌", "退市")


def read_jsonl(path: Path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def classify_title(title):
    title = str(title or "")
    found = []
    if any(term in title for term in EXIT_TERMS):
        found.append("delisting_or_exit_announcement")
    if any(term in title for term in SUSPEND_TERMS):
        found.append("suspension_announcement_candidate")
    if any(term in title for term in RESUME_TERMS):
        found.append("resumption_announcement_candidate")
    return found


def code(value):
    value = str(value or "").strip()
    digits = "".join(ch for ch in value if ch.isdigit())
    return digits[-6:].zfill(6) if digits else None


def link_evidence(akshare_path: Path, cninfo_manifest_path: Path, output_dir: Path):
    ak_rows = read_jsonl(akshare_path)
    manifest = json.loads(cninfo_manifest_path.read_text(encoding="utf-8"))
    cninfo_records = manifest.get("records", [])
    by_code = {}
    for row in ak_rows:
        source = row.get("source_record", row)
        security = code(source.get("证券代码") or source.get("代码") or source.get("股票代码") or row.get("security_code"))
        if security:
            by_code.setdefault(security, []).append(row)

    linked, announcement_only = [], []
    for record in cninfo_records:
        kinds = classify_title(record.get("title"))
        if not kinds:
            continue
        security = code(record.get("secCode"))
        if not security:
            announcement_only.append({**record, "security_code": None, "candidate_types": kinds,
                                      "link_status": "announcement_only_missing_security_code"})
            continue
        matches = by_code.get(security, [])
        base = {
            "dataset_id": "historical_suspension_resumption",
            "security_code": security,
            "candidate_types": kinds,
            "event_date": "UNKNOWN",
            "event_date_basis": None,
            "source": "CNINFO",
            "announcement_id": record.get("announcementId"),
            "announcement_title": record.get("title"),
            "publish_time_raw": record.get("publish_time_raw"),
            "first_public_at": None,
            "known_at": None,
            "time_semantics_verified": False,
            "pdf_path": record.get("pdf_path"),
            "pdf_sha256": record.get("sha256"),
            "captured_at": record.get("captured_at"),
        }
        if matches:
            for candidate in matches:
                source = candidate.get("source_record", candidate)
                event_date = candidate.get("event_date", "UNKNOWN")
                linked.append({
                    **base,
                    "event_date": event_date or "UNKNOWN",
                    "event_date_basis": candidate.get("event_date_basis"),
                    "akshare_row_sha256": candidate.get("row_sha256") or candidate.get("source_record_sha256"),
                    "akshare_query_dates": candidate.get("query_dates") or [candidate.get("query_date")],
                    "link_status": "exact_security_code_candidate_link",
                    "akshare_source": "AkShare.stock_tfp_em",
                })
        else:
            linked.append({**base, "link_status": "cninfo_announcement_without_akshare_match"})

    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / "cninfo_linked_event_candidates.jsonl"
    tmp = out.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in linked + announcement_only),
                   encoding="utf-8")
    tmp.replace(out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    summary = {
        "contract_version": "CONTRACT-v2",
        "dataset_id": "historical_suspension_resumption",
        "primary_announcement_source": "CNINFO",
        "supplementary_candidate_source": "AkShare.stock_tfp_em",
        "records": len(linked) + len(announcement_only),
        "linked_to_akshare": sum(x.get("link_status") == "exact_security_code_candidate_link" for x in linked),
        "announcement_only": sum(x.get("link_status") != "exact_security_code_candidate_link" for x in linked) + len(announcement_only),
        "event_date_unknown": sum(x.get("event_date") == "UNKNOWN" for x in linked + announcement_only),
        "strict_pit_ready": False,
        "source_public_at": "UNKNOWN",
        "known_at": "UNKNOWN",
        "timestamp_policy": "CNINFO publish_time_raw is preserved but not promoted to first_public_at or known_at; captured_at is collection time only.",
        "link_policy": "exact six-digit security-code match only; title keywords create candidates, not verified event classifications.",
        "coverage_complete": False,
        "coverage_policy": "inherits CNINFO manifest coverage; linking does not upgrade historical completeness",
        "source_manifest_coverage_complete": bool(manifest.get("coverage_complete", False)),
        "output_file": out.name,
        "output_sha256": digest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    summary_path = output_dir / "link_manifest.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--akshare", required=True, type=Path)
    p.add_argument("--cninfo-manifest", required=True, type=Path)
    p.add_argument("--output-dir", required=True, type=Path)
    a = p.parse_args()
    result = link_evidence(a.akshare, a.cninfo_manifest, a.output_dir)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
