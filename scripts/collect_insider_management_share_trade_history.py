#!/usr/bin/env python3
"""Collect insider/management share-trade history candidates via AkShare/THS.

Both management and shareholder change feeds are retained separately. Provider
coverage and announcement-time semantics must be validated before strict PIT.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

FEEDS = (
    ("management", "stock_management_change_ths"),
    ("shareholder", "stock_shareholder_change_ths"),
)


def read_codes(path: Path) -> list[str]:
    codes = sorted(set(x.strip() for x in path.read_text(encoding="utf-8-sig").splitlines()
                       if x.strip() and not x.lstrip().startswith("#")))
    if not codes:
        raise ValueError("security code file is empty")
    invalid = [x for x in codes if not x.isdigit() or len(x) not in (5, 6)]
    if invalid:
        raise ValueError(f"invalid security codes: {invalid[:5]}")
    return codes


def records(frame: Any) -> list[dict[str, Any]]:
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



def persist_checkpoint(path: Path, checkpoint: dict) -> None:
    """Atomically persist retryable task state before and after each provider call."""
    temp = path.with_name(path.name + ".tmp")
    payload = (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\\n").encode("utf-8")
    with temp.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def collect(codes: list[str], output_dir: Path,
            providers: tuple[tuple[str, Callable[..., Any]], ...] | None = None,
            retries: int = 3, sleep_seconds: float = 1.0) -> dict[str, Any]:
    if not codes:
        raise ValueError("at least one security code is required")
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if providers is None:
        ak = importlib.import_module("akshare")
        providers = tuple((kind, getattr(ak, fn)) for kind, fn in FEEDS)
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "insider_management_share_trades.jsonl"
    checkpoint_path = output_dir / "collector_state.json"
    data_path.touch(exist_ok=True)
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    else:
        checkpoint = {"completed_tasks": [], "resume_count": 0}
        persist_checkpoint(checkpoint_path, checkpoint)
    completed = set(checkpoint.get("completed_tasks", []))
    if os.environ.get("COLLECTOR_FORCED_KILL_RESUME_CONFIRMED") == "1":
        checkpoint["resume_count"] = int(checkpoint.get("resume_count", 0)) + 1
        persist_checkpoint(checkpoint_path, checkpoint)
    existing_keys = set()
    for line in data_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        record = item.get("source_record", {})
        digest = hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
        existing_keys.add(f"{item.get('security_code')}|{item.get('feed')}|{digest}")

    tasks, counts = [], {"rows": 0, "new_rows": 0, "duplicate_rows": 0,
                         "empty_unverified": 0, "failed": 0, "skipped_completed": 0}
    with data_path.open("a", encoding="utf-8") as out:
        for code in sorted(set(codes)):
            for kind, provider in providers:
                task_key = f"{code}:{kind}"
                if task_key in completed:
                    tasks.append({"security_code": code, "feed": kind, "status": "skipped_completed"})
                    counts["skipped_completed"] += 1
                    continue
                result, error, attempt = None, None, 0
                checkpoint["in_progress_task"] = {"task_id": task_key, "security_code": code, "feed": kind}
                checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
                persist_checkpoint(checkpoint_path, checkpoint)
                for attempt in range(1, retries + 1):
                    try:
                        result = records(provider(symbol=code))
                        break
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"
                        if attempt < retries:
                            time.sleep(sleep_seconds * attempt)
                captured = datetime.now(timezone.utc).isoformat()
                task = {"security_code": code, "feed": kind, "attempts": attempt}
                if result is None:
                    task.update(status="failed", error=error)
                    counts["failed"] += 1
                elif not result:
                    task.update(status="empty_unverified", row_count=0)
                    counts["empty_unverified"] += 1
                else:
                    new_rows, duplicates = 0, 0
                    for row in result:
                        digest = hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
                        key = f"{code}|{kind}|{digest}"
                        if key in existing_keys:
                            duplicates += 1
                            continue
                        out.write(json.dumps({
                            "security_code": code, "feed": kind,
                            "captured_at": captured,
                            "source_function": getattr(provider, "__name__", kind),
                            "source_record": row
                        }, ensure_ascii=False, default=str) + "\n")
                        existing_keys.add(key)
                        new_rows += 1
                    out.flush()
                    os.fsync(out.fileno())
                    completed.add(task_key)
                    checkpoint["completed_tasks"] = sorted(completed)
                    persist_checkpoint(checkpoint_path, checkpoint)
                    pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
                    if pause > 0:
                        time.sleep(pause)
                    task.update(status="candidate_rows_acquired", row_count=len(result),
                                new_rows=new_rows, duplicate_rows=duplicates)
                    counts["rows"] += len(result)
                    counts["new_rows"] += new_rows
                    counts["duplicate_rows"] += duplicates
                tasks.append(task)
                checkpoint["in_progress_task"] = None
                checkpoint["last_attempt"] = {"task_id": task_key, "status": task["status"], "attempts": attempt}
                checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
                persist_checkpoint(checkpoint_path, checkpoint)
    manifest = {
        "dataset_id": "insider_management_share_trade_history",
        "sources": ["AkShare.stock_management_change_ths", "AkShare.stock_shareholder_change_ths"],
        "requested_codes": sorted(set(codes)), "tasks": tasks, "counts": counts,
        "completed_task_count": len(completed),
        "data_file": data_path.name, "data_sha256": sha256(data_path),
        "checkpoint_file": checkpoint_path.name, "checkpoint_sha256": sha256(checkpoint_path),
        "strict_pit_ready": False, "first_public_at": None, "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "THS interfaces provide per-security candidate history; coverage by code and time must be measured.",
            "Management changes and shareholder changes are distinct event classes and are not conflated.",
            "Event date is not necessarily first-publication date; announcement evidence must be linked.",
            "Empty responses are unverified, not proof of no insider/shareholder trades; empty tasks remain retryable.",
            "Shareholder transactions may not include every management/personnel transaction category."
        ]
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--codes-file", required=True, type=Path)
    p.add_argument("--output-dir", type=Path, default=Path("artifacts/insider-trades"))
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--sleep-seconds", type=float, default=1.0)
    a = p.parse_args()
    try:
        result = collect(read_codes(a.codes_file), a.output_dir,
                         retries=a.retries, sleep_seconds=a.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
