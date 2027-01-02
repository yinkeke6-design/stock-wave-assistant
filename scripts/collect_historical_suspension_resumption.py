#!/usr/bin/env python3
"""Resumable AkShare suspension/resumption candidate collector.

AkShare internally traverses all Eastmoney pages for each requested date. Each
requested date is still an independent checkpointed provider-window task. This
collector never equates a queried date with event_at or first_public_at and never
treats an empty response as zero events.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib
import os
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def normalize_date(value: str) -> str:
    value = value.strip().replace("-", "")
    if len(value) != 8 or not value.isdigit():
        raise ValueError(f"date must be YYYYMMDD: {value!r}")
    return value


def enumerate_trading_dates(start_date: str, end_date: str, calendar_frame: Any) -> list[str]:
    """Expand a closed date range using the provider's trading calendar."""
    start, end = normalize_date(start_date), normalize_date(end_date)
    if start > end:
        raise ValueError("start_date must be <= end_date")
    values = rows(calendar_frame)
    dates = set()
    for item in values:
        raw = (item.get("trade_date") or item.get("trade_date_str") or item.get("日期")
               or item.get("交易日期") or item.get("tradeDate") or item.get("date"))
        if raw is None:
            continue
        try:
            day = normalize_date(str(raw)[:10])
        except ValueError:
            continue
        if start <= day <= end:
            dates.add(day)
    ordered = sorted(dates)
    if not ordered:
        raise ValueError("trading calendar returned no dates in requested range")
    return ordered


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


def extract_event_date(record: dict[str, Any]) -> tuple[str, str | None]:
    """Use an explicit event-date field; never substitute the requested query date."""
    fields = (
        "停牌日期", "停牌时间", "停牌起始日", "复牌日期", "复牌时间",
        "恢复上市日期", "暂停上市日期", "event_date", "suspension_date", "resumption_date",
    )
    for field in fields:
        value = record.get(field)
        if value is None or str(value).strip() in {"", "-", "--", "nan", "None"}:
            continue
        candidate = str(value).strip()
        for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(candidate[:19], fmt).date().isoformat(), field
            except ValueError:
                continue
    return "UNKNOWN", None


def digest(path: Path) -> str:
    h = hashlib.sha256()
    if path.exists():
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_raw_record_keys(path: Path) -> set[tuple[str, str]]:
    """Load raw JSONL idempotency keys and recover a torn final append."""
    if not path.exists():
        return set()
    content = path.read_text(encoding="utf-8")
    if content and not content.endswith("\n"):
        prefix, separator, tail = content.rpartition("\n")
        try:
            json.loads(tail)
            # A complete record without its line terminator is valid evidence,
            # but terminate it before the next append.
            content = content + "\n"
        except json.JSONDecodeError:
            # Only discard an unterminated final fragment; complete malformed
            # lines below are rejected.
            content = prefix + separator
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    keys: set[tuple[str, str]] = set()
    for line_number, line in enumerate(content.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"malformed complete raw JSONL line {line_number}: {exc}") from exc
        query_date, row_hash = item.get("query_date"), item.get("source_record_sha256")
        if query_date and row_hash:
            keys.add((str(query_date), str(row_hash)))
    return keys


def collect(
    dates: list[str],
    output_dir: Path,
    provider: Callable[..., Any] | None = None,
    retries: int = 3,
    sleep_seconds: float = 1.0,
    resume: bool = True,
    max_tasks: int | None = None,
) -> dict[str, Any]:
    if not dates:
        raise ValueError("at least one date is required")
    # Preserve caller order so a recent live smoke date can be attempted first.
    dates = list(dict.fromkeys(normalize_date(d) for d in dates))
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if max_tasks is not None and max_tasks < 1:
        raise ValueError("max_tasks must be >= 1")
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_tfp_em")

    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = output_dir / "raw_provider_rows.jsonl"
    normalized_path = output_dir / "normalized_candidates.jsonl"
    checkpoint_path = output_dir / "checkpoint.json"
    raw_path.touch(exist_ok=True)
    normalized_path.touch(exist_ok=True)

    checkpoint_existed = checkpoint_path.exists()
    state = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_existed and resume else {"tasks": {}}
    resumed = bool(checkpoint_existed and resume and state.get("tasks"))
    task_state = state.setdefault("tasks", {})
    # Raw evidence may be appended before a crash prevents checkpoint persistence.
    raw_keys = load_raw_record_keys(raw_path)
    counts = {"successful_dates": 0, "rows": 0, "duplicate_rows_suppressed": 0, "empty_unverified": 0, "empty_response_acquired": 0, "failed": 0, "skipped_completed": 0}
    tasks: list[dict[str, Any]] = []
    processed_this_run = 0

    # Normalize globally by immutable provider-row hash, not by query date.
    # A provider may return overlapping snapshots for different date arguments.
    normalized_by_hash: dict[str, dict[str, Any]] = {}
    if normalized_path.exists():
        for line in normalized_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            row_hash = item.get("row_sha256")
            if not row_hash:
                continue
            query_dates = list(dict.fromkeys(item.get("query_dates", [item.get("query_date")]) or []))
            if row_hash in normalized_by_hash:
                prior_dates = normalized_by_hash[row_hash].setdefault("query_dates", [])
                prior_dates.extend(d for d in query_dates if d and d not in prior_dates)
                counts["duplicate_rows_suppressed"] += 1
            else:
                item["query_dates"] = query_dates
                normalized_by_hash[row_hash] = item

    # Compact any legacy per-query duplicates even when every requested task is skipped.
    if normalized_path.exists() and counts["duplicate_rows_suppressed"]:
        normalized_tmp = normalized_path.with_suffix(normalized_path.suffix + ".tmp")
        normalized_tmp.write_text(
            "".join(json.dumps(item, ensure_ascii=False, default=str) + "\n" for item in normalized_by_hash.values()),
            encoding="utf-8",
        )
        normalized_tmp.replace(normalized_path)

    # The provider exposes one date per request, so bounded concurrency is
    # the practical way to traverse a multi-decade trading calendar. Fetch in
    # small batches to cap memory and provider pressure; all writes/checkpoints
    # remain serialized below, preserving crash-safe resume semantics.
    max_workers = max(1, min(int(os.environ.get("SUSPENSION_COLLECTOR_WORKERS", "4")), 6))
    pending_dates = [
        day for day in dates
        if task_state.get(day, {}).get("status") not in {"candidate_rows_acquired", "empty_response_acquired"}
    ]
    if max_tasks is not None:
        pending_dates = pending_dates[:max_tasks]

    def fetch_one(query_date: str) -> tuple[str | None, list[dict], Any, bool, int]:
        error, result, response, response_received, attempts = None, [], None, False, 0
        for attempts in range(1, retries + 1):
            try:
                response = provider(date=query_date)
                response_received = response is not None
                result = rows(response)
                break
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                if attempts < retries:
                    time.sleep(sleep_seconds * attempts)
        return error, result, response, response_received, attempts

    fetched_by_date: dict[str, tuple[str | None, list[dict], Any, bool, int]] = {}
    from concurrent.futures import ThreadPoolExecutor
    batch_size = max_workers * 4
    pending_iter = iter(pending_dates)
    # The outer date loop requests the first pending date directly; advance
    # the iterator so the first prefetch batch contains only subsequent dates.
    next(pending_iter, None)

    def get_fetched(query_date: str) -> tuple[str | None, list[dict], Any, bool, int]:
        # Prefetch only one small batch. Results are then persisted/checkpointed
        # one by one by the main loop; a crash can lose at most this batch's
        # uncommitted responses, never the whole multi-year acquisition.
        if query_date not in fetched_by_date:
            batch = [query_date]
            for _ in range(batch_size - 1):
                try:
                    batch.append(next(pending_iter))
                except StopIteration:
                    break
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                fetched_by_date.update(zip(batch, executor.map(fetch_one, batch)))
        return fetched_by_date.pop(query_date)

    for query_date in dates:
        prior = task_state.get(query_date, {})
        if prior.get("status") in {"candidate_rows_acquired", "empty_response_acquired"}:
            counts["skipped_completed"] += 1
            tasks.append({**prior, "query_date": query_date, "status": "skipped_completed", "completed_status": prior.get("status")})
            continue
        if max_tasks is not None and processed_this_run >= max_tasks:
            break

        error, result, response, response_received, attempts = get_fetched(query_date)
        captured = datetime.now(timezone.utc).isoformat()
        task = {"query_date": query_date, "attempts": attempts, "captured_at": captured}
        if not response_received:
            task.update(status="failed" if error else "empty_unverified", error=error, row_count=0,
                        response_type=type(response).__name__ if response is not None else "None",
                        empty_semantics="no verifiable provider payload")
            if error:
                counts["failed"] += 1
            else:
                counts["empty_unverified"] += 1
        elif not result:
            # The request completed and returned a parseable empty payload. Record
            # acquisition success without claiming the provider proves zero events.
            task.update(status="empty_response_acquired", row_count=0,
                        response_type=type(response).__name__,
                        response_columns=list(getattr(response, "columns", [])),
                        empty_semantics="provider returned an empty payload; zero-event meaning is NOT verified")
            counts["empty_response_acquired"] += 1
        else:
            raw_lines = []
            for source_record in result:
                row_hash = hashlib.sha256(
                    json.dumps(source_record, ensure_ascii=False, sort_keys=True, default=str).encode()
                ).hexdigest()
                source_record_id = f"historical_suspension_resumption:{row_hash}"
                raw_lines.append(json.dumps({
                    "dataset_id": "historical_suspension_resumption",
                    "source_record_id": source_record_id,
                    "query_date": query_date,
                    "source": {"name": "AkShare.stock_tfp_em", "provider": "AkShare", "endpoint": "stock_tfp_em", "pagination_supported": True, "pagination_strategy": "AkShare internally loops pageNumber=1..result.pages with pageSize=500"},
                    "captured_at": captured,
                    "source_record": source_record,
                    "source_record_sha256": row_hash,
                }, ensure_ascii=False, default=str))
                event_date, event_date_field = extract_event_date(source_record)
                normalized_item = {
                    "dataset_id": "historical_suspension_resumption",
                    "source_record_id": source_record_id,
                    "query_date": query_date,
                    "query_dates": [query_date],
                    "event_date": event_date,
                    "event_date_basis": event_date_field,
                    "event_type": "suspension_resumption_candidate",
                    "source": "AkShare.stock_tfp_em",
                    "source_record": source_record,
                    "row_sha256": row_hash,
                    "report_period": None,
                    "source_public_at": "UNKNOWN",
                    "known_at": captured,
                    "observed_at": captured,
                    "captured_at": captured,
                }
                if row_hash in normalized_by_hash:
                    prior_dates = normalized_by_hash[row_hash].setdefault("query_dates", [])
                    if query_date not in prior_dates:
                        prior_dates.append(query_date)
                    counts["duplicate_rows_suppressed"] += 1
                else:
                    normalized_by_hash[row_hash] = normalized_item

            with raw_path.open("a", encoding="utf-8") as raw_out:
                for line in raw_lines:
                    raw_item = json.loads(line)
                    raw_key = (raw_item["query_date"], raw_item["source_record_sha256"])
                    if raw_key in raw_keys:
                        continue
                    raw_out.write(line + "\n")
                    raw_keys.add(raw_key)
                raw_out.flush()
                os.fsync(raw_out.fileno())
            # Atomically persist the globally deduplicated normalized view before checkpointing.
            normalized_tmp = normalized_path.with_suffix(normalized_path.suffix + ".tmp")
            normalized_tmp.write_text(
                "".join(json.dumps(item, ensure_ascii=False, default=str) + "\n" for item in normalized_by_hash.values()),
                encoding="utf-8",
            )
            normalized_tmp.replace(normalized_path)
            task.update(status="candidate_rows_acquired", row_count=len(result), raw_rows=len(result))
            counts["rows"] += len(result)
            counts["successful_dates"] += 1

        task_state[query_date] = task
        write_json(checkpoint_path, state)
        pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
        if pause > 0:
            time.sleep(pause)
        tasks.append(task)
        processed_this_run += 1

    persisted_raw_rows = sum(1 for line in raw_path.open("r", encoding="utf-8") if line.strip())
    persisted_normalized_rows = sum(1 for line in normalized_path.open("r", encoding="utf-8") if line.strip())
    cumulative_counts = {
        "successful_dates": sum(1 for task in task_state.values() if task.get("status") in {"candidate_rows_acquired", "empty_response_acquired"}),
        "empty_unverified_dates": sum(1 for task in task_state.values() if task.get("status") == "empty_unverified"),
        "empty_response_acquired_dates": sum(1 for task in task_state.values() if task.get("status") == "empty_response_acquired"),
        "failed_dates": sum(1 for task in task_state.values() if task.get("status") == "failed"),
        "raw_rows": persisted_raw_rows,
        "normalized_rows": persisted_normalized_rows,
        "completed_date_tasks": sum(1 for task in task_state.values() if task.get("status") in {"candidate_rows_acquired", "empty_response_acquired"}),
    }
    # The Eastmoney DATETIME query key is not itself the suspension event date
    # nor proof of an as-of snapshot. Preserve the observed relationship so that
    # future/past event dates are visible instead of silently conflated.
    query_event_date_relation = {"before_query": 0, "same_as_query": 0, "after_query": 0, "unknown": 0}
    for row in normalized_by_hash.values():
        event_value = row.get("event_date")
        if not event_value or event_value == "UNKNOWN":
            query_event_date_relation["unknown"] += 1
            continue
        try:
            event_day = datetime.strptime(str(event_value), "%Y-%m-%d").date()
        except ValueError:
            query_event_date_relation["unknown"] += 1
            continue
        query_values = row.get("query_dates") or [row.get("query_date")]
        for query_value in query_values:
            try:
                query_day = datetime.strptime(str(query_value), "%Y%m%d").date()
            except (TypeError, ValueError):
                query_event_date_relation["unknown"] += 1
                continue
            if event_day < query_day:
                query_event_date_relation["before_query"] += 1
            elif event_day == query_day:
                query_event_date_relation["same_as_query"] += 1
            else:
                query_event_date_relation["after_query"] += 1

    manifest = {
        "contract_version": "CONTRACT-v1",
        "acceptance_tier": "T2_CORPORATE_CONTEXT",
        "acceptance_policy": {
            "purpose": "supporting market-state context for company research; not a core company-fact evidence source",
            "required": ["source attribution", "explicit event date when present in provider row", "raw response archive", "deduplication", "checkpoint resume", "failure and empty-response distinction", "manifest and SHA256"],
            "not_required": ["strict first-publication PIT timestamp from this third-party endpoint", "daily exchange-by-exchange price reconciliation", "invented event dates when provider fields are absent"],
            "publication_time_policy": "source_public_at and known_at may remain UNKNOWN; observed_at records local collection time and must not be represented as first-publication time",
            "coverage_policy": "sampled date windows are useful operational coverage only and do not certify full historical coverage"
        },
        "dataset_id": "historical_suspension_resumption",
        "source": "AkShare.stock_tfp_em",
        "source_endpoint_pagination": "provider_managed_page_loop; AkShare loops pageNumber=1..result.pages with pageSize=500 for each requested date; historical date enumeration remains collector responsibility",
        "query_semantics": "The Eastmoney DATETIME filter is a query key, not a verified historical snapshot timestamp; event_date is read only from provider event fields.",
        "query_event_date_relation": query_event_date_relation,
        "coverage_model": "provider_response_per_explicit_query_date",
        "coverage_scope": "full response for each explicitly queried date only; NOT complete historical coverage",
        "sampled_years": sorted({d[:4] for d in dates}),
        "sampled_dates": dates,
        "resumed": resumed,
        "skipped_completed_count": counts["skipped_completed"],
        "processed_this_run": processed_this_run,
        "requested_dates": dates,
        "requested_start": min(dates),
        "requested_end": max(dates),
        "page_count": None,
        "retry_policy": {"max_attempts_per_run": retries, "backoff_seconds": "linear: sleep_seconds * attempt"},
        "pagination_note": "AkShare internally fetches every Eastmoney page for each requested date (pageSize=500, pageNumber=1..result.pages). The collector checkpoints by date window; full historical coverage still requires explicit date-range enumeration.",
        "tasks": tasks,
        "counts": counts,
        "run_counts": counts,
        "cumulative_counts": cumulative_counts,
        "normalized_unique_row_count": len(normalized_by_hash),
        "normalized_deduplication_key": "source_record_sha256_global_across_query_dates",
        "persisted_raw_rows": persisted_raw_rows,
        "persisted_normalized_rows": persisted_normalized_rows,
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
            "Provider DATETIME query key is not a verified as-of snapshot; event dates may fall before or after the query key and are recorded separately.",
            "Each date query is internally paginated by AkShare; only explicitly requested date windows are covered, not a full-history guarantee.",
            "Multi-year sampled dates are spot checks only and cannot establish continuous historical coverage.",
            "A normally returned empty payload is recorded as empty_response_acquired (request completed, zero-event semantics unverified); a None/unverifiable payload remains empty_unverified and is retried.",
            "Original publication time and known_at remain UNKNOWN; observed_at is collection time, not first-publication time.",
            "Rows without an explicit provider event-date field remain UNKNOWN and must not inherit query_date.",
            "Exchange-source reconciliation and normalized event-interval construction are incomplete; this supporting dataset is not strict-PIT evidence.",
        ],
    }
    # CONTRACT-v2 manifest adapter: preserve the real sampled scope while exposing
    # the common 33-domain evidence shape. No sampled window is promoted to full history.
    manifest["contract_version"] = "CONTRACT-v2"
    manifest["coverage"] = {
        "complete": False,
        "limitations": [
            "Only explicitly queried date windows are covered; continuous historical completeness is not established.",
            "AkShare internally paginates each date query; the collector does not yet automatically enumerate every historical date.",
        ],
    }
    manifest["parameters"] = {
        "requested_dates": dates,
        "retries": retries,
        "resume": resume,
        "max_tasks": max_tasks,
    }
    manifest["collector_entrypoint"] = "collector_entrypoint.py"
    manifest["source"] = {
        "name": "AkShare.stock_tfp_em",
        "provider": "AkShare",
        "endpoint": "stock_tfp_em",
        "pagination_supported": True,
        "pagination_strategy": "AkShare internally loops pageNumber=1..result.pages with pageSize=500",
    }
    manifest["time_window"] = {"start": min(dates), "end": max(dates)}
    manifest["files"] = {
        "raw": {"path": raw_path.name, "sha256": digest(raw_path)},
        "normalized": {"path": normalized_path.name, "sha256": digest(normalized_path)},
    }
    manifest["primary_key_fields"] = ["row_sha256"]
    manifest["timestamp_limitations"] = [
        "The provider does not supply verified first-publication time or system-known time.",
        "source_public_at and known_at remain UNKNOWN; observed_at/captured_at record collection time only.",
    ]
    manifest["counts"]["duplicate_primary_keys"] = 0
    manifest["pagination"] = {
        "mode": "date_window",
        "resumed": resumed,
        "resume_verified": resumed,
        "checkpoint": {"path": checkpoint_path.name, "sha256": digest(checkpoint_path)},
        "resume_scope": "cross-run completed date tasks are skipped; failed/empty tasks are retried",
    }
    run_id = os.environ.get("GITHUB_RUN_ID")
    forced_kill_resume = (
        os.environ.get("COLLECTOR_FORCED_KILL_RESUME_CONFIRMED") == "1"
        and resumed and counts["skipped_completed"] > 0
    )
    manifest["run_id"] = run_id or "UNKNOWN"
    manifest["created_at"] = manifest["captured_at"]
    manifest["tests"] = {
        "unit_tests_passed": os.environ.get("COLLECTOR_UNIT_TESTS_PASSED") == "1",
        "unit_test_run_id": run_id if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED") == "1" else None,
        "live_api_passed": (
            cumulative_counts["successful_dates"] > 0
            and cumulative_counts["failed_dates"] == 0
            and cumulative_counts["empty_unverified_dates"] == 0
        ),
        "live_run_id": run_id if cumulative_counts["successful_dates"] > 0 else None,
        "forced_kill_resume_passed": forced_kill_resume,
        "forced_kill_resume_run_id": run_id if forced_kill_resume else None,
    }
    entrypoint_copy = output_dir / "collector_entrypoint.py"
    entrypoint_copy.write_text(Path(__file__).read_text(encoding="utf-8"), encoding="utf-8")
    write_json(output_dir / "manifest.json", manifest)
    return manifest


def annotate_requested_range_coverage(
    result: dict[str, Any],
    dates: list[str],
    start_date: str,
    end_date: str,
    calendar_source: str,
) -> dict[str, Any]:
    """Separate successful date-query execution from verified event coverage.

    A provider may return a parseable empty payload for a date. That is a
    completed request, but it is not evidence that the source has zero events
    or that the event history is complete.
    """
    requested_count = len(dates)
    task_rows = result.get("tasks", [])
    def effective_status(task: dict[str, Any]) -> str | None:
        return task.get("completed_status") if task.get("status") == "skipped_completed" else task.get("status")
    completed_statuses = {"candidate_rows_acquired", "empty_response_acquired"}
    completed_tasks = [task for task in task_rows if effective_status(task) in completed_statuses]
    requests_complete = len(task_rows) == requested_count and len(completed_tasks) == requested_count
    coverage = result.setdefault("coverage", {})
    coverage["calendar_dates_enumerated"] = requested_count
    # Lifetime checkpoint totals may include dates outside this requested range.
    coverage["date_requests_completed"] = len(completed_tasks)
    coverage["empty_response_acquired_dates"] = sum(1 for task in task_rows if effective_status(task) == "empty_response_acquired")
    coverage["request_execution_complete"] = bool(requests_complete)
    # The shared validator reserves coverage.complete for verified data
    # coverage. Request execution is reported separately and never promotes
    # event-level coverage to complete.
    coverage["complete"] = False
    coverage["event_coverage_verified"] = False
    coverage["semantics"] = (
        "coverage.complete remains false because event-level completeness is unverified; "
        "request_execution_complete only means every enumerated date request returned a parseable payload"
    )
    limitations = [
        "Provider empty payloads are recorded as empty_response_acquired; they do not verify that the date had zero events.",
        "Successful date requests do not establish event-level completeness or whole-market full-history coverage.",
    ]
    if not requests_complete:
        limitations.append(
            "The enumerated interval still has failed, unverifiable, or pending date requests; resume the checkpoint."
        )
    coverage["limitations"] = limitations
    result["coverage_model"] = "provider_trading_calendar_enumerated_range"
    result["calendar_source"] = calendar_source
    result["time_window"] = {"start": normalize_date(start_date), "end": normalize_date(end_date)}
    result["requested_range_requests_completed"] = bool(requests_complete)
    # Never promote provider request completion into event-history verification.
    result["requested_range_coverage_verified"] = False
    result["event_coverage_verified"] = False
    result["full_history_coverage_verified"] = False
    coverage["scope"] = "requested trading-date interval only; request execution is not event-level or whole-market full-history certification"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dates-file", type=Path, default=None)
    parser.add_argument("--start-date", help="Enumerate every trading date in YYYYMMDD/YYYY-MM-DD range")
    parser.add_argument("--end-date", help="Inclusive end date; requires --start-date")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/suspension-resumption"))
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep-seconds", type=float, default=1.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--workers", type=int, default=4, help="bounded concurrent date requests (1-6)")
    parser.add_argument("--max-tasks", type=int, default=None)
    args = parser.parse_args()
    try:
        if args.start_date or args.end_date:
            if not (args.start_date and args.end_date) or args.dates_file:
                raise ValueError("provide both --start-date and --end-date, without --dates-file")
            akshare = importlib.import_module("akshare")
            calendar_api = getattr(akshare, "calendar_trade_date_hist_sina", None)
            if calendar_api is None:
                raise RuntimeError("当前 AkShare 缺少 calendar_trade_date_hist_sina，不能可靠枚举交易日")
            calendar = calendar_api()
            dates = enumerate_trading_dates(args.start_date, args.end_date, calendar)
            coverage_mode = "provider_trading_calendar_enumerated_range"
            coverage_start, coverage_end = normalize_date(args.start_date), normalize_date(args.end_date)
            calendar_source = "AkShare.calendar_trade_date_hist_sina"
        else:
            if not args.dates_file:
                raise ValueError("provide --dates-file or both --start-date and --end-date")
            dates = [
                line.strip() for line in args.dates_file.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            coverage_mode = "provider_response_per_explicit_query_date"
            coverage_start = coverage_end = None
            calendar_source = None
        result = collect(
            dates, args.output_dir, retries=args.retries, sleep_seconds=args.sleep_seconds,
            resume=args.resume, max_tasks=args.max_tasks,
        )
        if coverage_start:
            result = annotate_requested_range_coverage(
                result, dates, coverage_start, coverage_end, calendar_source
            )
            write_json(args.output_dir / "manifest.json", result)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
