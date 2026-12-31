#!/usr/bin/env python3
"""Resumable historical suspension/resumption collector using Eastmoney's public data-center endpoint.

This is a T2 corporate-context acquisition. The endpoint is date-filtered; it does not
provide a guaranteed first-publication timestamp. The collector therefore preserves the
unmodified response and never invents source_public_at/known_at values.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
SOURCE_PAGE = "https://data.eastmoney.com/tfpxx/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; LongXingResearch/1.0)",
    "Accept": "application/json,text/plain,*/*",
    "Referer": SOURCE_PAGE,
}
FIELDS = {
    "code": ("SECURITY_CODE", "SECURITYCODE", "股票代码", "代码"),
    "name": ("SECURITY_NAME_ABBR", "SECURITY_NAME", "股票简称", "名称"),
    "suspend_start": ("SUSPEND_START_DATE", "停牌时间", "停牌开始日期"),
    "suspend_end": ("SUSPEND_END_DATE", "停牌截止时间"),
    "suspend_period": ("SUSPEND_PERIOD", "停牌期限"),
    "reason": ("SUSPEND_REASON", "停牌原因"),
    "market": ("MARKET", "所属市场"),
    "event_date": ("DATETIME", "日期"),
    "expected_resume": ("RESUME_DATE", "EXPECTED_RESUME_DATE", "预计复牌时间"),
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def fetch_json(query: dict[str, str], timeout: int = 30) -> dict[str, Any]:
    url = API + "?" + urlencode(query)
    request = Request(url, headers=HEADERS)
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("result"), dict):
        raise RuntimeError("Eastmoney response has no result object")
    return payload


def query_for(day: date, page: int) -> dict[str, str]:
    return {
        "sortColumns": "SUSPEND_START_DATE",
        "sortTypes": "-1",
        "pageSize": "500",
        "pageNumber": str(page),
        "reportName": "RPT_CUSTOM_SUSPEND_DATA_INTERFACE",
        "columns": "ALL",
        "source": "WEB",
        "client": "WEB",
        "filter": f'(MARKET="全部")(DATETIME=\'{day.isoformat()}\')',
    }


def first_value(row: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    for key in aliases:
        if key in row:
            return row[key]
    return None


def normalize_row(day: date, row: dict[str, Any], raw_id: str, captured_at: str) -> dict[str, Any]:
    values = {name: first_value(row, aliases) for name, aliases in FIELDS.items()}
    code = str(values["code"] or "").strip()
    start = str(values["suspend_start"] or "").strip()
    event_key = "|".join((code, start, str(values["suspend_end"] or ""), str(values["reason"] or "")))
    record_id = hashlib.sha256(event_key.encode("utf-8")).hexdigest()
    return {
        "source_record_id": raw_id,
        "event_id": record_id,
        "security_code": code,
        "security_name": values["name"],
        "event_date": str(values["event_date"] or day.isoformat()),
        "suspension_start": values["suspend_start"],
        "suspension_end": values["suspend_end"],
        "suspension_period": values["suspend_period"],
        "suspension_reason": values["reason"],
        "market": values["market"],
        "expected_resumption_date": values["expected_resume"],
        "source": "Eastmoney Data Center RPT_CUSTOM_SUSPEND_DATA_INTERFACE",
        "source_url": SOURCE_PAGE,
        "source_public_at": "UNKNOWN",
        "known_at": "UNKNOWN",
        "report_period": day.isoformat(),
        "observed_at": captured_at,
        "captured_at": captured_at,
        "raw_fields": row,
    }


def collect(
    start: date,
    end: date,
    output: Path,
    fetcher: Callable[[dict[str, str]], dict[str, Any]] = fetch_json,
    sleep_seconds: float = 0.15,
) -> dict[str, Any]:
    if end < start:
        raise ValueError("end date must not precede start date")
    output.mkdir(parents=True, exist_ok=True)
    raw_path = output / "raw.jsonl"
    normalized_path = output / "normalized.jsonl"
    checkpoint_path = output / "checkpoint.json"
    task_dir = output / "tasks"
    task_dir.mkdir(exist_ok=True)

    checkpoint = {"schema": "longxing.suspension-checkpoint.v1", "completed_dates": [], "next_date": start.isoformat()}
    resumed = False
    if checkpoint_path.exists():
        loaded = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if loaded.get("schema") != checkpoint["schema"]:
            raise RuntimeError("unsupported checkpoint schema")
        checkpoint = loaded
        resumed = bool(checkpoint.get("completed_dates"))
    completed = set(checkpoint.get("completed_dates", []))
    raw_ids: set[str] = set()
    if raw_path.exists():
        for line in raw_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                raw_ids.add(json.loads(line)["source_record_id"])
    normalized_ids: set[str] = set()
    if normalized_path.exists():
        for line in normalized_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                normalized_ids.add(json.loads(line)["event_id"])

    requested_days = (end - start).days + 1
    acquired_days = 0
    total_rows = 0
    day = start
    while day <= end:
        day_key = day.isoformat()
        if day_key in completed:
            day += timedelta(days=1)
            continue
        captured_at = datetime.now(timezone.utc).isoformat()
        first = fetcher(query_for(day, 1))
        result = first["result"]
        pages = int(result.get("pages") or 0)
        pages = max(pages, 1) if result.get("data") else pages
        day_rows: list[dict[str, Any]] = []
        page_payloads: list[dict[str, Any]] = []
        rows_acquired = 0
        for page in range(1, pages + 1):
            payload = first if page == 1 else fetcher(query_for(day, page))
            page_result = payload["result"]
            rows = page_result.get("data") or []
            if not isinstance(rows, list):
                raise RuntimeError(f"{day_key} page {page}: data is not a list")
            page_payloads.append({"page": page, "pages": pages, "data": rows})
            rows_acquired += len(rows)
            for index, row in enumerate(rows):
                if not isinstance(row, dict):
                    raise RuntimeError(f"{day_key} page {page} row {index}: not an object")
                raw_id = f"{day_key}:{page}:{index}:{sha256_bytes(canonical_json(row).encode())[:16]}"
                if raw_id not in raw_ids:
                    raw_record = {"source_record_id": raw_id, "requested_date": day_key, "page": page,
                                  "source_url": SOURCE_PAGE, "captured_at": captured_at, "payload": row}
                    with raw_path.open("a", encoding="utf-8") as stream:
                        stream.write(canonical_json(raw_record) + "\n")
                    raw_ids.add(raw_id)
                normalized = normalize_row(day, row, raw_id, captured_at)
                if normalized["event_id"] not in normalized_ids:
                    day_rows.append(normalized)
                    normalized_ids.add(normalized["event_id"])
            if page < pages and sleep_seconds:
                time.sleep(sleep_seconds)
        with normalized_path.open("a", encoding="utf-8") as stream:
            for row in day_rows:
                stream.write(canonical_json(row) + "\n")
        task_payload = {
            "task_schema": "longxing.collector-task.v1",
            "dataset_id": "historical_suspension_resumption",
            "requested_date": day_key,
            "status": "completed" if rows_acquired else "empty_response_acquired",
            "pages_fetched": pages,
            "rows_acquired": rows_acquired,
            "source_url": SOURCE_PAGE,
            "captured_at": captured_at,
            "page_evidence": page_payloads,
        }
        evidence_path = task_dir / f"{day_key}.json"
        atomic_json(evidence_path, task_payload)
        completed.add(day_key)
        checkpoint.update({
            "completed_dates": sorted(completed),
            "next_date": (day + timedelta(days=1)).isoformat(),
            "last_completed_date": day_key,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        atomic_json(checkpoint_path, checkpoint)
        acquired_days += 1
        total_rows += len(day_rows)
        day += timedelta(days=1)

    summary = {
        "dataset_id": "historical_suspension_resumption",
        "source": "Eastmoney Data Center RPT_CUSTOM_SUSPEND_DATA_INTERFACE",
        "source_page": SOURCE_PAGE,
        "requested_start": start.isoformat(),
        "requested_end": end.isoformat(),
        "requested_calendar_days": requested_days,
        "completed_calendar_days": len(completed),
        "dates_acquired_this_run": acquired_days,
        "normalized_rows_added_this_run": total_rows,
        "raw_path": str(raw_path),
        "normalized_path": str(normalized_path),
        "checkpoint_path": str(checkpoint_path),
        "resumed_from_checkpoint": resumed,
        "timestamp_limitations": [
            "The endpoint response does not establish the first-publication timestamp; source_public_at and known_at remain UNKNOWN.",
            "The endpoint is queried by calendar date and is not an authoritative exchange notice archive; preserve raw responses and treat coverage as source-scoped.",
        ],
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    atomic_json(output / "run_summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--output", default="suspension-output")
    parser.add_argument("--sleep-seconds", type=float, default=0.15)
    args = parser.parse_args()
    summary = collect(date.fromisoformat(args.start_date), date.fromisoformat(args.end_date),
                      Path(args.output), sleep_seconds=args.sleep_seconds)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
