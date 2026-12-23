#!/usr/bin/env python3
"""Auditable daily A-share block-trade detail collector (AkShare adapter).

Requires a caller-supplied exchange-verified trading calendar. Empty responses
are unverified, never interpreted as zero block trades.
"""
from __future__ import annotations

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


def read_dates(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "date" not in reader.fieldnames:
            raise ValueError("calendar CSV must contain a 'date' column")
        values = []
        for row in reader:
            value = (row.get("date") or "").strip().replace("-", "")
            if len(value) != 8 or not value.isdigit():
                raise ValueError(f"invalid trading date: {value!r}")
            values.append(value)
    if not values:
        raise ValueError("calendar contains no trading dates")
    return sorted(set(values))


def records_of(frame: Any) -> list[dict[str, Any]]:
    if frame is None or (hasattr(frame, "empty") and frame.empty):
        return []
    if hasattr(frame, "to_dict"):
        try:
            return frame.to_dict(orient="records")
        except TypeError:
            pass
    if isinstance(frame, list):
        return [dict(x) for x in frame]
    raise TypeError(f"unsupported provider response: {type(frame).__name__}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(dates: list[str], output_dir: Path, provider: Callable[..., Any] | None = None,
            retries: int = 3, sleep_seconds: float = 1.0) -> dict[str, Any]:
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_dzjy_mrmx")
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "block_trade_detail.jsonl"
    tasks, counts = [], {"acquired_rows": 0, "empty_unverified": 0, "failed": 0}
    with data_path.open("a", encoding="utf-8") as out:
        for date in dates:
            result, error, attempt = None, None, 0
            for attempt in range(1, retries + 1):
                try:
                    result = records_of(provider(symbol="A股", start_date=date, end_date=date))
                    break
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    if attempt < retries:
                        time.sleep(sleep_seconds * attempt)
            captured = datetime.now(timezone.utc).isoformat()
            task = {"trade_date": date, "attempts": attempt}
            if result is None:
                task.update(status="failed", error=error)
                counts["failed"] += 1
            elif not result:
                task.update(status="empty_unverified", row_count=0)
                counts["empty_unverified"] += 1
            else:
                for row in result:
                    out.write(json.dumps({
                        "trade_date": date,
                        "captured_at": captured,
                        "source": "AkShare.stock_dzjy_mrmx",
                        "source_record": row,
                    }, ensure_ascii=False, default=str) + "\n")
                task.update(status="acquired_unverified", row_count=len(result))
                counts["acquired_rows"] += len(result)
            tasks.append(task)
            out.flush()
    manifest = {
        "dataset_id": "block_trade_history",
        "source": "AkShare stock_dzjy_mrmx daily detail",
        "requested_dates": dates,
        "date_basis": "caller-supplied exchange-verified trading calendar",
        "counts": counts,
        "tasks": tasks,
        "data_file": data_path.name,
        "data_sha256": sha256(data_path),
        "strict_pit_ready": False,
        "first_public_at": None,
        "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Historical endpoint coverage and completeness require independent verification.",
            "Empty responses are unverified, not proof of no block trades.",
            "Retrieval timestamp is not original publication time; strict PIT is not established.",
            "No claim is made for pre-provider historical completeness or exchange-level reconciliation."
        ]
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar", required=True, type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/block-trade"))
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep-seconds", type=float, default=1.0)
    args = parser.parse_args()
    try:
        manifest = collect(read_dates(args.calendar), args.output_dir, retries=args.retries,
                           sleep_seconds=args.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest["counts"], ensure_ascii=False))
    return 1 if manifest["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
