#!/usr/bin/env python3
"""Collect daily A-share suspension/resumption event candidates via AkShare.

The provider's historical coverage is not assumed complete. Empty responses
remain unverified; exchange notice evidence and strict PIT are separate gates.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, sys, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def normalize_date(value: str) -> str:
    value = value.strip().replace("-", "")
    if len(value) != 8 or not value.isdigit():
        raise ValueError(f"date must be YYYYMMDD: {value!r}")
    return value


def rows(frame: Any) -> list[dict[str, Any]]:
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


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(dates: list[str], output_dir: Path,
            provider: Callable[..., Any] | None = None, retries: int = 3,
            sleep_seconds: float = 1.0) -> dict[str, Any]:
    if not dates:
        raise ValueError("at least one date is required")
    dates = sorted(set(normalize_date(d) for d in dates))
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_tfp_em")
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "suspension_resumption_candidates.jsonl"
    tasks, counts = [], {"rows": 0, "empty_unverified": 0, "failed": 0}
    with data_path.open("a", encoding="utf-8") as out:
        for date in dates:
            result, error, attempt = None, None, 0
            for attempt in range(1, retries + 1):
                try:
                    result = rows(provider(date=date))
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
                for record in result:
                    out.write(json.dumps({
                        "query_date": date, "captured_at": captured,
                        "source": "AkShare.stock_tfp_em",
                        "source_record": record
                    }, ensure_ascii=False, default=str) + "\n")
                task.update(status="candidate_rows_acquired", row_count=len(result))
                counts["rows"] += len(result)
            tasks.append(task)
            out.flush()
    manifest = {
        "dataset_id": "historical_suspension_resumption",
        "source": "AkShare.stock_tfp_em",
        "requested_dates": dates,
        "date_semantics": "provider query date; not asserted to be event date",
        "tasks": tasks, "counts": counts,
        "data_file": data_path.name, "data_sha256": digest(data_path),
        "strict_pit_ready": False, "first_public_at": None, "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Provider output is event-candidate data and must be normalized into suspension/resumption intervals.",
            "Historical endpoint coverage must be independently established; empty response is not evidence of no event.",
            "Exchange notices must validate event dates, reasons, and resume dates.",
            "Capture time is not original publication time; strict PIT is not established."
        ]
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dates-file", required=True, type=Path,
                        help="UTF-8 text file, one YYYYMMDD query date per line")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/suspension-resumption"))
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep-seconds", type=float, default=1.0)
    args = parser.parse_args()
    try:
        dates = [line.strip() for line in args.dates_file.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        result = collect(dates, args.output_dir, retries=args.retries,
                         sleep_seconds=args.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
