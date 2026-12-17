#!/usr/bin/env python3
"""Fail-closed validator for pre-event earnings expectation baselines."""
from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path

ALLOWED_BASELINE_TYPES = {"UNKNOWN", "PRIOR_COMPANY_GUIDANCE", "ANALYST_CONSENSUS"}
ALLOWED_SURPRISE = {"BASELINE_UNKNOWN", "COMPARABLE", "NOT_COMPARABLE"}
BASELINE_EVIDENCE_FIELDS = (
    "baseline_metric", "baseline_period", "baseline_accounting_basis",
    "baseline_unit", "baseline_source_title", "baseline_source_url",
    "baseline_published_at", "baseline_time_quality",
)
EVENT_EVIDENCE_FIELDS = (
    "event_metric", "event_low", "event_high", "event_unit",
    "event_accounting_basis",
)


def validate_rows(rows):
    errors = []
    seen = set()
    for line_no, row in enumerate(rows, start=2):
        code = (row.get("code") or "").strip()
        announcement_id = (row.get("announcement_id") or "").strip()
        event_key = (code, announcement_id)
        if not code or not announcement_id:
            errors.append(f"line {line_no}: missing security code or announcement ID")
        if event_key in seen:
            errors.append(f"line {line_no}: duplicate event key {event_key}")
        seen.add(event_key)

        baseline_type = (row.get("baseline_type") or "UNKNOWN").strip()
        surprise = (row.get("expectation_surprise_status") or "BASELINE_UNKNOWN").strip()
        if baseline_type not in ALLOWED_BASELINE_TYPES:
            errors.append(f"line {line_no}: invalid baseline_type {baseline_type}")
            continue
        if surprise not in ALLOWED_SURPRISE:
            errors.append(f"line {line_no}: invalid expectation_surprise_status {surprise}")
            continue

        baseline_values = [ (row.get(k) or "").strip() for k in
            ("baseline_low", "baseline_high", *BASELINE_EVIDENCE_FIELDS) ]
        if baseline_type == "UNKNOWN":
            if surprise != "BASELINE_UNKNOWN":
                errors.append(f"line {line_no}: UNKNOWN baseline must remain BASELINE_UNKNOWN")
            if any(baseline_values):
                errors.append(f"line {line_no}: UNKNOWN baseline contains fabricated/populated evidence")
            continue

        missing = [k for k in BASELINE_EVIDENCE_FIELDS if not (row.get(k) or "").strip()]
        if missing:
            errors.append(f"line {line_no}: verified baseline missing fields: {', '.join(missing)}")
            continue
        if surprise == "BASELINE_UNKNOWN":
            errors.append(f"line {line_no}: verified baseline cannot be marked BASELINE_UNKNOWN")

        try:
            event_date = date.fromisoformat((row.get("published_shanghai") or "")[:10])
            baseline_date = date.fromisoformat((row.get("baseline_published_at") or "")[:10])
            if baseline_date >= event_date:
                errors.append(f"line {line_no}: baseline must be published strictly before event date")
        except ValueError:
            errors.append(f"line {line_no}: invalid event or baseline publication date")

        if surprise == "COMPARABLE":
            missing_event = [k for k in EVENT_EVIDENCE_FIELDS if not (row.get(k) or "").strip()]
            if missing_event:
                errors.append(f"line {line_no}: COMPARABLE event missing fields: {', '.join(missing_event)}")
            pairs = (
                ("baseline_metric", "event_metric"),
                ("baseline_period", "fiscal_period"),
                ("baseline_accounting_basis", "event_accounting_basis"),
                ("baseline_unit", "event_unit"),
            )
            for left, right in pairs:
                if (row.get(left) or "").strip() != (row.get(right) or "").strip():
                    errors.append(f"line {line_no}: COMPARABLE mismatch: {left} != {right}")
            if not (row.get("baseline_low") or "").strip() or not (row.get("baseline_high") or "").strip():
                errors.append(f"line {line_no}: COMPARABLE baseline range must preserve low and high")
        elif surprise == "NOT_COMPARABLE" and not (row.get("notes") or "").strip():
            errors.append(f"line {line_no}: NOT_COMPARABLE requires a reason in notes")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path", nargs="?", default="data/research/earnings_expectation_baseline_review_template.csv")
    args = parser.parse_args()
    path = Path(args.csv_path)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    errors = validate_rows(rows)
    if errors:
        for error in errors:
            print(error)
        raise SystemExit(f"BLOCKED: {len(errors)} expectation-baseline validation error(s)")
    print(f"PASS: {len(rows)} rows; unknown baselines remain explicit; no post-event baseline accepted")


if __name__ == "__main__":
    main()
