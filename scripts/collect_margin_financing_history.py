#!/usr/bin/env python3
"""Collect daily SSE/SZSE margin-financing detail from AkShare.

The caller must supply an exchange-verified trading-date list. Empty responses
are recorded as empty_unverified, never converted into zero balances.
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


def collect(
    dates: list[str],
    output_dir: Path,
    providers: tuple[tuple[str, Callable[..., Any]], ...] | None = None,
    retries: int = 3,
    sleep_seconds: float = 1.0,
) -> dict[str, Any]:
    if providers is None:
        ak = importlib.import_module("akshare")
        providers = tuple((exchange, getattr(ak, function_name)) for exchange, function_name in PROVIDERS)

    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "margin_financing_detail.jsonl"
    manifest_path = output_dir / "manifest.json"
    counts = {"acquired": 0, "empty_unverified": 0, "failed": 0}
    tasks: list[dict[str, Any]] = []

    with data_path.open("a", encoding="utf-8") as data_file:
        for exchange, provider in providers:
            for date in dates:
                task = {"exchange": exchange, "trade_date": date}
                last_error = None
                records = None
                for attempt in range(1, retries + 1):
                    try:
                        records = frame_records(provider(date=date))
                        break
                    except Exception as exc:  # provider/network failures are auditable
                        last_error = f"{type(exc).__name__}: {exc}"
                        if attempt < retries:
                            time.sleep(sleep_seconds * attempt)
                captured_at = datetime.now(timezone.utc).isoformat()
                if records is None:
                    task.update(status="failed", attempts=retries, error=last_error)
                    counts["failed"] += 1
                elif not records:
                    task.update(status="empty_unverified", attempts=attempt, row_count=0)
                    counts["empty_unverified"] += 1
                else:
                    for record in records:
                        payload = {
                            "exchange": exchange,
                            "trade_date": date,
                            "captured_at": captured_at,
                            "source_function": provider.__name__,
                            "source_record": record,
                        }
                        data_file.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
                    task.update(status="acquired_unverified", attempts=attempt, row_count=len(records))
                    counts["acquired"] += len(records)
                tasks.append(task)
                data_file.flush()

    manifest = {
        "dataset_id": "margin_financing_short_selling_history",
        "source": "AkShare SSE/SZSE daily margin detail adapters",
        "requested_dates": dates,
        "date_basis": "caller-supplied exchange-verified trading calendar",
        "strict_pit_ready": False,
        "first_public_at": None,
        "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "tasks": tasks,
        "data_file": data_path.name,
        "data_sha256": sha256_file(data_path),
        "limitations": [
            "Adapter availability and historical date coverage must be independently verified.",
            "Empty responses are unverified and are not treated as zero balances.",
            "This dataset covers margin-financing detail only; securities lending/short-selling fields depend on provider output.",
            "Provider retrieval time is not the original disclosure/publication time.",
        ],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
