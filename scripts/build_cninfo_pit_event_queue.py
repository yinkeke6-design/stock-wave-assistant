#!/usr/bin/env python3
"""Build a conservative CNINFO event queue from complete, provenance-bearing calendars.

Calendar CSV schema: exchange,calendar_date,is_trading_day,source,source_url.
Every calendar date in each exchange's declared [min,max] range must be present;
missing dates and duplicate dates fail closed. Only rows flagged 1 are sessions.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from scripts.cninfo_pit_sessions import first_eligible_session


def exchange_for_code(code: str) -> str:
    value = str(code or "").strip()
    if len(value) != 6 or not value.isdigit():
        raise ValueError(f"invalid six-digit security code: {code!r}")
    if value.startswith(("600", "601", "603", "605", "688", "689")):
        return "SSE"
    if value.startswith(("000", "001", "002", "003", "300", "301")):
        return "SZSE"
    raise ValueError(f"unsupported exchange mapping for security code: {value}")


def _calendar_provenance(path: str | Path) -> tuple[str, str]:
    """Return the single declared calendar source and URL; never infer authority."""
    pairs = set()
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            pairs.add(((row.get("source") or "").strip(), (row.get("source_url") or "").strip()))
    if len(pairs) != 1:
        raise ValueError("calendar must have exactly one consistent source and source_url")
    source, source_url = next(iter(pairs))
    parsed = urlsplit(source_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("calendar source_url must be an absolute HTTP(S) URL")
    return source, source_url


def load_calendar(path: str | Path) -> dict[str, list[str]]:
    records: dict[str, dict[str, int]] = {"SSE": {}, "SZSE": {}}
    sources: dict[str, set[tuple[str, str]]] = {"SSE": set(), "SZSE": set()}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"exchange", "calendar_date", "is_trading_day", "source", "source_url"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"calendar CSV must contain columns: {sorted(required)}")
        for row in reader:
            exchange = (row.get("exchange") or "").strip().upper()
            if exchange not in records:
                raise ValueError(f"unsupported exchange in calendar: {exchange!r}")
            day = date.fromisoformat((row.get("calendar_date") or "").strip()).isoformat()
            flag_text = (row.get("is_trading_day") or "").strip()
            if flag_text not in {"0", "1"}:
                raise ValueError(f"is_trading_day must be 0 or 1: {flag_text!r}")
            if day in records[exchange]:
                raise ValueError(f"duplicate calendar date for {exchange}: {day}")
            source = (row.get("source") or "").strip()
            source_url = (row.get("source_url") or "").strip()
            parsed_url = urlsplit(source_url)
            if not source or parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                raise ValueError("every calendar row must retain provenance: source and an absolute HTTP(S) source_url")
            records[exchange][day] = int(flag_text)
            sources[exchange].add((source, source_url))

    calendars: dict[str, list[str]] = {}
    for exchange, by_date in records.items():
        if not by_date:
            raise ValueError(f"calendar has no rows for {exchange}")
        ordered = sorted(by_date)
        start, end = date.fromisoformat(ordered[0]), date.fromisoformat(ordered[-1])
        expected = (end - start).days + 1
        if len(by_date) != expected:
            missing = []
            cursor = start
            while cursor <= end:
                if cursor.isoformat() not in by_date:
                    missing.append(cursor.isoformat())
                cursor += timedelta(days=1)
            raise ValueError(f"incomplete {exchange} calendar: {len(by_date)}/{expected} dates; missing={missing[:8]}")
        if len(sources[exchange]) != 1:
            raise ValueError(f"mixed provenance within {exchange} calendar; split sources before use")
        calendars[exchange] = [day for day in ordered if by_date[day] == 1]
        if not calendars[exchange]:
            raise ValueError(f"calendar has no trading sessions for {exchange}")
    return calendars


def build_queue(annotation_csv: str | Path, calendar_csv: str | Path, output_csv: str | Path) -> dict:
    calendars = load_calendar(calendar_csv)
    calendar_source, calendar_source_url = _calendar_provenance(calendar_csv)
    with open(annotation_csv, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fields = list(reader.fieldnames or [])
    if not fields:
        raise ValueError("annotation CSV is empty or has no header")
    output_fields = fields + ["exchange", "earliest_eligible_session", "pit_mapping_status", "pit_mapping_note",
                              "pit_calendar_source", "pit_calendar_source_url"]
    mapped = blocked = 0
    output_rows = []
    for row in rows:
        item = dict(row)
        try:
            exchange = exchange_for_code(row.get("code", ""))
            quality = (row.get("time_quality") or "").strip()
            published = (row.get("published_shanghai") or "")[:10]
            if not published:
                raise ValueError("missing published_shanghai date")
            eligible = first_eligible_session(published, quality, calendars[exchange])
            item.update(exchange=exchange, earliest_eligible_session=eligible,
                        pit_mapping_status="MAPPED_CONSERVATIVE_NEXT_SESSION",
                        pit_mapping_note="DATE_ONLY/CLOCK_TIME_UNVERIFIED; next supplied session; same-day disabled",
                        pit_calendar_source=calendar_source, pit_calendar_source_url=calendar_source_url)
            mapped += 1
        except (ValueError, TypeError) as exc:
            item.update(exchange="", earliest_eligible_session="", pit_mapping_status="BLOCKED",
                        pit_mapping_note=str(exc), pit_calendar_source=calendar_source,
                        pit_calendar_source_url=calendar_source_url)
            blocked += 1
        output_rows.append(item)
    target = Path(output_csv)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fields)
        writer.writeheader()
        writer.writerows(output_rows)
    summary = {"status": "PIT_QUEUE_MAPPED_WITH_EXPLICIT_BLOCKS" if blocked else "PIT_QUEUE_MAPPED",
               "rows": len(rows), "mapped": mapped, "blocked": blocked,
               "same_day_eligibility": False, "calendar_sessions": {k: len(v) for k, v in calendars.items()},
               "output": str(target)}
    print(summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--calendar", required=True)
    parser.add_argument("--output", default="output/CNINFO-PIT-EVENT-QUEUE.csv")
    args = parser.parse_args()
    build_queue(args.annotations, args.calendar, args.output)


if __name__ == "__main__":
    main()
