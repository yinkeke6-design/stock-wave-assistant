#!/usr/bin/env python3
"""Collect resumable, date-partitioned institutional research-visit candidates."""
from __future__ import annotations

import os
import time
import argparse, hashlib, importlib, json, os, sys, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path



def _test_pause_after_checkpoint() -> None:
    pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
    if pause > 0:
        time.sleep(pause)

def rows_of(frame):
    if frame is None or (hasattr(frame, "empty") and frame.empty):
        return []
    if hasattr(frame, "to_dict"):
        return frame.to_dict(orient="records")
    if isinstance(frame, list):
        return [dict(x) for x in frame]
    raise TypeError("unsupported provider response: " + type(frame).__name__)


def atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)
    try:
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass


def date_range(start_date: str, end_date: str):
    start = datetime.strptime(start_date, "%Y%m%d").date()
    end = datetime.strptime(end_date, "%Y%m%d").date()
    if start > end:
        raise ValueError("end_date must be on or after start_date")
    current = start
    while current <= end:
        yield current.strftime("%Y%m%d")
        current += timedelta(days=1)


def collect(start_date, output_dir, provider=None, retries=3, sleep_seconds=1.0, end_date=None):
    if retries < 1:
        raise ValueError("retries must be >= 1")
    end_date = end_date or start_date
    dates = list(date_range(start_date, end_date))
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_jgdy_tj_em")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    partitions = output_dir / "by-date"
    partitions.mkdir(exist_ok=True)
    data = output_dir / "research_visits.jsonl"
    checkpoint_path = output_dir / "checkpoint.json"
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("schema_version") != 1 or not isinstance(checkpoint.get("completed_dates"), dict):
            raise ValueError("invalid research-visits checkpoint; refusing unsafe restart")
    else:
        checkpoint = {"schema_version": 1, "completed_dates": {}}
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _test_pause_after_checkpoint()

    tasks = []
    total_attempts = 0
    new_rows = 0
    for query_date in dates:
        prior = checkpoint["completed_dates"].get(query_date)
        if prior:
            partition = output_dir / prior.get("file", "")
            if partition.is_file() and hashlib.sha256(partition.read_bytes()).hexdigest() == prior.get("sha256"):
                tasks.append({
                    "query_date": query_date, "status": "skipped_completed",
                    "row_count": prior.get("row_count", 0), "resumed_from_checkpoint": True,
                })
                continue
            checkpoint["completed_dates"].pop(query_date, None)
            atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            _test_pause_after_checkpoint()

        result = None
        error = None
        attempts = 0
        for attempts in range(1, retries + 1):
            total_attempts += 1
            try:
                result = rows_of(provider(date=query_date))
                break
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                if attempts < retries:
                    time.sleep(sleep_seconds * attempts)

        captured = datetime.now(timezone.utc).isoformat()
        if result is None:
            tasks.append({"query_date": query_date, "status": "failed", "attempts": attempts, "error": error})
            continue
        if not result:
            # Empty responses remain retryable and are never interpreted as zero visits.
            tasks.append({"query_date": query_date, "status": "empty_unverified", "attempts": attempts, "row_count": 0})
            continue

        rows = []
        for source_row in result:
            canonical = json.dumps(source_row, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
            record_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            rows.append({
                "source_record_id": record_id,
                "dataset_id": "research_visits_history",
                "source": "AkShare.stock_jgdy_tj_em",
                "query_date": query_date,
                "visit_date": source_row.get("接待日期"),
                "announcement_date": source_row.get("公告日期"),
                "first_public_at": None,
                "known_at": None,
                "captured_at": captured,
                "source_record": source_row,
            })
        partition = partitions / f"{query_date}.jsonl"
        payload = "".join(json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in rows).encode("utf-8")
        atomic_write(partition, payload)
        checkpoint["completed_dates"][query_date] = {
            "status": "candidate_rows_acquired",
            "file": f"by-date/{partition.name}",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "row_count": len(rows),
            "captured_at": captured,
        }
        # Commit the checkpoint only after the partition is durable.
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _test_pause_after_checkpoint()
        tasks.append({"query_date": query_date, "status": "candidate_rows_acquired", "attempts": attempts, "row_count": len(rows)})
        new_rows += len(rows)

    # Rebuild the aggregate deterministically from durable date partitions.
    aggregate = []
    seen = set()
    for partition in sorted(partitions.glob("*.jsonl")):
        for line in partition.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            record_id = row.get("source_record_id")
            if record_id not in seen:
                seen.add(record_id)
                aggregate.append(json.dumps(row, ensure_ascii=False, default=str))
    aggregate_payload = ("\n".join(aggregate) + ("\n" if aggregate else "")).encode("utf-8")
    atomic_write(data, aggregate_payload)

    counts = {
        "rows": len(aggregate),
        "new_rows": new_rows,
        "candidate_dates": sum(1 for task in tasks if task["status"] == "candidate_rows_acquired"),
        "empty_unverified": sum(1 for task in tasks if task["status"] == "empty_unverified"),
        "failed": sum(1 for task in tasks if task["status"] == "failed"),
        "skipped_completed": sum(1 for task in tasks if task["status"] == "skipped_completed"),
    }
    if counts["failed"]:
        status = "failed"
    elif counts["candidate_dates"]:
        status = "candidate_rows_acquired"
    elif counts["skipped_completed"]:
        status = "skipped_completed"
    else:
        status = "empty_unverified"
    checkpoint_bytes = checkpoint_path.read_bytes()
    if counts["failed"]:
        overall_status = "failed"
    elif counts["candidate_dates"]:
        overall_status = "candidate_rows_acquired"
    elif counts["skipped_completed"]:
        overall_status = "skipped_completed"
    else:
        overall_status = "empty_unverified"
    manifest = {
        "dataset_id": "research_visits_history",
        "status": overall_status,
        "row_count": counts["rows"],
        "source": "AkShare.stock_jgdy_tj_em",
        "source_documentation": "https://akshare.akfamily.xyz/data/stock/stock_holder.html",
        "date_range": {"start": start_date, "end": end_date},
        "tasks": tasks,
        "counts": counts,
        "attempts": total_attempts,
        "data_file": data.name,
        "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_bytes).hexdigest(),
        "completed_date_count": len(checkpoint["completed_dates"]),
        "first_public_at": None,
        "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "strict_pit_ready": False,
        "limitations": [
            "Provider date parameter and historical coverage require empirical verification; only requested dates are queried.",
            "Visit date and announcement date are separate; neither is independently verified first-publication time.",
            "Empty responses are empty_unverified and remain retryable, not proof of no visits.",
            "This feed may omit filings, private visits and historical revisions.",
        ],
    }
    if len(dates) == 1:
        manifest["row_count"] = counts["rows"]
    atomic_write(output_dir / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", default="19900101")
    parser.add_argument("--end-date", default=None, help="inclusive YYYYMMDD; defaults to start-date for a bounded one-date run")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/research-visits"))
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep-seconds", type=float, default=1.0)
    args = parser.parse_args()
    try:
        result = collect(args.start_date, args.output_dir, retries=args.retries,
                         sleep_seconds=args.sleep_seconds, end_date=args.end_date)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
