#!/usr/bin/env python3
"""Collect quarterly institutional/fund holdings snapshots via AkShare.

Each report date and holder category is a separate task. Report period is not
treated as publication date; original disclosure dates must be resolved.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

CATEGORIES = ("基金持仓", "QFII持仓", "社保持仓", "券商持仓", "保险持仓", "信托持仓")


def quarter_ends(start_year: int, end_year: int, as_of: date | None = None) -> list[str]:
    if start_year < 1990 or end_year < start_year or end_year > 2100:
        raise ValueError("invalid year range")
    # Do not request a quarter-end that has not occurred yet: some provider
    # responses for future periods are malformed lists rather than empty frames.
    if as_of is None:
        as_of = datetime.now(timezone.utc).date()
    values = [f"{year}{month:02d}{day:02d}"
              for year in range(start_year, end_year + 1)
              for month, day in ((3, 31), (6, 30), (9, 30), (12, 31))]
    return [value for value in values
            if datetime.strptime(value, "%Y%m%d").date() <= as_of]


def to_records(frame: Any) -> list[dict[str, Any]]:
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


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    dir_fd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
    json.loads(path.read_text(encoding="utf-8"))


def _record_hash(record: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True,
        default=str, separators=(",", ":")).encode("utf-8")).hexdigest()


def collect(dates: list[str], categories: tuple[str, ...], output_dir: Path,
            provider: Callable[..., Any] | None = None, retries: int = 3,
            sleep_seconds: float = 1.0, max_tasks: int | None = None) -> dict[str, Any]:
    if not dates or not categories:
        raise ValueError("dates and categories must not be empty")
    if any(len(d) != 8 or not d.isdigit() for d in dates):
        raise ValueError("dates must be YYYYMMDD")
    if any(c not in CATEGORIES for c in categories):
        raise ValueError("unsupported holder category")
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if max_tasks is not None and max_tasks < 1:
        raise ValueError("max_tasks must be >= 1")
    dates = sorted(set(dates))
    categories = tuple(dict.fromkeys(categories))
    scheduled_tasks = [(date, category) for date in dates for category in categories]
    if max_tasks is not None:
        scheduled_tasks = scheduled_tasks[:max_tasks]
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_report_fund_hold")
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "institutional_holdings.jsonl"
    checkpoint_path = output_dir / "collector_state.json"
    completed: set[str] = set()
    if checkpoint_path.exists():
        saved = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if saved.get("schema_version") != 1 or not isinstance(saved.get("completed_tasks"), list):
            raise ValueError("invalid collector checkpoint; refusing unsafe restart")
        completed = set(saved["completed_tasks"])
        saved_counts = saved.get("completed_task_row_counts")
        saved_hashes = saved.get("completed_task_row_hashes")
        # Legacy checkpoints did not bind completed tasks to durable row identities.
        # Re-query them rather than risk silently skipping data lost after checkpoint.
        if not isinstance(saved_counts, dict) or not isinstance(saved_hashes, dict):
            completed = set()
            saved_counts = {}
            saved_hashes = {}
        elif (any(not isinstance(v, int) or v < 1 for v in saved_counts.values())
              or any(not isinstance(v, list) or not v
                     or any(not isinstance(h, str) or len(h) != 64
                            or any(ch not in "0123456789abcdef" for ch in h)
                            for h in v) for v in saved_hashes.values())):
            raise ValueError("invalid completed task integrity evidence; refusing unsafe restart")
    else:
        saved_counts = {}
        saved_hashes = {}
    existing_keys: set[tuple[str, str, str]] = set()
    cumulative_rows = 0
    if data_path.exists():
        for line_no, line in enumerate(data_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at line {line_no}: {exc}") from exc
            digest = _record_hash(item.get("source_record", {}))
            stored_hash = item.get("source_record_hash")
            if stored_hash and stored_hash != digest:
                raise ValueError(f"source_record_hash mismatch at line {line_no}")
            existing_keys.add((item.get("report_period"), item.get("holder_category"), digest))
            cumulative_rows += 1
    # Trust a completed task only when its exact source-row hashes remain durable.
    actual_task_hashes: dict[str, set[str]] = {}
    for report_period, holder_category, digest in existing_keys:
        task_id = f"{report_period}|{holder_category}"
        actual_task_hashes.setdefault(task_id, set()).add(digest)
    for task_id in list(completed):
        actual = actual_task_hashes.get(task_id, set())
        expected = set(saved_hashes.get(task_id, []))
        if len(actual) != saved_counts.get(task_id) or actual != expected:
            if not actual.issubset(expected):
                raise ValueError(f"durable rows differ from checkpoint for {task_id}; refusing unsafe resume")
            completed.discard(task_id)
            saved_counts.pop(task_id, None)
            saved_hashes.pop(task_id, None)
    tasks: list[dict[str, Any]] = []
    counts = {"rows": 0, "new_rows": 0, "duplicate_rows": 0,
              "empty_unverified": 0, "failed": 0, "skipped_completed": 0}
    with data_path.open("a", encoding="utf-8") as out:
        for date, category in scheduled_tasks:
                task_id = f"{date}|{category}"
                if task_id in completed:
                    tasks.append({"report_period": date, "holder_category": category,
                                  "status": "skipped_completed"})
                    counts["skipped_completed"] += 1
                    continue
                result, error, attempt = None, None, 0
                for attempt in range(1, retries + 1):
                    try:
                        result = to_records(provider(symbol=category, date=date))
                        break
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"
                        if attempt < retries:
                            time.sleep(sleep_seconds * attempt)
                captured = datetime.now(timezone.utc).isoformat()
                task = {"report_period": date, "holder_category": category, "attempts": attempt}
                if result is None:
                    task.update(status="failed", error=error)
                    counts["failed"] += 1
                elif not result:
                    task.update(status="empty_unverified", row_count=0)
                    counts["empty_unverified"] += 1
                else:
                    added = 0
                    duplicates = 0
                    for row in result:
                        digest = _record_hash(row)
                        key = (date, category, digest)
                        if key in existing_keys:
                            duplicates += 1
                            continue
                        normalized = {
                            "security_code": row.get("股票代码") or row.get("证券代码") or row.get("代码"),
                            "security_name": row.get("股票简称") or row.get("证券简称") or row.get("股票名称"),
                            "report_period": date,
                            "holder_category": category,
                            "source_record_hash": digest,
                            "normalization_status": "partial_field_mapping",
                        }
                        out.write(json.dumps({
                            "dataset_id": "institutional_fund_holdings",
                            "report_period": date,
                            "holder_category": category,
                            "captured_at": captured,
                            "source": "AkShare.stock_report_fund_hold",
                            "source_record_hash": digest,
                            "source_record": row,
                            "normalized_record": normalized,
                            "first_public_at": None,
                            "known_at": None,
                        }, ensure_ascii=False, default=str) + "\n")
                        existing_keys.add(key)
                        added += 1
                    out.flush()
                    os.fsync(out.fileno())
                    task.update(status="candidate_rows_acquired", row_count=len(result),
                                new_rows=added, duplicate_rows=duplicates)
                    counts["rows"] += len(result)
                    counts["new_rows"] += added
                    counts["duplicate_rows"] += duplicates
                    completed.add(task_id)
                    row_hashes = sorted({_record_hash(row) for row in result})
                    saved_counts[task_id] = len(row_hashes)
                    saved_hashes[task_id] = row_hashes
                tasks.append(task)
                _atomic_json(checkpoint_path, {
                    "schema_version": 1,
                    "completed_tasks": sorted(completed),
                    "completed_task_row_counts": saved_counts,
                    "completed_task_row_hashes": saved_hashes,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })
                pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
                if pause > 0:
                    time.sleep(pause)
    manifest = {
        "dataset_id": "institutional_fund_holdings",
        "source": "AkShare.stock_report_fund_hold (Eastmoney data-center adapter)",
        "requested_report_periods": dates,
        "holder_categories": list(categories),
        "scheduled_task_count": len(scheduled_tasks),
        "task_limit": max_tasks,
        "tasks": tasks,
        "counts": counts,
        "cumulative_rows": cumulative_rows + counts["new_rows"],
        "completed_task_count": len(completed),
        "pending_or_retryable_tasks": counts["empty_unverified"] + counts["failed"],
        "data_file": data_path.name,
        "data_sha256": sha256(data_path),
        "checkpoint_file": checkpoint_path.name,
        "strict_pit_ready": False,
        "first_public_at": None,
        "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Report period is not publication date; quarterly holdings become known only after filing/publication.",
            "The provider's available report-period range and category coverage require independent verification.",
            "This summary endpoint does not provide every underlying fund/security position detail.",
            "Empty responses are unverified and are not interpreted as zero holdings; empty and failed tasks remain retryable.",
            "Fund/QFII/social-security/brokerage/insurance/trust categories must be reconciled with source filings.",
            "Normalized fields are partial mappings; source-specific units and semantics still require verification.",
        ],
    }
    _atomic_json(output_dir / "manifest.json", manifest)
    return manifest


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start-year", type=int, required=True)
    p.add_argument("--end-year", type=int, required=True)
    p.add_argument("--output-dir", type=Path, default=Path("artifacts/institutional-holdings"))
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--sleep-seconds", type=float, default=1.0)
    p.add_argument("--max-tasks", type=int, default=None,
                   help="optional bounded task limit for smoke tests; omit for full collection")
    a = p.parse_args()
    try:
        result = collect(quarter_ends(a.start_year, a.end_year), CATEGORIES, a.output_dir,
                         retries=a.retries, sleep_seconds=a.sleep_seconds, max_tasks=a.max_tasks)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
