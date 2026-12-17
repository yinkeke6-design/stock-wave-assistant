#!/usr/bin/env python3
"""Fail-closed validator for pre-event earnings expectation baselines."""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

ALLOWED_BASELINE_TYPES = {"UNKNOWN", "PRIOR_COMPANY_GUIDANCE", "ANALYST_CONSENSUS"}
ALLOWED_SURPRISE = {"BASELINE_UNKNOWN", "COMPARABLE", "NOT_COMPARABLE"}
ALLOWED_TIME_QUALITY = {"DATE_ONLY", "CLOCK_TIME_UNVERIFIED", "CLOCK_TIME_VERIFIED"}
BASELINE_EVIDENCE_FIELDS = (
    "baseline_metric", "baseline_period", "baseline_accounting_basis",
    "baseline_unit", "baseline_source_title", "baseline_source_url",
    "baseline_published_at", "baseline_time_quality",
)
EVENT_EVIDENCE_FIELDS = (
    "event_metric", "event_low", "event_high", "event_unit",
    "event_accounting_basis",
)


def _parse_iso_date(value):
    value = (value or "").strip()
    if not value:
        raise ValueError("empty date")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return date.fromisoformat(value)


def _valid_http_url(value):
    try:
        parsed = urlsplit((value or "").strip())
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except ValueError:
        return False


def _decimal(value):
    try:
        number = Decimal((value or "").strip())
    except (InvalidOperation, AttributeError):
        return None
    return number if number.is_finite() else None


def _validate_range(row, low_key, high_key, line_no, errors, required=False):
    low_text = (row.get(low_key) or "").strip()
    high_text = (row.get(high_key) or "").strip()
    if not low_text and not high_text and not required:
        return
    if not low_text or not high_text:
        errors.append(f"line {line_no}: {low_key}/{high_key} must be supplied together")
        return
    low, high = _decimal(low_text), _decimal(high_text)
    if low is None or high is None:
        errors.append(f"line {line_no}: {low_key}/{high_key} must be finite numeric values")
    elif low > high:
        errors.append(f"line {line_no}: {low_key} cannot exceed {high_key}")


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

        baseline_values = [(row.get(k) or "").strip() for k in
            ("baseline_low", "baseline_high", *BASELINE_EVIDENCE_FIELDS)]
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
            event_date = _parse_iso_date(row.get("published_shanghai"))
            baseline_date = _parse_iso_date(row.get("baseline_published_at"))
            if baseline_date >= event_date:
                errors.append(f"line {line_no}: baseline must be published strictly before event date")
        except ValueError:
            errors.append(f"line {line_no}: invalid ISO event or baseline publication date")

        if not _valid_http_url(row.get("baseline_source_url")):
            errors.append(f"line {line_no}: baseline_source_url must be an absolute HTTP(S) URL")
        if (row.get("baseline_time_quality") or "").strip() not in ALLOWED_TIME_QUALITY:
            errors.append(f"line {line_no}: invalid baseline_time_quality")
        _validate_range(row, "baseline_low", "baseline_high", line_no, errors)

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
            _validate_range(row, "baseline_low", "baseline_high", line_no, errors, required=True)
            _validate_range(row, "event_low", "event_high", line_no, errors, required=True)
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
    print(f"PASS: {len(rows)} rows; unknown baselines remain explicit; source, time and range checks passed")


if __name__ == "__main__":
    main()
