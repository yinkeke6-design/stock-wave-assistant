#!/usr/bin/env python3
"""Collect daily SSE/SZSE margin-financing detail from AkShare.

The caller must supply an exchange-verified trading-date list. Empty responses
are recorded as empty_unverified, never converted into zero balances.
"""
from __future__ import annotations

import os

import argparse
import csv
import hashlib
import importlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


PROVIDERS = (
    ("SSE", "stock_margin_detail_sse"),
    ("SZSE", "stock_margin_detail_szse"),
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_dates(path: Path) -> list[str]:
    dates: list[str] = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "date" not in reader.fieldnames:
            raise ValueError("calendar CSV must contain a 'date' column")
        for row in reader:
            value = (row.get("date") or "").strip().replace("-", "")
            if len(value) != 8 or not value.isdigit():
                raise ValueError(f"invalid trading date: {value!r}")
            dates.append(value)
    if not dates:
        raise ValueError("calendar contains no trading dates")
    return sorted(set(dates))


def frame_records(frame: Any) -> list[dict[str, Any]]:
    if frame is None:
        return []
    if hasattr(frame, "empty") and frame.empty:
        return []
    if hasattr(frame, "to_dict"):
        try:
            return frame.to_dict(orient="records")
        except TypeError:
            pass
    if isinstance(frame, list):
        return [dict(item) for item in frame]
    raise TypeError(f"unsupported provider response: {type(frame).__name__}")


def _row_key(payload: dict[str, Any]) -> str:
    record = payload.get("source_record", {})
    security = next((record.get(k) for k in ("证券代码", "股票代码", "标的证券代码", "代码", "证券代码") if record.get(k) not in (None, "")), None)
    identity = security if security is not None else hashlib.sha256(json.dumps(record,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()
    return f"{payload.get('exchange')}|{payload.get('trade_date')}|{identity}"


def _load_existing(data_path: Path) -> tuple[set[str], int]:
    keys: set[str] = set()
    count = 0
    if data_path.exists():
        with data_path.open("r",encoding="utf-8") as stream:
            for line_no,line in enumerate(stream,1):
                if not line.strip(): continue
                try: payload=json.loads(line)
                except json.JSONDecodeError as exc: raise ValueError(f"invalid JSONL at line {line_no}: {exc}") from exc
                keys.add(_row_key(payload)); count+=1
    return keys,count


def collect(
    dates: list[str],
    output_dir: Path,
    providers: tuple[tuple[str, Callable[..., Any]], ...] | None = None,
    retries: int = 3,
    sleep_seconds: float = 1.0,
) -> dict[str, Any]:
    if not dates: raise ValueError("at least one exchange trading date is required")
    if retries < 1: raise ValueError("retries must be >= 1")
    if providers is None:
        ak = importlib.import_module("akshare")
        providers = tuple((exchange, getattr(ak, function_name)) for exchange, function_name in PROVIDERS)

    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "margin_financing_detail.jsonl"
    manifest_path = output_dir / "manifest.json"
    state_path = output_dir / "collector_state.json"
    existing_keys, existing_count = _load_existing(data_path)
    try:
        state=json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"completed_tasks":[]}
    except (OSError,json.JSONDecodeError):
        state={"completed_tasks":[]}
    completed=set(state.get("completed_tasks",[]))
    counts = {"acquired": 0, "new_rows": 0, "duplicate_rows": 0, "empty_unverified": 0, "failed": 0, "skipped_completed_tasks": 0}
    tasks: list[dict[str, Any]] = []

    with data_path.open("a", encoding="utf-8") as data_file:
        for exchange, provider in providers:
            for date in sorted(set(dates)):
                task_id=f"{exchange}:{date}"
                if task_id in completed:
                    counts["skipped_completed_tasks"]+=1
                    tasks.append({"exchange":exchange,"trade_date":date,"status":"skipped_completed"})
                    continue
                task = {"exchange": exchange, "trade_date": date}
                last_error = None
                records = None
                for attempt in range(1, retries + 1):
                    try:
                        records = frame_records(provider(date=date))
                        break
                    except Exception as exc:
                        last_error = f"{type(exc).__name__}: {exc}"
                        if attempt < retries: time.sleep(sleep_seconds * attempt)
                captured_at = datetime.now(timezone.utc).isoformat()
                if records is None:
                    task.update(status="failed", attempts=retries, error=last_error)
                    counts["failed"] += 1
                elif not records:
                    task.update(status="empty_unverified", attempts=attempt, row_count=0)
                    counts["empty_unverified"] += 1
                else:
                    added=0; duplicates=0
                    for record in records:
                        payload = {"exchange":exchange,"trade_date":date,"captured_at":captured_at,"source_function":provider.__name__,"source_record":record}
                        key=_row_key(payload)
                        if key in existing_keys:
                            duplicates+=1
                            continue
                        data_file.write(json.dumps(payload,ensure_ascii=False,default=str)+"\n")
                        existing_keys.add(key); added+=1
                    data_file.flush()
                    import os
                    os.fsync(data_file.fileno())
                    counts["acquired"] += len(records)
                    counts["new_rows"] += added
                    counts["duplicate_rows"] += duplicates
                    task.update(status="acquired_unverified",attempts=attempt,row_count=len(records),new_rows=added,duplicate_rows=duplicates)
                    completed.add(task_id)
                tasks.append(task)
                state_path.write_text(json.dumps({"completed_tasks":sorted(completed)},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
                pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
                if pause > 0:
                    time.sleep(pause)

    manifest = {
        "dataset_id": "margin_financing_short_selling_history",
        "source": "AkShare SSE/SZSE daily margin detail adapters",
        "requested_dates": sorted(set(dates)),
        "date_basis": "caller-supplied exchange-verified trading calendar",
        "strict_pit_ready": False,
        "first_public_at": None,
        "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "cumulative_rows": len(existing_keys),
        "completed_task_count": len(completed),
        "pending_or_retryable_tasks": counts["empty_unverified"]+counts["failed"],
        "tasks": tasks,
        "data_file": data_path.name,
        "data_sha256": sha256_file(data_path),
        "checkpoint_file": state_path.name,
        "limitations": [
            "Adapter availability and historical date coverage must be independently verified.",
            "Empty responses are unverified and are not treated as zero balances.",
            "This dataset covers margin-financing detail only; securities lending/short-selling fields depend on provider output.",
            "Provider retrieval time is not the original disclosure/publication time.",
            "Successful non-empty exchange/date tasks are checkpointed; empty and failed tasks remain retryable.",
            "Rows are deduplicated by exchange, trade date and security code, or stable source-record hash when code is absent.",
        ],
    }
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return manifest

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar", required=True, type=Path, help="CSV with an exchange-verified date column")
    parser.add_argument("--output-dir", default=Path("artifacts/margin-financing"), type=Path)
    parser.add_argument("--retries", default=3, type=int)
    parser.add_argument("--sleep-seconds", default=1.0, type=float)
    args = parser.parse_args()
    try:
        dates = read_dates(args.calendar)
        manifest = collect(dates, args.output_dir, retries=args.retries, sleep_seconds=args.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"counts": manifest["counts"], "manifest": str(args.output_dir / "manifest.json")}, ensure_ascii=False))
    return 1 if manifest["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
