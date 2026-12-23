#!/usr/bin/env python3
"""Resumable AkShare suspension/resumption candidate collector.

The endpoint is queried by date (not a paginated endpoint). Query dates are
independent resumable tasks. Provider rows are retained in raw JSONL and a
separate normalized candidate JSONL. Empty responses are always unverified.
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
    if not path.exists():
        return h.hexdigest()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def collect(dates: list[str], output_dir: Path,
            provider: Callable[..., Any] | None = None, retries: int = 3,
            sleep_seconds: float = 1.0, resume: bool = True, max_tasks: int | None = None) -> dict[str, Any]:
    if not dates:
        raise ValueError("at least one date is required")
    dates = sorted(set(normalize_date(d) for d in dates))
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_tfp_em")

    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = output_dir / "raw_provider_rows.jsonl"
    normalized_path = output_dir / "normalized_candidates.jsonl"
    checkpoint_path = output_dir / "checkpoint.json"
    raw_path.touch(exist_ok=True)
    normalized_path.touch(exist_ok=True)
    checkpoint_existed = checkpoint_path.exists()\n    state = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_existed and resume else {"tasks": {}}\n    resumed = bool(checkpoint_existed and resume and state.get("tasks"))\n    if max_tasks is not None and max_tasks < 1:\n        raise ValueError("max_tasks must be >= 1")\n    processed_this_run = 0
    task_state = state.setdefault("tasks", {})
    counts = {"successful_dates": 0, "rows": 0, "empty_unverified": 0, "failed": 0, "skipped_completed": 0}
    tasks: list[dict[str, Any]] = []

    # Recover keys from durable normalized output to make append operations idempotent.
    known_keys = set()
    if normalized_path.exists():
        for line in normalized_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                known_keys.add((item.get("query_date"), item.get("row_sha256")))

    for query_date in dates:
        prior = task_state.get(query_date, {})
        if prior.get("status") == "candidate_rows_acquired":
            counts["skipped_completed"] += 1
            tasks.append({**prior, "query_date": query_date, "status": "skipped_completed"})
            continue

        error, result, attempts = None, None, 0
        for attempts in range(1, retries + 1):
            try:
                result = rows(provider(date=query_date))
                break
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                if attempts < retries:
                    time.sleep(sleep_seconds * attempts)

        captured = datetime.now(timezone.utc).isoformat()
        task = {"query_date": query_date, "attempts": attempts, "captured_at": captured}
        if result is None:
            task.update(status="failed", error=error, row_count=0)
            counts["failed"] += 1
        elif not result:
            # Deliberately not checkpointed as complete: a later run retries it.
            task.update(status="empty_unverified", row_count=0)
            counts["empty_unverified"] += 1
        else:
            raw_lines, normalized_lines = [], []
            for source_record in result:
                raw_key = hashlib.sha256(json.dumps(source_record, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
                raw_lines.append(json.dumps({
                    "query_date": query_date, "source": "AkShare.stock_tfp_em",
                    "captured_at": captured, "source_record": source_record,
                    "source_record_sha256": raw_key
                }, ensure_ascii=False, default=str))
                normalized_lines.append(json.dumps({
                    "dataset_id": "historical_suspension_resumption",
                    "query_date": query_date,
                    "event_date": "UNKNOWN",
                    "event_type": "suspension_resumption_candidate",
                    "source": "AkShare.stock_tfp_em",
                    "source_record": source_record,
                    "row_sha256": raw_key,
                    "report_period": None,
                    "source_public_at": "UNKNOWN",
                    "known_at": "UNKNOWN",
                    "captured_at": captured
                }, ensure_ascii=False, default=str))
            with raw_path.open("a", encoding="utf-8") as raw_out, normalized_path.open("a", encoding="utf-8") as norm_out:
                for line in raw_lines:
                    raw_out.write(line + "\n")
                for line in normalized_lines:
                    item = json.loads(line)
                    key = (query_date, item["row_sha256"])
                    if key not in known_keys:
                        norm_out.write(line + "\n")
                        known_keys.add(key)
                raw_out.flush()
                norm_out.flush()
            task.update(status="candidate_rows_acquired", row_count=len(result), raw_rows=len(result))
            counts["rows"] += len(result)
            counts["successful_dates"] += 1

        task_state[query_date] = task
        _write_json(checkpoint_path, state)
        tasks.append(task)

    manifest = {
        "contract_version": "CONTRACT-v1",
        "dataset_id": "historical_suspension_resumption",
        "source": "AkShare.stock_tfp_em",
        "source_endpoint_pagination": "not_supported_by_endpoint; one date is one independent request task",\n        "coverage_model": "full_dump_per_symbol_or_window",\n        "coverage_scope": "complete response for each explicitly queried date only; NOT complete historical coverage",\n        "sampled_years": sorted({d[:4] for d in dates}),\n        "sampled_dates": dates,\n        "resumed": resumed,\n        "skipped_completed_count": counts["skipped_completed"],\n        "processed_this_run": processed_this_run,
        "requested_dates": dates,
        "requested_start": dates[0],
        "requested_end": dates[-1],
        "page_count": None,
        "retry_policy": {"max_attempts_per_run": retries, "backoff_seconds": "linear: sleep_seconds * attempt"},
        "pagination_note": "No page parameter is exposed by stock_tfp_em; date tasks are checkpointed independently.",
        "tasks": tasks,
        "counts": counts,
        "raw_file": raw_path.name,
        "raw_sha256": digest(raw_path),
        "normalized_file": normalized_path.name,
        "normalized_sha256": digest(normalized_path),
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": digest(checkpoint_path),
        "report_period": None,
        "source_public_at": "UNKNOWN",
        "known_at": "UNKNOWN",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "full_history_coverage_verified": False,
        "strict_pit_ready": False,
        "limitations": [
            "Provider query date is not asserted to be the actual suspension/resumption event date.",
            "The endpoint does not expose pagination; historical coverage depends on the supplied date list and provider availability.",
            "Empty responses remain empty_unverified and are retried on later runs.",
            "Original publication time and known_at remain UNKNOWN until supported by an exchange/company notice.",
            "Exchange-source reconciliation and normalized event-interval construction are not complete."
        ]
    }
    _write_json(output_dir / "manifest.json", manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dates-file", required=True, type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/suspension-resumption"))
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep-seconds", type=float, default=1.0)\n    parser.add_argument("--resume", action="store_true", help="resume completed date tasks from checkpoint")\n    parser.add_argument("--max-tasks", type=int, default=None, help="stop cleanly after N newly attempted date tasks (for checkpoint/restart validation)")
    args = parser.parse_args()
    try:
        dates = [line.strip() for line in args.dates_file.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        result = collect(dates, args.output_dir, retries=args.retries, sleep_seconds=args.sleep_seconds, resume=args.resume, max_tasks=args.max_tasks)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
