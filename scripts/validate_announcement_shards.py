#!/usr/bin/env python3
"""Validate all announcement shards, their date partitions, and immutable payload hashes."""
import argparse
import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

ALLOWED_DAY_STATUSES = {
    "success", "empty_unverified", "failed",
    "restored_from_checkpoint", "restored_empty_unverified",
}

def expected_dates(start, end, shard_index, shard_count):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if last < first:
        raise ValueError("requested_end precedes requested_start")
    result = []
    day = first
    offset = 0
    while day <= last:
        if offset % shard_count == shard_index:
            result.append(day.isoformat())
        day += timedelta(days=1)
        offset += 1
    return result

def safe_child(parent, name):
    if not isinstance(name, str) or not name:
        return None
    candidate = Path(name)
    if candidate.is_absolute() or ".." in candidate.parts:
        return None
    return parent / candidate

def validate(root, expected_shards=20):
    root = Path(root)
    manifests = sorted(root.glob("**/manifest_*.json"))
    issues, found = [], {}
    for path in manifests:
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            issues.append({"file": str(path), "issue": "invalid_manifest", "detail": repr(exc)})
            continue
        idx, count = manifest.get("shard_index"), manifest.get("shard_count")
        if count != expected_shards or not isinstance(idx, int) or not 0 <= idx < expected_shards:
            issues.append({"file": str(path), "issue": "invalid_shard_identity"})
            continue
        if idx in found:
            issues.append({
                "shard": idx,
                "issue": "duplicate_shard_manifests",
                "files": [str(found[idx][0]), str(path)],
            })
        else:
            found[idx] = (path, manifest)

    date_ranges = set()
    queried_total = requested_total = empty_total = 0
    deduplicated_total = 0
    for idx in range(expected_shards):
        if idx not in found:
            issues.append({"shard": idx, "issue": "missing_shard_manifest"})
            continue
        path, manifest = found[idx]
        data = safe_child(path.parent, manifest.get("data_file"))
        if data is None:
            issues.append({"shard": idx, "issue": "unsafe_or_missing_data_path"})
        elif not data.is_file():
            issues.append({"shard": idx, "issue": "missing_data_file"})
        elif hashlib.sha256(data.read_bytes()).hexdigest() != manifest.get("data_sha256"):
            issues.append({"shard": idx, "issue": "data_sha256_mismatch"})

        daily_path = safe_child(path.parent, manifest.get("daily_status_file"))
        daily_rows = None
        if daily_path is None or not daily_path.is_file():
            issues.append({"shard": idx, "issue": "missing_daily_status"})
        else:
            try:
                daily_rows = json.loads(daily_path.read_text(encoding="utf-8"))
                if not isinstance(daily_rows, list):
                    raise ValueError("daily status root must be a list")
            except Exception as exc:
                issues.append({"shard": idx, "issue": "invalid_daily_status", "detail": repr(exc)})
                daily_rows = None

        if daily_rows is not None:
            days = [row.get("date") for row in daily_rows if isinstance(row, dict)]
            if len(days) != len(daily_rows):
                issues.append({"shard": idx, "issue": "daily_status_non_object_row"})
            if len(days) != len(set(days)):
                issues.append({"shard": idx, "issue": "duplicate_daily_dates"})
            invalid = [row for row in daily_rows if not isinstance(row, dict)
                       or row.get("status") not in ALLOWED_DAY_STATUSES
                       or not isinstance(row.get("row_count", 0), int)
                       or row.get("row_count", 0) < 0]
            if invalid:
                issues.append({"shard": idx, "issue": "invalid_daily_status_rows", "count": len(invalid)})
            if len(daily_rows) != manifest.get("queried_calendar_days"):
                issues.append({"shard": idx, "issue": "daily_status_count_mismatch"})
            if not manifest.get("requested_start") or not manifest.get("requested_end"):
                issues.append({"shard": idx, "issue": "missing_requested_date_range"})
            else:
                try:
                    first = date.fromisoformat(manifest["requested_start"])
                    last = date.fromisoformat(manifest["requested_end"])
                    if last < first:
                        raise ValueError("requested_end precedes requested_start")
                    total_days = (last - first).days + 1
                    if manifest.get("requested_calendar_days") != total_days:
                        issues.append({"shard": idx, "issue": "requested_calendar_days_mismatch",
                                       "expected": total_days,
                                       "actual": manifest.get("requested_calendar_days")})
                    expected = expected_dates(manifest["requested_start"], manifest["requested_end"], idx, expected_shards)
                    if sorted(days) != expected:
                        issues.append({"shard": idx, "issue": "daily_dates_do_not_match_shard_partition",
                                       "expected": len(expected), "actual": len(days)})
                except Exception as exc:
                    issues.append({"shard": idx, "issue": "invalid_requested_date_range", "detail": repr(exc)})
            actual_empty = sum(row.get("status") in ("empty_unverified", "restored_empty_unverified")
                               for row in daily_rows if isinstance(row, dict))
            actual_failed = sum(row.get("status") == "failed" for row in daily_rows if isinstance(row, dict))
            actual_success = sum(row.get("status") in ("success", "restored_from_checkpoint")
                                 for row in daily_rows if isinstance(row, dict))
            if actual_empty != manifest.get("empty_unverified_days", actual_empty):
                issues.append({"shard": idx, "issue": "empty_day_count_mismatch"})
            if actual_failed != len(manifest.get("failed_days", [])):
                issues.append({"shard": idx, "issue": "failed_day_count_mismatch"})
            if actual_success != manifest.get("successful_days", actual_success):
                issues.append({"shard": idx, "issue": "successful_day_count_mismatch"})
        if manifest.get("failed_days"):
            issues.append({"shard": idx, "issue": "failed_calendar_dates", "count": len(manifest["failed_days"])})

        if manifest.get("requested_start") and manifest.get("requested_end"):
            date_ranges.add((manifest["requested_start"], manifest["requested_end"]))
        queried_total += manifest.get("queried_calendar_days", 0)
        requested_total = max(requested_total, manifest.get("requested_calendar_days", 0))
        empty_total += manifest.get("empty_unverified_days", 0)
        deduplicated_total += manifest.get("deduplicated_records", 0)

    if len(found) == expected_shards and queried_total != requested_total:
        issues.append({"issue": "shard_partition_total_mismatch",
                       "queried": queried_total, "requested": requested_total})
    if len(date_ranges) > 1:
        issues.append({"issue": "shards_have_different_requested_date_ranges"})
    operational_integrity_passed = not issues
    # Structural/hash integrity is not the same as verified announcement coverage.
    # Empty dates from the provider remain unknown, never evidence of no disclosure.
    provider_query_complete = (
        operational_integrity_passed
        and empty_total == 0
        and queried_total == requested_total
        and len(found) == expected_shards
        and all(
            not manifest.get("failed_days")
            and manifest.get("successful_days") == manifest.get("queried_calendar_days")
            for _, manifest in found.values()
        )
    )
    # The provider adapter is an Eastmoney index. Without independent CNINFO /
    # exchange reconciliation, a successful query cannot prove universe coverage.
    coverage_complete = False
    return {
        "expected_shards": expected_shards,
        "found_shards": len(found),
        "queried_calendar_days": queried_total,
        "requested_calendar_days": requested_total,
        "empty_unverified_days": empty_total,
        "deduplicated_records": deduplicated_total,
        "issues": issues,
        "passed": operational_integrity_passed,
        "operational_integrity_passed": operational_integrity_passed,
        "coverage_complete": coverage_complete,
        "provider_query_complete": provider_query_complete,
        "coverage_status": "source_reconciliation_required" if provider_query_complete else (
            "provider_query_incomplete" if operational_integrity_passed else "integrity_failed"
        ),
        "strict_pit_ready": False,
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--expected-shards", type=int, default=20)
    args = parser.parse_args()
    result = validate(args.root, args.expected_shards)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["passed"] else 1)

if __name__ == "__main__":
    main()
