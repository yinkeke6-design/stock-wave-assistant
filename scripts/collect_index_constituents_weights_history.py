#!/usr/bin/env python3
"""Archive CSI index constituent and weight snapshots from AkShare with durable resume."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def read_codes(path):
    xs = sorted(set(
        x.strip() for x in Path(path).read_text(encoding="utf-8-sig").splitlines()
        if x.strip() and not x.lstrip().startswith("#")
    ))
    if not xs:
        raise ValueError("index code file is empty")
    return xs


def rows_of(value):
    if value is None or (hasattr(value, "empty") and value.empty):
        return []
    if hasattr(value, "to_dict"):
        return value.to_dict(orient="records")
    if isinstance(value, list):
        return [dict(v) for v in value]
    raise TypeError("unsupported response: " + type(value).__name__)


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with temp.open("wb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def collect(index_codes, outdir, providers=None, retries=3, sleep_seconds=1.0):
    if not index_codes:
        raise ValueError("index_codes required")
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if providers is None:
        ak = importlib.import_module("akshare")
        providers = {
            "constituents": ak.index_stock_cons_csindex,
            "weights": ak.index_stock_cons_weight_csindex,
        }
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    data = outdir / "index_constituents_weights.jsonl"
    checkpoint_path = outdir / "collector_state.json"
    data.touch(exist_ok=True)
    if checkpoint_path.is_file():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("schema_version") != 1 or not isinstance(checkpoint.get("completed_tasks"), list):
            raise ValueError("invalid index-constituents checkpoint; refusing unsafe restart")
    else:
        checkpoint = {"schema_version": 1, "completed_tasks": []}
        atomic_json(checkpoint_path, checkpoint)

    completed = set(checkpoint.get("completed_tasks", []))
    existing_ids = {
        str(row.get("source_record_id"))
        for line in data.read_text(encoding="utf-8").splitlines() if line.strip()
        for row in [json.loads(line)]
        if row.get("source_record_id")
    }
    tasks = []
    counts = {"rows": 0, "new_rows": 0, "duplicate_rows": 0, "empty_unverified": 0, "failed": 0, "skipped_completed": 0}
    with data.open("a", encoding="utf-8") as out:
        for code in sorted(set(index_codes)):
            for kind, fn in providers.items():
                task_key = f"{code}:{kind}"
                if task_key in completed:
                    tasks.append({"task_id": task_key, "index_code": code, "feed": kind, "status": "skipped_completed"})
                    counts["skipped_completed"] += 1
                    continue
                result = None
                error = None
                attempts = 0
                for attempts in range(1, retries + 1):
                    try:
                        result = rows_of(fn(symbol=code))
                        break
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"
                        if attempts < retries:
                            time.sleep(sleep_seconds * attempts)
                task = {"task_id": task_key, "index_code": code, "feed": kind, "attempts": attempts}
                if result is None:
                    task.update(status="failed", error=error)
                    counts["failed"] += 1
                elif not result:
                    task.update(status="empty_unverified", row_count=0)
                    counts["empty_unverified"] += 1
                else:
                    captured = datetime.now(timezone.utc).isoformat()
                    new_rows = duplicates = 0
                    for row in result:
                        canonical = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
                        record_id = hashlib.sha256((code + "\0" + kind + "\0" + canonical).encode("utf-8")).hexdigest()
                        if record_id in existing_ids:
                            duplicates += 1
                            continue
                        out.write(json.dumps({
                            "dataset_id": "historical_index_constituents_weights",
                            "source_record_id": record_id,
                            "index_code": code,
                            "feed": kind,
                            "source_date": row.get("日期"),
                            "first_public_at": None,
                            "known_at": None,
                            "captured_at": captured,
                            "source": "AkShare." + fn.__name__,
                            "source_record": row,
                        }, ensure_ascii=False, default=str) + "\n")
                        existing_ids.add(record_id)
                        new_rows += 1
                    out.flush()
                    os.fsync(out.fileno())
                    completed.add(task_key)
                    checkpoint = {
                        "schema_version": 1,
                        "completed_tasks": sorted(completed),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                    atomic_json(checkpoint_path, checkpoint)
                    pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
                    if pause > 0:
                        time.sleep(pause)
                    task.update(status="candidate_rows_acquired", row_count=len(result), new_rows=new_rows, duplicate_rows=duplicates)
                    counts["rows"] += len(result)
                    counts["new_rows"] += new_rows
                    counts["duplicate_rows"] += duplicates
                tasks.append(task)

    manifest = {
        "dataset_id": "historical_index_constituents_weights",
        "sources": ["AkShare.index_stock_cons_csindex", "AkShare.index_stock_cons_weight_csindex"],
        "index_codes": sorted(set(index_codes)),
        "tasks": tasks,
        "counts": counts,
        "data_file": data.name,
        "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "pagination": {
            "mode": "snapshot",
            "pages_fetched": max(1, len(tasks)),
            "resumed": counts["skipped_completed"] > 0,
            "resume_verified": counts["skipped_completed"] > 0,
        },
        "strict_pit_ready": False,
        "first_public_at": None,
        "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "These interfaces provide provider snapshots; returned date is retained but not asserted as first-public timestamp.",
            "A current snapshot does not reconstruct historical constituents/weights before the provider makes them available.",
            "Repeated scheduled snapshots are required for forward PIT history; original index notices and effective dates must be reconciled.",
            "Empty responses are empty_unverified and remain retryable.",
        ],
    }
    (outdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-codes-file", required=True)
    parser.add_argument("--output-dir", default="artifacts/index-constituents")
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()
    try:
        result = collect(read_codes(args.index_codes_file), args.output_dir, retries=args.retries)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
