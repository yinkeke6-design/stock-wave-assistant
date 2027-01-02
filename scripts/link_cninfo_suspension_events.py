#!/usr/bin/env python3
"""Attach CNINFO announcement evidence to issuer-level suspension candidates.

A six-digit issuer-code match is NOT proof that an announcement describes a
particular AkShare event. This linker therefore labels associations as issuer-
related context only. Event dates and PIT timestamps are never inferred.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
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


def normalize_code(value):
    """Accept explicit six-digit codes, optionally with known exchange prefix/suffix."""
    raw = str(value or "").strip().upper()
    patterns = (
        r"^(\d{6})$", r"^(\d{6})\.(?:SH|SZ|BJ)$",
        r"^(?:SH|SZ|BJ)(\d{6})$",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, raw)
        if match:
            return match.group(1)
    return None


def link_evidence(akshare_path: Path, cninfo_manifest_path: Path, output_dir: Path):
    ak_rows = read_jsonl(akshare_path)
    manifest = json.loads(cninfo_manifest_path.read_text(encoding="utf-8"))
    by_code = {}
    for row in ak_rows:
        source = row.get("source_record", row)
        security = normalize_code(
            source.get("证券代码") or source.get("代码") or source.get("股票代码")
            or row.get("security_code")
        )
        if security:
            by_code.setdefault(security, []).append(row)

    output_rows = []
    for record in manifest.get("records", []):
        kinds = classify_title(record.get("title"))
        if not kinds:
            continue
        security = normalize_code(record.get("secCode"))
        if not security:
            output_rows.append({
                "dataset_id": "historical_suspension_resumption",
                "security_code": None,
                "candidate_types": kinds,
                "announcement_id": record.get("announcementId"),
                "announcement_title": record.get("title"),
                "link_status": "announcement_only_invalid_or_missing_security_code",
                "event_date": "UNKNOWN",
                "first_public_at": None,
                "known_at": None,
                "time_semantics_verified": False,
                "publish_time_raw": record.get("publish_time_raw"),
                "pdf_path": record.get("pdf_path"),
                "pdf_sha256": record.get("sha256"),
                "captured_at": record.get("captured_at"),
            })
            continue

        candidates = by_code.get(security, [])
        candidate_dates = sorted({
            str(row.get("event_date")) for row in candidates
            if row.get("event_date") not in (None, "", "UNKNOWN")
        })
        output_rows.append({
            "dataset_id": "historical_suspension_resumption",
            "security_code": security,
            "candidate_types": kinds,
            "announcement_id": record.get("announcementId"),
            "announcement_title": record.get("title"),
            "publish_time_raw": record.get("publish_time_raw"),
            "first_public_at": None,
            "known_at": None,
            "time_semantics_verified": False,
            "event_date": "UNKNOWN",
            "event_date_basis": None,
            "akshare_candidate_count": len(candidates),
            "akshare_candidate_event_dates": candidate_dates,
            "akshare_candidate_row_hashes": sorted({
                str(row.get("row_sha256")) for row in candidates if row.get("row_sha256")
            }),
            "link_status": (
                "issuer_code_related_context_only_not_event_match"
                if candidates else "issuer_code_only_no_akshare_candidate"
            ),
            "pdf_path": record.get("pdf_path"),
            "pdf_sha256": record.get("sha256"),
            "captured_at": record.get("captured_at"),
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / "cninfo_issuer_related_event_evidence.jsonl"
    tmp = out.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in output_rows),
                   encoding="utf-8")
    tmp.replace(out)
    output_hash = hashlib.sha256(out.read_bytes()).hexdigest()
    summary = {
        "contract_version": "CONTRACT-v2",
        "dataset_id": "historical_suspension_resumption",
        "primary_announcement_source": "CNINFO",
        "supplementary_candidate_source": "AkShare.stock_tfp_em",
        "records": len(output_rows),
        "issuer_context_only": sum(
            x.get("link_status") == "issuer_code_related_context_only_not_event_match"
            for x in output_rows
        ),
        "no_candidate_for_issuer": sum(
            x.get("link_status") == "issuer_code_only_no_akshare_candidate"
            for x in output_rows
        ),
        "event_date_unknown": sum(x.get("event_date") == "UNKNOWN" for x in output_rows),
        "strict_pit_ready": False,
        "source_public_at": "UNKNOWN",
        "known_at": "UNKNOWN",
        "timestamp_policy": "CNINFO publish_time_raw is preserved but not promoted to first_public_at or known_at; captured_at is collection time only.",
        "link_policy": "exact validated six-digit issuer code only; association is issuer-level context, never proof of a specific event match.",
        "coverage_complete": False,
        "source_manifest_coverage_complete": bool(manifest.get("coverage_complete", False)),
        "output_file": out.name,
        "output_sha256": output_hash,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (output_dir / "link_manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--akshare", required=True, type=Path)
    p.add_argument("--cninfo-manifest", required=True, type=Path)
    p.add_argument("--output-dir", required=True, type=Path)
    a = p.parse_args()
    print(json.dumps(link_evidence(a.akshare, a.cninfo_manifest, a.output_dir), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
