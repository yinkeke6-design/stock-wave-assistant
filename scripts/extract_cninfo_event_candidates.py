#!/usr/bin/env python3
"""Extract conservative, quote-backed event-date candidates from CNINFO PDFs."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
from pathlib import Path
from datetime import date
from pypdf import PdfReader

DATE_RE = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|(?<!\d)(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
EVENT_TERMS = {
    "suspension": ("停牌", "暂停交易", "暂停上市"),
    "resumption": ("复牌", "恢复交易", "恢复上市"),
    "delisting": ("终止上市", "摘牌", "退市"),
}


def normalize_date_match(match):
    if match.group(1):
        year, month, day = match.group(1), match.group(2), match.group(3)
    else:
        year, month, day = match.group(4), match.group(5), match.group(6)
    try:
        # Reject impossible calendar dates instead of emitting malformed evidence.
        return date(int(year), int(month), int(day)).isoformat()
    except (TypeError, ValueError):
        return None


def extract_candidates(text, context_chars=70, max_term_distance=15):
    candidates = []
    text = text or ""
    for match in DATE_RE.finditer(text):
        event_date = normalize_date_match(match)
        if not event_date:
            continue
        lo = max(0, match.start() - context_chars)
        hi = min(len(text), match.end() + context_chars)
        quote = re.sub(r"\\s+", " ", text[lo:hi]).strip()

        # Associate the date only with the nearest event term immediately before
        # a labelled date or after an effective-date phrase. A wide paragraph
        # window would incorrectly tag nearby court/report dates.
        nearby = []
        before = text[max(0, match.start() - max_term_distance):match.start()]
        after = text[match.end():min(len(text), match.end() + max_term_distance)]
        # Never carry an event term across a sentence boundary: a nearby
        # court/restructuring date must not inherit the previous stock-event
        # phrase merely because both occur in one paragraph.
        before = re.split(r"[。！？；;\\n]", before)[-1]
        after = re.split(r"[。！？；;\\n]", after)[0]
        for event_type, terms in EVENT_TERMS.items():
            for term in terms:
                pos = before.rfind(term)
                if pos >= 0:
                    distance = len(before) - (pos + len(term))
                    nearby.append((distance, event_type))
                pos = after.find(term)
                if pos >= 0:
                    nearby.append((pos, event_type))
        if not nearby:
            continue
        nearest_distance = min(item[0] for item in nearby)
        if nearest_distance > max_term_distance:
            continue
        nearest_types = sorted({kind for distance, kind in nearby if distance == nearest_distance})
        for event_type in nearest_types:
            candidates.append({
                "event_date": event_date,
                "event_type": event_type,
                "evidence_quote": quote,
                "extraction_method": "pypdf_text_nearest_event_term_date",
                "event_date_verified": False,
            })
    unique = {}
    for item in candidates:
        key = (item["event_date"], item["event_type"], item["evidence_quote"])
        unique[key] = item
    return list(unique.values())

def extract_manifest(manifest_path: Path, pdf_root: Path, output_path: Path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    output = []
    for record in manifest.get("records", []):
        pdf_path = pdf_root / record["pdf_path"]
        raw = pdf_path.read_bytes()
        actual_hash = hashlib.sha256(raw).hexdigest()
        if actual_hash != record.get("sha256"):
            raise ValueError(f"PDF SHA256 mismatch: {pdf_path}")
        try:
            reader = PdfReader(str(pdf_path))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            status = "text_extracted" if text.strip() else "empty_or_scanned"
            candidates = extract_candidates(text)
        except Exception as exc:
            text, candidates, status = "", [], f"extraction_error:{type(exc).__name__}"
        dates = sorted({x["event_date"] for x in candidates})
        event_types = sorted({x["event_type"] for x in candidates})
        output.append({
            "dataset_id": "historical_suspension_resumption",
            "source": "CNINFO",
            "announcement_id": record.get("announcementId"),
            "security_code": record.get("secCode"),
            "announcement_title": record.get("title"),
            "publish_time_raw": record.get("publish_time_raw"),
            "first_public_at": None,
            "known_at": None,
            "time_semantics_verified": False,
            "pdf_path": record["pdf_path"],
            "pdf_sha256": actual_hash,
            "pdf_text_status": status,
            "event_date": dates[0] if len(dates) == 1 else "UNKNOWN",
            "event_date_candidates": candidates,
            "event_type_candidates": event_types,
            "event_date_verified": False,
            "captured_at": record.get("captured_at"),
        })
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in output) or "", encoding="utf-8")
    tmp.replace(output_path)
    summary = {
        "records": len(output),
        "records_with_text": sum(x["pdf_text_status"] == "text_extracted" for x in output),
        "records_with_event_date_candidates": sum(bool(x["event_date_candidates"]) for x in output),
        "strict_pit_ready": False,
        "event_dates_verified": False,
        "output_file": output_path.name,
        "output_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
    }
    summary_path = output_path.with_suffix(".manifest.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cninfo-manifest", required=True, type=Path)
    p.add_argument("--pdf-root", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    print(json.dumps(extract_manifest(a.cninfo_manifest, a.pdf_root, a.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
