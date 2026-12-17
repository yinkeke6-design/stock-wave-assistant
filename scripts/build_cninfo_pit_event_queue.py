#!/usr/bin/env python3
"""Build a conservative CNINFO event queue with PIT-eligible exchange sessions.

Requires a caller-supplied, provenance-bearing SSE/SZSE trading calendar.
No weekend/holiday inference and no same-day eligibility are permitted.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path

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


def load_calendar(path: str | Path) -> dict[str, list[str]]:
    calendars: dict[str, list[str]] = {"SSE": [], "SZSE": []}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"exchange", "session_date", "source", "source_url"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"calendar CSV must contain columns: {sorted(required)}")
        for row in reader:
            exchange = (row.get("exchange") or "").strip().upper()
            if exchange not in calendars:
                raise ValueError(f"unsupported exchange in calendar: {exchange!r}")
            session = date.fromisoformat((row.get("session_date") or "").strip()).isoformat()
            if not (row.get("source") or "").strip() or not (row.get("source_url") or "").strip():
                raise ValueError("every calendar row must retain source and source_url provenance")
            calendars[exchange].append(session)
    for exchange in calendars:
        calendars[exchange] = sorted(set(calendars[exchange]))
        if not calendars[exchange]:
            raise ValueError(f"calendar has no sessions for {exchange}")
    return calendars


def build_queue(annotation_csv: str | Path, calendar_csv: str | Path, output_csv: str | Path) -> dict:
    calendars = load_calendar(calendar_csv)
    with open(annotation_csv, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fields = list(reader.fieldnames or [])
    if not fields:
        raise ValueError("annotation CSV is empty or has no header")
    output_fields = fields + ["exchange", "earliest_eligible_session", "pit_mapping_status", "pit_mapping_note"]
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
                        pit_mapping_note="DATE_ONLY/CLOCK_TIME_UNVERIFIED; official supplied calendar; same-day disabled")
            mapped += 1
        except (ValueError, TypeError) as exc:
            item.update(exchange="", earliest_eligible_session="", pit_mapping_status="BLOCKED",
                        pit_mapping_note=str(exc))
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
               "same_day_eligibility": False, "calendar_rows": {k: len(v) for k, v in calendars.items()},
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
