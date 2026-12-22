#!/usr/bin/env python3
"""Audit point-in-time security lifecycle records without guessing identity.

Accepted input: JSON array or JSONL. This validator deliberately does not
resolve issuers from ticker codes; it only checks evidence and temporal safety.
"""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path

REQUIRED = ("security_observation_id", "security_key", "source_id",
            "source_record_id", "captured_at", "known_at",
            "effective_from", "identity_resolution_status")

def parse_time(value):
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None

def load_rows(path):
    raw = Path(path).read_text(encoding="utf-8")
    if not raw.strip():
        return []
    if raw.lstrip().startswith("["):
        value = json.loads(raw)
        if not isinstance(value, list):
            raise ValueError("JSON root must be an array")
        return value
    return [json.loads(line) for line in raw.splitlines() if line.strip()]

def audit(rows):
    issues = []
    seen = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            issues.append({"row": index, "code": "not_object"})
            continue
        for field in REQUIRED:
            if row.get(field) in (None, ""):
                issues.append({"row": index, "code": "missing_required", "field": field})
        oid = row.get("security_observation_id")
        if oid and oid in seen:
            issues.append({"row": index, "code": "duplicate_observation_id", "value": oid})
        if oid:
            seen.add(oid)
        for field in ("captured_at", "known_at", "effective_from", "effective_to",
                      "first_public_at", "event_time"):
            if row.get(field) not in (None, "") and parse_time(row[field]) is None:
                issues.append({"row": index, "code": "invalid_timestamp", "field": field})
        known, captured = parse_time(row.get("known_at")), parse_time(row.get("captured_at"))
        if known and captured and known > captured:
            issues.append({"row": index, "code": "known_after_capture"})
        start, end = parse_time(row.get("effective_from")), parse_time(row.get("effective_to"))
        if start and end and start > end:
            issues.append({"row": index, "code": "invalid_effective_interval"})
        status = row.get("identity_resolution_status")
        if status == "unresolved_observation_only" and (row.get("security_id") or row.get("issuer_id")):
            issues.append({"row": index, "code": "unresolved_identity_has_permanent_id"})
        if status == "resolved" and not (row.get("security_id") and row.get("issuer_id")):
            issues.append({"row": index, "code": "resolved_identity_missing_ids"})
        if status == "resolved" and not row.get("identity_evidence_id"):
            issues.append({"row": index, "code": "resolved_identity_without_evidence"})
        public = parse_time(row.get("first_public_at"))
        if public and known and public > known:
            issues.append({"row": index, "code": "known_before_publication"})
    # Sweep intervals in start-time order. A heap expires intervals whose
    # end is strictly before the next start; only genuinely overlapping
    # active intervals are compared. Missing starts remain conservative:
    # they overlap every interval because the boundary is unknown.
    import heapq

    def audit_group(group, field, code, key):
        known = []
        unknown = []
        for row_index, row in group:
            start = parse_time(row.get("effective_from"))
            end = parse_time(row.get("effective_to"))
            if start is None:
                unknown.append((row_index, row))
            else:
                known.append((start, end, row_index, row))
        # Unknown intervals conservatively conflict with every different issuer.
        for row_index, row in unknown:
            for other_index, other in group:
                if row_index != other_index and row.get("issuer_id") != other.get("issuer_id"):
                    issues.append({"row": row_index + 1, "code": code,
                                   "value": key, "other_row": other_index + 1})
        known.sort(key=lambda item: item[0])
        heap = []
        active = {}
        serial = 0
        for start, end, row_index, row in known:
            while heap and heap[0][0] < start:
                _, old_serial = heapq.heappop(heap)
                active.pop(old_serial, None)
            for other_index, other in active.values():
                if row.get("issuer_id") != other.get("issuer_id"):
                    issues.append({"row": row_index + 1, "code": code,
                                   "value": key, "other_row": other_index + 1})
            active[serial] = (row_index, row)
            heapq.heappush(heap, (end if end is not None else datetime.max.replace(tzinfo=timezone.utc), serial))
            serial += 1

    for field, code in (("security_key", "security_key_overlapping_issuer_assignments"),
                        ("security_id", "security_id_overlapping_issuer_assignments")):
        groups = {}
        for i, row in enumerate(rows):
            if isinstance(row, dict) and row.get(field) and row.get("identity_resolution_status") == "resolved" and row.get("issuer_id"):
                groups.setdefault(row[field], []).append((i, row))
        for key, group in groups.items():
            audit_group(group, field, code, key)
    return {"rows": len(rows), "issues": issues, "passed": not issues,
            "strict_pit_ready": False,
            "note": "Structural audit only; passing does not establish source completeness or PIT truth."}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("--output")
    args = parser.parse_args()
    result = audit(load_rows(args.input))
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    raise SystemExit(0 if result["passed"] else 1)

if __name__ == "__main__":
    main()
