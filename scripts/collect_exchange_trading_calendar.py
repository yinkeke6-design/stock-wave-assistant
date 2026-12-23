#!/usr/bin/env python3
"""Acquire the BaoStock mainland China trading calendar as a raw auditable artifact.

The result is a provider calendar snapshot, not proof that every exchange-specific
historical session has been reconciled. Preserve the provider's raw fields.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import baostock as bs


def read_result(rs):
    if getattr(rs, "error_code", None) != "0":
        raise RuntimeError(f"BaoStock {getattr(rs, 'error_code', '?')}: {getattr(rs, 'error_msg', '')}")
    fields = list(rs.fields)
    rows = []
    while rs.next():
        rows.append(list(rs.get_row_data()))
    return fields, rows


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(start: str, end: str, output: Path, client=bs):
    start_day = date.fromisoformat(start)
    end_day = date.fromisoformat(end)
    if start_day > end_day:
        raise ValueError("start must be <= end")
    started = datetime.now(timezone.utc).isoformat()
    login = client.login()
    if login.error_code != "0":
        raise RuntimeError(f"BaoStock login failed: {login.error_code} {login.error_msg}")
    try:
        fields, raw_rows = read_result(client.query_trade_dates(
            start_date=start_day.isoformat(), end_date=end_day.isoformat()
        ))
    finally:
        client.logout()

    records = [dict(zip(fields, row)) for row in raw_rows]
    dates = [r.get("calendar_date") for r in records]
    expected_days = (end_day - start_day).days + 1
    # Validate row integrity before range cardinality so duplicate/invalid rows
    # are reported accurately instead of being masked as a generic missing-day error.
    try:
        for value in dates:
            date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"invalid calendar_date value: {value!r}") from exc
    if len(dates) != len(set(dates)):
        raise RuntimeError("duplicate calendar_date rows")
    if dates != sorted(dates):
        raise RuntimeError("provider calendar rows are not sorted")
    invalid = [r for r in records if r.get("is_trading_day") not in {"0", "1"}]
    if invalid:
        raise RuntimeError(f"invalid is_trading_day values: {len(invalid)}")
    outside = [d for d in dates if not d or not (start_day.isoformat() <= d <= end_day.isoformat())]
    if outside:
        raise RuntimeError(f"calendar contains dates outside requested range: {outside[:5]}")
    if len(records) != expected_days:
        raise RuntimeError(f"incomplete calendar range: expected {expected_days} dates, received {len(records)}")

    output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "dataset_id": "exchange_trading_calendar",
        "source": "BaoStock query_trade_dates",
        "source_provider": "BaoStock",
        "requested_start": start_day.isoformat(),
        "requested_end": end_day.isoformat(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "collection_started_at": started,
        "provider_fields": fields,
        "row_count": len(records),
        "expected_calendar_days": expected_days,
        "records_sha256": hashlib.sha256(json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "trading_day_count": sum(r["is_trading_day"] == "1" for r in records),
        "non_trading_day_count": sum(r["is_trading_day"] == "0" for r in records),
        "records": records,
        "status": "acquired_unverified",
        "exchange_specific_reconciliation": "not_performed",
        "limitations": [
            "BaoStock calendar is stored as returned; SSE, SZSE and BSE calendars have not been independently compared.",
            "Historical emergency closures and exchange-specific session differences require official exchange-source reconciliation.",
            "This calendar alone does not identify per-security suspension or resumption."
        ]
    }
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    artifact_manifest = {
        "dataset_id": payload["dataset_id"],
        "file": output.name,
        "sha256": sha256(output),
        "records_sha256": payload["records_sha256"],
        "row_count": payload["row_count"],
        "requested_start": payload["requested_start"],
        "requested_end": payload["requested_end"],
        "captured_at": payload["captured_at"],
        "status": payload["status"],
    }
    manifest_path = output.with_name("trading-calendar-manifest.json")
    manifest_path.write_text(json.dumps(artifact_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "dataset_id": payload["dataset_id"],
        "requested_start": payload["requested_start"],
        "requested_end": payload["requested_end"],
        "row_count": payload["row_count"],
        "trading_day_count": payload["trading_day_count"],
        "non_trading_day_count": payload["non_trading_day_count"],
        "sha256": sha256(output),
        "records_sha256": payload["records_sha256"],
        "manifest": str(manifest_path),
        "output": str(output),
        "status": payload["status"]
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="1990-12-19")
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--output", default="artifacts/trading-calendar/trading-calendar.json")
    args = parser.parse_args()
    print(json.dumps(collect(args.start, args.end, Path(args.output)), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
