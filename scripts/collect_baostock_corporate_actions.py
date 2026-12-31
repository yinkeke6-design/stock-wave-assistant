#!/usr/bin/env python3
"""Collect BaoStock corporate dividend/distribution event records with resumable code-year checkpoints.

Empty query results are retained as queried-empty observations, never silently interpreted as
proof that no corporate action existed. This is an event-source collector, not a PIT-ready
corporate-action adjustment series.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, socket, sys, time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
import baostock as bs

def read_result(rs: Any):
    if rs.error_code != "0":
        raise RuntimeError(f"BaoStock error {rs.error_code}: {rs.error_msg}")
    fields, rows = list(rs.fields), []
    while rs.next():
        rows.append(list(rs.get_row_data()))
    return fields, rows

def login(attempts=8):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            rs = bs.login()
            if rs.error_code == "0":
                return
            last = RuntimeError(f"{rs.error_code}: {rs.error_msg}")
        except Exception as exc:
            last = exc
        try: bs.logout()
        except Exception: pass
        if attempt < attempts: time.sleep(min(5 * attempt, 30))
    raise RuntimeError(f"BaoStock login failed: {last}")

def atomic_json(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def safe_read(path: Path):
    if not path.exists(): return {}
    try: return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc: raise RuntimeError(f"Invalid checkpoint {path}: {exc}") from exc

def build_code_year_tasks(universe, start_year, end_year, shard_index, shard_count):
    if shard_count < 1 or not 0 <= shard_index < shard_count:
        raise ValueError("Invalid shard index/count")
    selected = [x for i, x in enumerate(sorted(universe, key=lambda x: x["code"]))
                if i % shard_count == shard_index]
    tasks = []
    for sec in selected:
        ipo = sec.get("ipoDate", "")
        try: first = max(start_year, int(ipo[:4])) if len(ipo) >= 4 else start_year
        except ValueError: first = start_year
        for year in range(first, end_year + 1):
            tasks.append((sec["code"], year))
    return selected, tasks

def collect(output: str, start_year: int, end_year: int, shard_index: int, shard_count: int,
            delay: float, max_securities: int = 0):
    if not (1900 <= start_year <= end_year <= date.today().year):
        raise ValueError("Invalid year range")
    if shard_count < 1 or not 0 <= shard_index < shard_count:
        raise ValueError("Invalid shard index/count")
    socket.setdefaulttimeout(30)
    root = Path(output); root.mkdir(parents=True, exist_ok=True)
    checkpoint_dir = root / "checkpoints"; checkpoint_dir.mkdir(exist_ok=True)
    checkpoint_path = root / "checkpoint.json"
    state = safe_read(checkpoint_path)
    done = set(state.get("completed_tasks", []))
    login()
    errors, observations = [], []
    try:
        fields, rows = read_result(bs.query_stock_basic())
        universe = []
        seen = set()
        for row in rows:
            item = dict(zip(fields, row))
            if item.get("type") == "1" and item.get("code") and item["code"] not in seen:
                seen.add(item["code"]); universe.append(item)
        universe, tasks = build_code_year_tasks(universe, start_year, end_year, shard_index, shard_count)
        if max_securities:
            universe = universe[:max_securities]
            allowed = {x["code"] for x in universe}
            tasks = [t for t in tasks if t[0] in allowed]
        raw_path = root / f"corporate-actions-shard-{shard_index}.jsonl.gz"
        existing = {}
        if raw_path.exists():
            with gzip.open(raw_path, "rt", encoding="utf-8") as f:
                for line in f:
                    obj = json.loads(line)
                    existing[obj["task_id"]] = obj
        queried = empty = failed = record_count = 0
        with gzip.open(raw_path, "wt", encoding="utf-8") as out:
            for obj in existing.values():
                out.write(json.dumps(obj, ensure_ascii=False) + "\n")
            for n, (code, year) in enumerate(tasks, 1):
                task_id = f"{code}:{year}:report"
                if task_id in done and task_id in existing:
                    continue
                print(f"[DIVIDEND] shard={shard_index}/{shard_count} {n}/{len(tasks)} {task_id}", flush=True)
                last = None
                for attempt in range(1, 5):
                    try:
                        flds, data = read_result(bs.query_dividend_data(code=code, year=year, yearType="report"))
                        last = None
                        break
                    except Exception as exc:
                        last = str(exc)
                        if attempt < 4:
                            try: bs.logout()
                            except Exception: pass
                            time.sleep(min(3 * attempt, 15))
                            login()
                if last:
                    failed += 1
                    errors.append({"task_id": task_id, "error": last})
                    continue
                captured_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
                payload = {
                    "task_id": task_id, "code": code, "year": year,
                    "query_type": "report", "source": "BaoStock query_dividend_data",
                    "queried_at": captured_at,
                    "status": "records" if data else "queried_empty_unverified",
                    "fields": flds, "rows": data,
                }
                line = json.dumps(payload, ensure_ascii=False)
                out.write(line + "\n"); out.flush()
                existing[task_id] = payload
                done.add(task_id); queried += 1; record_count += len(data)
                if not data: empty += 1
                atomic_json(checkpoint_path, {
                    "schema_version": 1, "shard_index": shard_index, "shard_count": shard_count,
                    "completed_tasks": sorted(done), "updated_at": captured_at
                })
                if delay: time.sleep(delay)
    finally:
        try: bs.logout()
        except Exception: pass
    inventory = []
    for p in sorted(root.glob("*")):
        if p.is_file():
            inventory.append({"path": p.name, "bytes": p.stat().st_size,
                              "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    manifest = {
        "schema_version": 1, "domain": "corporate_action_event_history",
        "source": "BaoStock query_dividend_data(code, year, yearType=report)",
        "requested_years": [start_year, end_year],
        "shard_index": shard_index, "shard_count": shard_count,
        "selected_securities": len(universe), "scheduled_code_year_tasks": len(tasks),
        "completed_tasks": len(done), "queried_this_run": queried,
        "queried_empty_unverified": empty, "failed_tasks_this_run": failed,
        "records_this_run": record_count, "errors": errors,
        "strict_pit_ready": False,
        "limitations": [
            "BaoStock report-year query is not a complete exchange-original corporate-action archive.",
            "Empty responses are unverified, not proof of no corporate action.",
            "The provider does not supply a verified first-public timestamp for every row; strict PIT is false.",
            "Dividend proposal, approval, implementation and ex-date semantics must be normalized separately.",
            "Universe completeness including delisted securities requires independent exchange reconciliation."
        ],
        "file_inventory": inventory
    }
    atomic_json(root / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 1 if errors else 0

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="corporate-actions-output")
    p.add_argument("--start-year", type=int, default=1990)
    p.add_argument("--end-year", type=int, default=date.today().year)
    p.add_argument("--shard-index", type=int, default=0)
    p.add_argument("--shard-count", type=int, default=20)
    p.add_argument("--delay", type=float, default=0.15)
    p.add_argument("--max-securities", type=int, default=0, help="Optional smoke-test cap; 0 means all shard securities")
    a = p.parse_args()
    if a.delay < 0: p.error("--delay must be nonnegative")
    return collect(a.output, a.start_year, a.end_year, a.shard_index, a.shard_count, a.delay, a.max_securities)

if __name__ == "__main__":
    sys.exit(main())
