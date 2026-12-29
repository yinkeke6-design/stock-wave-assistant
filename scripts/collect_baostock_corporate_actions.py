#!/usr/bin/env python3
"""Collect BaoStock corporate dividend/distribution event records with resumable code-year checkpoints.

Empty query results are retained as queried-empty observations, never silently interpreted as
proof that no corporate action existed. This is an event-source collector, not a PIT-ready
corporate-action adjustment series.
"""
from __future__ import annotations
import argparse, gzip, hashlib, io, json, os, socket, sys, time, shutil
from datetime import date, datetime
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

def atomic_bytes(path: Path, payload: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    try:
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass


def atomic_json(path: Path, obj):
    atomic_bytes(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def task_chunk_bytes(payload):
    line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as stream:
        stream.write(line)
    return buffer.getvalue()


def task_chunk_path(root: Path, task_id: str) -> Path:
    key = hashlib.sha256(task_id.encode("utf-8")).hexdigest()
    return root / "chunks" / f"{key}.jsonl.gz"


def contained_task_chunk_path(root: Path, value: str) -> Path | None:
    root = root.resolve()
    if not isinstance(value, str) or not value:
        return None
    path = (root / value).resolve()
    return path if root in path.parents else None

def verify_task_chunks(root: Path, state: dict):
    chunks = state.get("task_chunks", {})
    if not isinstance(chunks, dict):
        chunks = {}
    completed = set()
    invalid = []
    for task_id, item in list(chunks.items()):
        if not isinstance(item, dict) or not isinstance(item.get("file"), str):
            invalid.append(task_id)
            continue
        path = contained_task_chunk_path(root, item["file"])
        if path is None or not path.is_file():
            invalid.append(task_id)
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item.get("sha256"):
            invalid.append(task_id)
            continue
        completed.add(task_id)
    for task_id in invalid:
        chunks.pop(task_id, None)
    state["task_chunks"] = chunks
    state["completed_tasks"] = sorted(completed)
    return chunks, completed, invalid


def migrate_legacy_archive(root: Path, raw_path: Path, state: dict):
    """Recover legacy completed tasks only when their old gzip artifact is readable."""
    if state.get("task_chunks") or not state.get("completed_tasks"):
        return
    if not raw_path.is_file():
        state["completed_tasks"] = []
        return
    chunks = {}
    try:
        with gzip.open(raw_path, "rt", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                payload = json.loads(line)
                task_id = payload.get("task_id")
                if not isinstance(task_id, str) or task_id not in set(state.get("completed_tasks", [])):
                    continue
                encoded = task_chunk_bytes(payload)
                path = task_chunk_path(root, task_id)
                atomic_bytes(path, encoded)
                chunks[task_id] = {
                    "file": str(path.relative_to(root)),
                    "sha256": hashlib.sha256(encoded).hexdigest(),
                    "status": payload.get("status"),
                    "row_count": len(payload.get("rows", [])),
                }
    except Exception:
        state["completed_tasks"] = []
        state["task_chunks"] = {}
        return
    state["task_chunks"] = chunks
    state["completed_tasks"] = sorted(chunks)


def rebuild_raw_archive(root: Path, raw_path: Path, task_chunks: dict):
    tmp = raw_path.with_name(raw_path.name + ".tmp")
    with tmp.open("wb") as raw_stream:
        with gzip.GzipFile(fileobj=raw_stream, mode="wb", mtime=0) as archive:
            for task_id in sorted(task_chunks):
                entry = task_chunks[task_id]
                chunk_path = contained_task_chunk_path(root, entry["file"])
                if chunk_path is None or not chunk_path.is_file():
                    raise RuntimeError(f"task chunk path missing or outside archive root: {task_id}")
                if hashlib.sha256(chunk_path.read_bytes()).hexdigest() != entry["sha256"]:
                    raise RuntimeError(f"task chunk hash mismatch: {task_id}")
                with gzip.open(chunk_path, "rt", encoding="utf-8") as chunk:
                    archive.write(chunk.read().encode("utf-8"))
        raw_stream.flush()
        os.fsync(raw_stream.fileno())
    os.replace(tmp, raw_path)
    try:
        directory_fd = os.open(raw_path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass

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
            delay: float, max_securities: int = 0, contract_artifact_root: str | None = None):
    if not (1900 <= start_year <= end_year <= date.today().year):
        raise ValueError("Invalid year range")
    if shard_count < 1 or not 0 <= shard_index < shard_count:
        raise ValueError("Invalid shard index/count")
    socket.setdefaulttimeout(float(os.environ.get("BAOSTOCK_SOCKET_TIMEOUT_SECONDS", "30")))
    root = Path(output)
    root.mkdir(parents=True, exist_ok=True)
    (root / "chunks").mkdir(exist_ok=True)
    checkpoint_path = root / "checkpoint.json"
    raw_path = root / f"corporate-actions-shard-{shard_index}.jsonl.gz"
    state = safe_read(checkpoint_path)
    if state and (state.get("shard_index") != shard_index or state.get("shard_count") != shard_count):
        raise RuntimeError("checkpoint shard identity mismatch; refusing unsafe resume")
    migrate_legacy_archive(root, raw_path, state)
    task_chunks, done, invalid_chunks = verify_task_chunks(root, state)
    state = {
        "schema_version": 1, "shard_index": shard_index, "shard_count": shard_count,
        "completed_tasks": sorted(done), "task_chunks": task_chunks,
        "recovered_invalid_chunks": invalid_chunks,
        "updated_at": state.get("updated_at", date.today().isoformat()),
    }
    # Always persist an initial checkpoint, including runs where every query fails.
    atomic_json(checkpoint_path, state)

    login(attempts=int(os.environ.get("BAOSTOCK_LOGIN_ATTEMPTS", "8")))
    errors = []
    try:
        fields, rows = read_result(bs.query_stock_basic())
        universe = []
        seen = set()
        for row in rows:
            item = dict(zip(fields, row))
            if item.get("type") == "1" and item.get("code") and item["code"] not in seen:
                seen.add(item["code"])
                universe.append(item)
        universe, tasks = build_code_year_tasks(universe, start_year, end_year, shard_index, shard_count)
        if max_securities:
            universe = universe[:max_securities]
            allowed = {item["code"] for item in universe}
            tasks = [task for task in tasks if task[0] in allowed]

        queried = empty = failed = record_count = 0
        for n, (code, year) in enumerate(tasks, 1):
            task_id = f"{code}:{year}:report"
            if task_id in done:
                continue
            print(f"[DIVIDEND] shard={shard_index}/{shard_count} {n}/{len(tasks)} {task_id}", flush=True)
            last = None
            for attempt in range(1, 5):
                try:
                    result_fields, data = read_result(bs.query_dividend_data(code=code, year=year, yearType="report"))
                    last = None
                    break
                except Exception as exc:
                    last = str(exc)
                    if attempt < 4:
                        try:
                            bs.logout()
                        except Exception:
                            pass
                        time.sleep(min(3 * attempt, 15))
                        login()
            if last:
                failed += 1
                errors.append({"task_id": task_id, "error": last})
                continue

            captured_at = datetime.now().astimezone().isoformat()
            payload = {
                "task_id": task_id, "code": code, "year": year,
                "query_type": "report", "source": "BaoStock query_dividend_data",
                "queried_at": captured_at,
                "status": "records" if data else "queried_empty_unverified",
                "fields": result_fields, "rows": data,
            }
            encoded = task_chunk_bytes(payload)
            chunk_path = task_chunk_path(root, task_id)
            atomic_bytes(chunk_path, encoded)
            task_chunks[task_id] = {
                "file": str(chunk_path.relative_to(root)),
                "sha256": hashlib.sha256(encoded).hexdigest(),
                "status": payload["status"],
                "row_count": len(data),
                "captured_at": captured_at,
            }
            done.add(task_id)
            queried += 1
            record_count += len(data)
            if not data:
                empty += 1
            # The immutable per-task chunk is durable before checkpoint completion.
            atomic_json(checkpoint_path, {
                "schema_version": 1, "shard_index": shard_index, "shard_count": shard_count,
                "completed_tasks": sorted(done), "task_chunks": task_chunks,
                "updated_at": captured_at,
            })
            if delay:
                time.sleep(delay)
    finally:
        try:
            bs.logout()
        except Exception:
            pass

    # Rebuild the compressed aggregate from verified immutable task chunks.
    rebuild_raw_archive(root, raw_path, task_chunks)
    inventory = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(".tmp"):
            inventory.append({
                "path": str(path.relative_to(root)),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            })
    manifest = {
        "schema_version": 1, "domain": "corporate_action_event_history",
        "source": "BaoStock query_dividend_data(code, year, yearType=report)",
        "requested_years": [start_year, end_year],
        "shard_index": shard_index, "shard_count": shard_count,
        "selected_securities": len(universe), "scheduled_code_year_tasks": len(tasks),
        "completed_tasks": len(done), "queried_this_run": queried,
        "queried_empty_unverified": empty, "failed_tasks_this_run": failed,
        "records_this_run": record_count, "errors": errors,
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "strict_pit_ready": False,
        "limitations": [
            "BaoStock report-year query is not a complete exchange-original corporate-action archive.",
            "Empty responses are unverified, not proof of no corporate action.",
            "The provider does not supply a verified first-public timestamp for every row; strict PIT is false.",
            "Dividend proposal, approval, implementation and ex-date semantics must be normalized separately.",
            "Universe completeness including delisted securities requires independent exchange reconciliation.",
            "Each task is stored as an immutable gzip chunk; the aggregate archive is rebuilt from hash-verified chunks after resume.",
        ],
        "file_inventory": inventory,
    }
    atomic_json(root / "manifest.json", manifest)
    if contract_artifact_root is not None:
        package_root=Path(contract_artifact_root)/"corporate_action_event_history"
        (package_root/"task-evidence").mkdir(parents=True,exist_ok=True)
        raw_rows=[]; normalized_rows=[]; task_manifest=[]
        for task_id,entry in sorted(task_chunks.items()):
            chunk_path=contained_task_chunk_path(root,entry.get("file"))
            if chunk_path is None or not chunk_path.is_file():
                continue
            with gzip.open(chunk_path,"rt",encoding="utf-8") as stream:
                payload=json.loads(stream.read())
            task_code=str(payload.get("code") or "")
            task_year=int(payload.get("year") or 0)
            captured_at=payload.get("queried_at")
            records=payload.get("rows") or []
            for index,record in enumerate(records):
                source_record=dict(zip(payload.get("fields") or [],record)) if isinstance(record,list) else record
                canonical=json.dumps(source_record,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":"))
                source_record_id=hashlib.sha256((task_id+"\0"+canonical).encode("utf-8")).hexdigest()
                raw_rows.append({
                    "dataset_id":"corporate_action_event_history","source_record_id":source_record_id,
                    "task_id":task_id,"code":task_code,"year":task_year,
                    "captured_at":captured_at,"source_record":source_record
                })
                normalized_rows.append({
                    "dataset_id":"corporate_action_event_history","source_record_id":source_record_id,
                    "security_code":task_code,"report_period":str(task_year),
                    "event_type":"dividend_allotment","source_public_at":"UNKNOWN",
                    "first_public_at":None,"known_at":None,"captured_at":captured_at,
                    "source":"BaoStock.query_dividend_data","source_record":source_record
                })
            evidence_path=package_root/"task-evidence"/(hashlib.sha256(task_id.encode("utf-8")).hexdigest()+".json")
            evidence_payload={"source_url":"https://www.baostock.com/baostock/index.php/DocIndex",
                              "dataset_id":"corporate_action_event_history","task_id":task_id,
                              "chunk_file":entry.get("file"),"chunk_sha256":entry.get("sha256"),
                              "status":entry.get("status"),"row_count":entry.get("row_count")}
            atomic_json(evidence_path,evidence_payload)
            task_manifest.append({
                "task_id":task_id,"code":task_code,"year":task_year,
                "status":"candidate_rows_acquired" if entry.get("status")=="records" else "empty_unverified",
                "row_count":entry.get("row_count",0),
                "evidence":{"path":f"task-evidence/{evidence_path.name}",
                            "sha256":hashlib.sha256(evidence_path.read_bytes()).hexdigest()}
            })
        raw_path=package_root/"raw.jsonl"; normalized_path=package_root/"normalized.jsonl"
        atomic_bytes(raw_path,b"".join(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode("utf-8")+bytes([10]) for row in raw_rows))
        atomic_bytes(normalized_path,b"".join(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode("utf-8")+bytes([10]) for row in normalized_rows))
        package_checkpoint=package_root/"checkpoint.json"
        shutil.copyfile(checkpoint_path,package_checkpoint)
        shutil.copyfile(Path(__file__),package_root/"collector.py")
        run_id=os.environ.get("GITHUB_RUN_ID")
        coverage_path=package_root/"coverage-evidence.json"
        atomic_json(coverage_path,{"dataset_id":"corporate_action_event_history",
            "source":"AkShare.stock_fhps_em (Eastmoney RPT_SHAREBONUS_DET)",
            "requested_report_periods":sorted(set(report_periods)),
            "queried_periods":sorted(snapshots),
            "queried_task_statuses":[{"report_period":t.get("task_id"),"status":t.get("status")} for t in tasks],
            "coverage_complete":False,
            "limitations":["Bounded report-period sample; not all corporate action types or full issuer history.",
                           "Date-only source announcement fields do not establish first-public timestamp.",
                           "Empty responses are unverified and retryable."]})
        package_manifest={
            "schema":"longxing.collector-contract.v2","contract_version":"v2",
            "dataset_id":"corporate_action_event_history","acceptance_tier":"T2_CORPORATE_CONTEXT",
            "run_id":run_id,
            "collector_entrypoint":{"path":"collector.py","sha256":hashlib.sha256((package_root/"collector.py").read_bytes()).hexdigest()},
            "created_at":manifest.get("captured_at") or manifest.get("updated_at"),
            "source":{"name":"BaoStock","version":"query_dividend_data(code, year, yearType=report)"},
            "parameters":{"start_year":start_year,"end_year":end_year,"shard_index":shard_index,
                          "shard_count":shard_count,"selected_securities":len(universe),
                          "scheduled_code_year_tasks":len(tasks)},
            "time_window":{"start":f"{start_year}-01-01","end":f"{end_year}-12-31"},
            "tasks":task_manifest,
            "counts":{"failed":manifest.get("failed_tasks_this_run",0),
                      "empty_unverified":manifest.get("queried_empty_unverified",0),
                      "duplicate_primary_keys":0},
            "coverage":{"complete":False,
                        "universe":"BaoStock query_stock_basic securities and requested code-year report tasks; delisted issuer completeness not proven",
                        "limitations":["Bounded smoke shard only; not a complete exchange-original corporate-action archive.",
                                       "Empty provider responses remain empty_unverified.",
                                       "First-public timestamps and proposal/approval/effective-event semantics are not verified.",
                                       "Delisted-security coverage and full historical code continuity are not reconciled."]},
            "pagination":{"mode":"full_dump","pages_fetched":len(task_chunks),
                          "resumed":bool(state.get("completed_tasks")),"resume_verified":False,
                          "checkpoint":{"path":"checkpoint.json","sha256":hashlib.sha256(package_checkpoint.read_bytes()).hexdigest()}},
            "files":{"raw":{"path":"raw.jsonl","sha256":hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                     "normalized":{"path":"normalized.jsonl","sha256":hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
            "tests":{"unit_tests_passed":os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1",
                     "unit_test_run_id":run_id if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1" else None,
                     "live_api_passed":bool(task_chunks),"live_run_id":run_id if task_chunks else None,
                     "forced_kill_resume_passed":False},
            "primary_key_fields":["dataset_id","source_record_id"],"strict_pit_ready":False
        }
        atomic_json(package_root/"manifest.json",package_manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 1 if errors else 0



def build_eastmoney_report_periods(start_year: int, end_year: int) -> list[str]:
    if start_year < 1990 or end_year < start_year or end_year > datetime.now().year:
        raise ValueError("invalid Eastmoney report-period year range")
    return [
        f"{year}{month_day}"
        for year in range(start_year, end_year + 1)
        for month_day in ("0331", "0630", "0930", "1231")
    ]


def collect_eastmoney(output: str, report_periods: list[str], provider=None, contract_artifact_root=None) -> int:
    """Bounded/all-period Eastmoney dividend feed collector with durable period checkpoints.

    stock_fhps_em is an all-securities-by-report-period interface. Source date fields
    remain verbatim; date-only announcement fields are not fabricated into timestamps.
    """
    import importlib
    from datetime import timezone

    if not report_periods or any(
        len(period) != 8 or not period.isdigit() for period in report_periods
    ):
        raise ValueError("report_periods must contain YYYYMMDD values")
    fetch_period = provider
    if fetch_period is None:
        ak = importlib.import_module("akshare")
        fetch_period = lambda period: ak.stock_fhps_em(date=period)

    root = Path(output)
    raw_dir, normalized_dir = root / "raw", root / "normalized"
    raw_dir.mkdir(parents=True, exist_ok=True)
    normalized_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = root / "checkpoint.json"
    if checkpoint_path.exists():
        state = safe_read(checkpoint_path)
        if state.get("schema_version") != 1 or state.get("source") != "AkShare.stock_fhps_em":
            raise RuntimeError("Eastmoney checkpoint schema/source mismatch")
    else:
        state = {"schema_version": 1, "source": "AkShare.stock_fhps_em",
                 "completed_periods": [], "snapshots": []}
    completed = set(state.get("completed_periods", []))
    snapshots = {item.get("report_period"): item for item in state.get("snapshots", []) if isinstance(item, dict)}
    tasks, errors = [], []
    counts = {"rows": 0, "failed": 0, "empty_unverified": 0, "duplicate_primary_keys": 0,
              "new_rows": 0, "unchanged": 0}
    for period in sorted(set(report_periods)):
        if period in completed:
            tasks.append({"task_id": period, "status": "skipped_completed",
                          "completed_status": snapshots.get(period, {}).get("status", "candidate_rows_acquired")})
            continue
        captured_at = datetime.now().astimezone().isoformat()
        # Persist the attempted report period before the provider call so a
        # forced stop can safely retry this period on the next invocation.
        state["in_progress_period"] = period
        state["updated_at"] = captured_at
        atomic_json(checkpoint_path, state)
        pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0") or 0)
        if pause > 0:
            time.sleep(min(pause, 30))
        try:
            frame = fetch_period(period)
            if hasattr(frame, "to_dict"):
                records = frame.to_dict(orient="records")
            elif isinstance(frame, list):
                records = [dict(row) for row in frame]
            else:
                raise TypeError(f"unsupported AkShare response type: {type(frame).__name__}")
        except Exception as exc:
            counts["failed"] += 1
            errors.append({"report_period": period, "error": f"{type(exc).__name__}: {exc}"})
            tasks.append({"task_id": period, "status": "failed", "error": str(exc)})
            state["in_progress_period"] = None
            state["last_attempt"] = {"report_period": period, "status": "failed", "captured_at": captured_at}
            state["updated_at"] = captured_at
            atomic_json(checkpoint_path, state)
            continue
        if not records:
            counts["empty_unverified"] += 1
            tasks.append({"task_id": period, "status": "empty_unverified", "row_count": 0})
            state["in_progress_period"] = None
            state["last_attempt"] = {"report_period": period, "status": "empty_unverified", "captured_at": captured_at}
            state["updated_at"] = captured_at
            atomic_json(checkpoint_path, state)
            continue

        raw_lines, normalized_lines, seen = [], [], set()
        for record in records:
            canonical = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
            record_id = hashlib.sha256((period + "\0" + canonical).encode("utf-8")).hexdigest()
            if record_id in seen:
                counts["duplicate_primary_keys"] += 1
                continue
            seen.add(record_id)
            raw_lines.append(json.dumps({
                "dataset_id": "corporate_action_event_history",
                "source_record_id": record_id, "report_period": period,
                "source": "AkShare.stock_fhps_em", "source_record": record,
            }, ensure_ascii=False, sort_keys=True, default=str) + "\n")
            normalized_lines.append(json.dumps({
                "dataset_id": "corporate_action_event_history",
                "source_record_id": record_id,
                "report_period": period,
                "security_code": str(record.get("代码") or record.get("股票代码") or ""),
                "security_name": record.get("名称"),
                "event_type": "dividend_allotment",
                "proposal_announcement_date": record.get("预案公告日"),
                "latest_announcement_date": record.get("最新公告日期"),
                "record_date": record.get("股权登记日"),
                "ex_dividend_date": record.get("除权除息日"),
                "plan_status": record.get("方案进度"),
                "source_public_at": "UNKNOWN",
                "first_public_at": None,
                "known_at": captured_at,
                "captured_at": captured_at,
                "source": "AkShare.stock_fhps_em",
                "source_record": record,
            }, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        raw_payload = "".join(raw_lines).encode("utf-8")
        normalized_payload = "".join(normalized_lines).encode("utf-8")
        raw_name, normalized_name = f"{period}.jsonl", f"{period}.jsonl"
        raw_path, normalized_path = raw_dir / raw_name, normalized_dir / normalized_name
        atomic_bytes(raw_path, raw_payload)
        atomic_bytes(normalized_path, normalized_payload)
        snapshot = {
            "report_period": period,
            "raw_file": f"raw/{raw_name}",
            "raw_sha256": hashlib.sha256(raw_payload).hexdigest(),
            "normalized_file": f"normalized/{normalized_name}",
            "normalized_sha256": hashlib.sha256(normalized_payload).hexdigest(),
            "row_count": len(normalized_lines),
            "status": "candidate_rows_acquired",
            "captured_at": captured_at,
        }
        snapshots[period] = snapshot
        completed.add(period)
        state["in_progress_period"] = None
        state["completed_periods"] = sorted(completed)
        state["snapshots"] = [snapshots[key] for key in sorted(snapshots)]
        state["last_attempt"] = {"report_period": period, "status": snapshot["status"], "captured_at": captured_at}
        state["updated_at"] = captured_at
        atomic_json(checkpoint_path, state)
        counts["new_rows"] += len(normalized_lines)
        tasks.append({"task_id": period, "status": "candidate_rows_acquired", "row_count": len(normalized_lines)})

    all_normalized = []
    for period in sorted(snapshots):
        path = root / snapshots[period]["normalized_file"]
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == snapshots[period]["normalized_sha256"]:
            all_normalized.extend(line for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    aggregate = root / "corporate-actions-eastmoney-normalized.jsonl"
    atomic_bytes(aggregate, ("\n".join(all_normalized) + ("\n" if all_normalized else "")).encode("utf-8"))
    counts["rows"] = len(all_normalized)
    inventory = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(".tmp"):
            inventory.append({"path": str(path.relative_to(root)), "bytes": path.stat().st_size,
                              "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    manifest = {
        "schema_version": 1, "dataset_id": "corporate_action_event_history",
        "domain": "corporate_action_event_history",
        "source": "AkShare.stock_fhps_em (Eastmoney RPT_SHAREBONUS_DET)",
        "requested_report_periods": sorted(set(report_periods)),
        "tasks": tasks, "counts": counts, "errors": errors,
        "snapshots": [snapshots[key] for key in sorted(snapshots)],
        "data_file": aggregate.name, "data_sha256": hashlib.sha256(aggregate.read_bytes()).hexdigest(),
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "strict_pit_ready": False,
        "coverage_complete": False,
        "limitations": [
            "This is an all-securities-by-report-period dividend/allotment feed, not the complete universe of corporate actions.",
            "Source announcement fields are date-only; they are preserved verbatim and source_public_at remains UNKNOWN rather than inventing a time.",
            "Full report-period history, delisted-security coverage and event-version lineage are not yet reconciled.",
            "Empty responses remain empty_unverified and are retryable.",
        ],
        "file_inventory": inventory,
    }
    atomic_json(root / "manifest.json", manifest)
    if contract_artifact_root is not None:
        package_root=Path(contract_artifact_root)/"corporate_action_event_history"
        (package_root/"task-evidence").mkdir(parents=True,exist_ok=True)
        raw_rows=[]; normalized_rows=[]; task_manifest=[]
        for period in sorted(set(report_periods)):
            snapshot=snapshots.get(period,{})
            raw_file=root/snapshot.get("raw_file","__missing__")
            normalized_file=root/snapshot.get("normalized_file","__missing__")
            if raw_file.is_file() and hashlib.sha256(raw_file.read_bytes()).hexdigest()==snapshot.get("raw_sha256"):
                raw_rows.extend(json.loads(line) for line in raw_file.read_text(encoding="utf-8").splitlines() if line.strip())
            if normalized_file.is_file() and hashlib.sha256(normalized_file.read_bytes()).hexdigest()==snapshot.get("normalized_sha256"):
                normalized_rows.extend(json.loads(line) for line in normalized_file.read_text(encoding="utf-8").splitlines() if line.strip())
            task=next((item for item in tasks if item.get("task_id")==period),{"task_id":period,"status":"failed"})
            if task.get("status") == "candidate_rows_acquired":
                task = {**task, "source_status": "candidate_rows_acquired", "status": "acquired"}
            elif task.get("status") == "skipped_completed" and task.get("completed_status") == "candidate_rows_acquired":
                task = {**task, "source_status": "skipped_completed", "status": "acquired"}
            evidence_path=package_root/"task-evidence"/f"{period}.json"
            evidence={"source_url":"https://akshare.akfamily.xyz/data/stock/stock.html#id","dataset_id":"corporate_action_event_history",
                      "report_period":period,"status":task.get("status"),"snapshot":snapshot}
            atomic_json(evidence_path,evidence)
            task_manifest.append({**task,"evidence":{"path":f"task-evidence/{evidence_path.name}",
                "sha256":hashlib.sha256(evidence_path.read_bytes()).hexdigest()}})
        raw_path=package_root/"raw.jsonl"; normalized_path=package_root/"normalized.jsonl"
        atomic_bytes(raw_path,("".join(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(",",":" ))+"\n" for row in raw_rows)).encode("utf-8"))
        atomic_bytes(normalized_path,("".join(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(",",":" ))+"\n" for row in normalized_rows)).encode("utf-8"))
        checkpoint=package_root/"checkpoint.json"; shutil.copyfile(checkpoint_path,checkpoint)
        shutil.copyfile(Path(__file__),package_root/"collector.py")
#!/usr/bin/env python3
"""Collect BaoStock corporate dividend/distribution event records with resumable code-year checkpoints.

Empty query results are retained as queried-empty observations, never silently interpreted as
proof that no corporate action existed. This is an event-source collector, not a PIT-ready
corporate-action adjustment series.
"""
from __future__ import annotations
import argparse, gzip, hashlib, io, json, os, socket, sys, time, shutil
from datetime import date, datetime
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

def atomic_bytes(path: Path, payload: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    try:
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass


def atomic_json(path: Path, obj):
    atomic_bytes(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def task_chunk_bytes(payload):
    line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as stream:
        stream.write(line)
    return buffer.getvalue()


def task_chunk_path(root: Path, task_id: str) -> Path:
    key = hashlib.sha256(task_id.encode("utf-8")).hexdigest()
    return root / "chunks" / f"{key}.jsonl.gz"


def contained_task_chunk_path(root: Path, value: str) -> Path | None:
    root = root.resolve()
    if not isinstance(value, str) or not value:
        return None
    path = (root / value).resolve()
    return path if root in path.parents else None

def verify_task_chunks(root: Path, state: dict):
    chunks = state.get("task_chunks", {})
    if not isinstance(chunks, dict):
        chunks = {}
    completed = set()
    invalid = []
    for task_id, item in list(chunks.items()):
        if not isinstance(item, dict) or not isinstance(item.get("file"), str):
            invalid.append(task_id)
            continue
        path = contained_task_chunk_path(root, item["file"])
        if path is None or not path.is_file():
            invalid.append(task_id)
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item.get("sha256"):
            invalid.append(task_id)
            continue
        completed.add(task_id)
    for task_id in invalid:
        chunks.pop(task_id, None)
    state["task_chunks"] = chunks
    state["completed_tasks"] = sorted(completed)
    return chunks, completed, invalid


def migrate_legacy_archive(root: Path, raw_path: Path, state: dict):
    """Recover legacy completed tasks only when their old gzip artifact is readable."""
    if state.get("task_chunks") or not state.get("completed_tasks"):
        return
    if not raw_path.is_file():
        state["completed_tasks"] = []
        return
    chunks = {}
    try:
        with gzip.open(raw_path, "rt", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                payload = json.loads(line)
                task_id = payload.get("task_id")
                if not isinstance(task_id, str) or task_id not in set(state.get("completed_tasks", [])):
                    continue
                encoded = task_chunk_bytes(payload)
                path = task_chunk_path(root, task_id)
                atomic_bytes(path, encoded)
                chunks[task_id] = {
                    "file": str(path.relative_to(root)),
                    "sha256": hashlib.sha256(encoded).hexdigest(),
                    "status": payload.get("status"),
                    "row_count": len(payload.get("rows", [])),
                }
    except Exception:
        state["completed_tasks"] = []
        state["task_chunks"] = {}
        return
    state["task_chunks"] = chunks
    state["completed_tasks"] = sorted(chunks)


def rebuild_raw_archive(root: Path, raw_path: Path, task_chunks: dict):
    tmp = raw_path.with_name(raw_path.name + ".tmp")
    with tmp.open("wb") as raw_stream:
        with gzip.GzipFile(fileobj=raw_stream, mode="wb", mtime=0) as archive:
            for task_id in sorted(task_chunks):
                entry = task_chunks[task_id]
                chunk_path = contained_task_chunk_path(root, entry["file"])
                if chunk_path is None or not chunk_path.is_file():
                    raise RuntimeError(f"task chunk path missing or outside archive root: {task_id}")
                if hashlib.sha256(chunk_path.read_bytes()).hexdigest() != entry["sha256"]:
                    raise RuntimeError(f"task chunk hash mismatch: {task_id}")
                with gzip.open(chunk_path, "rt", encoding="utf-8") as chunk:
                    archive.write(chunk.read().encode("utf-8"))
        raw_stream.flush()
        os.fsync(raw_stream.fileno())
    os.replace(tmp, raw_path)
    try:
        directory_fd = os.open(raw_path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass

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
            delay: float, max_securities: int = 0, contract_artifact_root: str | None = None):
    if not (1900 <= start_year <= end_year <= date.today().year):
        raise ValueError("Invalid year range")
    if shard_count < 1 or not 0 <= shard_index < shard_count:
        raise ValueError("Invalid shard index/count")
    socket.setdefaulttimeout(float(os.environ.get("BAOSTOCK_SOCKET_TIMEOUT_SECONDS", "30")))
    root = Path(output)
    root.mkdir(parents=True, exist_ok=True)
    (root / "chunks").mkdir(exist_ok=True)
    checkpoint_path = root / "checkpoint.json"
    raw_path = root / f"corporate-actions-shard-{shard_index}.jsonl.gz"
    state = safe_read(checkpoint_path)
    if state and (state.get("shard_index") != shard_index or state.get("shard_count") != shard_count):
        raise RuntimeError("checkpoint shard identity mismatch; refusing unsafe resume")
    migrate_legacy_archive(root, raw_path, state)
    task_chunks, done, invalid_chunks = verify_task_chunks(root, state)
    state = {
        "schema_version": 1, "shard_index": shard_index, "shard_count": shard_count,
        "completed_tasks": sorted(done), "task_chunks": task_chunks,
        "recovered_invalid_chunks": invalid_chunks,
        "updated_at": state.get("updated_at", date.today().isoformat()),
    }
    # Always persist an initial checkpoint, including runs where every query fails.
    atomic_json(checkpoint_path, state)

    login(attempts=int(os.environ.get("BAOSTOCK_LOGIN_ATTEMPTS", "8")))
    errors = []
    try:
        fields, rows = read_result(bs.query_stock_basic())
        universe = []
        seen = set()
        for row in rows:
            item = dict(zip(fields, row))
            if item.get("type") == "1" and item.get("code") and item["code"] not in seen:
                seen.add(item["code"])
                universe.append(item)
        universe, tasks = build_code_year_tasks(universe, start_year, end_year, shard_index, shard_count)
        if max_securities:
            universe = universe[:max_securities]
            allowed = {item["code"] for item in universe}
            tasks = [task for task in tasks if task[0] in allowed]

        queried = empty = failed = record_count = 0
        for n, (code, year) in enumerate(tasks, 1):
            task_id = f"{code}:{year}:report"
            if task_id in done:
                continue
            print(f"[DIVIDEND] shard={shard_index}/{shard_count} {n}/{len(tasks)} {task_id}", flush=True)
            last = None
            for attempt in range(1, 5):
                try:
                    result_fields, data = read_result(bs.query_dividend_data(code=code, year=year, yearType="report"))
                    last = None
                    break
                except Exception as exc:
                    last = str(exc)
                    if attempt < 4:
                        try:
                            bs.logout()
                        except Exception:
                            pass
                        time.sleep(min(3 * attempt, 15))
                        login()
            if last:
                failed += 1
                errors.append({"task_id": task_id, "error": last})
                continue

            captured_at = datetime.now().astimezone().isoformat()
            payload = {
                "task_id": task_id, "code": code, "year": year,
                "query_type": "report", "source": "BaoStock query_dividend_data",
                "queried_at": captured_at,
                "status": "records" if data else "queried_empty_unverified",
                "fields": result_fields, "rows": data,
            }
            encoded = task_chunk_bytes(payload)
            chunk_path = task_chunk_path(root, task_id)
            atomic_bytes(chunk_path, encoded)
            task_chunks[task_id] = {
                "file": str(chunk_path.relative_to(root)),
                "sha256": hashlib.sha256(encoded).hexdigest(),
                "status": payload["status"],
                "row_count": len(data),
                "captured_at": captured_at,
            }
            done.add(task_id)
            queried += 1
            record_count += len(data)
            if not data:
                empty += 1
            # The immutable per-task chunk is durable before checkpoint completion.
            atomic_json(checkpoint_path, {
                "schema_version": 1, "shard_index": shard_index, "shard_count": shard_count,
                "completed_tasks": sorted(done), "task_chunks": task_chunks,
                "updated_at": captured_at,
            })
            if delay:
                time.sleep(delay)
    finally:
        try:
            bs.logout()
        except Exception:
            pass

    # Rebuild the compressed aggregate from verified immutable task chunks.
    rebuild_raw_archive(root, raw_path, task_chunks)
    inventory = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(".tmp"):
            inventory.append({
                "path": str(path.relative_to(root)),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            })
    manifest = {
        "schema_version": 1, "domain": "corporate_action_event_history",
        "source": "BaoStock query_dividend_data(code, year, yearType=report)",
        "requested_years": [start_year, end_year],
        "shard_index": shard_index, "shard_count": shard_count,
        "selected_securities": len(universe), "scheduled_code_year_tasks": len(tasks),
        "completed_tasks": len(done), "queried_this_run": queried,
        "queried_empty_unverified": empty, "failed_tasks_this_run": failed,
        "records_this_run": record_count, "errors": errors,
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "strict_pit_ready": False,
        "limitations": [
            "BaoStock report-year query is not a complete exchange-original corporate-action archive.",
            "Empty responses are unverified, not proof of no corporate action.",
            "The provider does not supply a verified first-public timestamp for every row; strict PIT is false.",
            "Dividend proposal, approval, implementation and ex-date semantics must be normalized separately.",
            "Universe completeness including delisted securities requires independent exchange reconciliation.",
            "Each task is stored as an immutable gzip chunk; the aggregate archive is rebuilt from hash-verified chunks after resume.",
        ],
        "file_inventory": inventory,
    }
    atomic_json(root / "manifest.json", manifest)
    if contract_artifact_root is not None:
        package_root=Path(contract_artifact_root)/"corporate_action_event_history"
        (package_root/"task-evidence").mkdir(parents=True,exist_ok=True)
        raw_rows=[]; normalized_rows=[]; task_manifest=[]
        for task_id,entry in sorted(task_chunks.items()):
            chunk_path=contained_task_chunk_path(root,entry.get("file"))
            if chunk_path is None or not chunk_path.is_file():
                continue
            with gzip.open(chunk_path,"rt",encoding="utf-8") as stream:
                payload=json.loads(stream.read())
            task_code=str(payload.get("code") or "")
            task_year=int(payload.get("year") or 0)
            captured_at=payload.get("queried_at")
            records=payload.get("rows") or []
            for index,record in enumerate(records):
                source_record=dict(zip(payload.get("fields") or [],record)) if isinstance(record,list) else record
                canonical=json.dumps(source_record,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":"))
                source_record_id=hashlib.sha256((task_id+"\0"+canonical).encode("utf-8")).hexdigest()
                raw_rows.append({
                    "dataset_id":"corporate_action_event_history","source_record_id":source_record_id,
                    "task_id":task_id,"code":task_code,"year":task_year,
                    "captured_at":captured_at,"source_record":source_record
                })
                normalized_rows.append({
                    "dataset_id":"corporate_action_event_history","source_record_id":source_record_id,
                    "security_code":task_code,"report_period":str(task_year),
                    "event_type":"dividend_allotment","source_public_at":"UNKNOWN",
                    "first_public_at":None,"known_at":None,"captured_at":captured_at,
                    "source":"BaoStock.query_dividend_data","source_record":source_record
                })
            evidence_path=package_root/"task-evidence"/(hashlib.sha256(task_id.encode("utf-8")).hexdigest()+".json")
            evidence_payload={"source_url":"https://www.baostock.com/baostock/index.php/DocIndex",
                              "dataset_id":"corporate_action_event_history","task_id":task_id,
                              "chunk_file":entry.get("file"),"chunk_sha256":entry.get("sha256"),
                              "status":entry.get("status"),"row_count":entry.get("row_count")}
            atomic_json(evidence_path,evidence_payload)
            task_manifest.append({
                "task_id":task_id,"code":task_code,"year":task_year,
                "status":"candidate_rows_acquired" if entry.get("status")=="records" else "empty_unverified",
                "row_count":entry.get("row_count",0),
                "evidence":{"path":f"task-evidence/{evidence_path.name}",
                            "sha256":hashlib.sha256(evidence_path.read_bytes()).hexdigest()}
            })
        raw_path=package_root/"raw.jsonl"; normalized_path=package_root/"normalized.jsonl"
        atomic_bytes(raw_path,b"".join(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode("utf-8")+bytes([10]) for row in raw_rows))
        atomic_bytes(normalized_path,b"".join(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode("utf-8")+bytes([10]) for row in normalized_rows))
        package_checkpoint=package_root/"checkpoint.json"
        shutil.copyfile(checkpoint_path,package_checkpoint)
        shutil.copyfile(Path(__file__),package_root/"collector.py")
        run_id=os.environ.get("GITHUB_RUN_ID")
        coverage_path=package_root/"coverage-evidence.json"
        atomic_json(coverage_path,{"dataset_id":"corporate_action_event_history",
            "source":"AkShare.stock_fhps_em (Eastmoney RPT_SHAREBONUS_DET)",
            "requested_report_periods":sorted(set(report_periods)),
            "queried_periods":sorted(snapshots),
            "queried_task_statuses":[{"report_period":t.get("task_id"),"status":t.get("status")} for t in tasks],
            "coverage_complete":False,
            "limitations":["Bounded report-period sample; not all corporate action types or full issuer history.",
                           "Date-only source announcement fields do not establish first-public timestamp.",
                           "Empty responses are unverified and retryable."]})
        package_manifest={
            "schema":"longxing.collector-contract.v2","contract_version":"v2",
            "dataset_id":"corporate_action_event_history","acceptance_tier":"T2_CORPORATE_CONTEXT",
            "run_id":run_id,
            "collector_entrypoint":{"path":"collector.py","sha256":hashlib.sha256((package_root/"collector.py").read_bytes()).hexdigest()},
            "created_at":manifest.get("captured_at") or manifest.get("updated_at"),
            "source":{"name":"BaoStock","version":"query_dividend_data(code, year, yearType=report)"},
            "parameters":{"start_year":start_year,"end_year":end_year,"shard_index":shard_index,
                          "shard_count":shard_count,"selected_securities":len(universe),
                          "scheduled_code_year_tasks":len(tasks)},
            "time_window":{"start":f"{start_year}-01-01","end":f"{end_year}-12-31"},
            "tasks":task_manifest,
            "counts":{"failed":manifest.get("failed_tasks_this_run",0),
                      "empty_unverified":manifest.get("queried_empty_unverified",0),
                      "duplicate_primary_keys":0},
            "coverage":{"complete":False,
                        "universe":"BaoStock query_stock_basic securities and requested code-year report tasks; delisted issuer completeness not proven",
                        "limitations":["Bounded smoke shard only; not a complete exchange-original corporate-action archive.",
                                       "Empty provider responses remain empty_unverified.",
                                       "First-public timestamps and proposal/approval/effective-event semantics are not verified.",
                                       "Delisted-security coverage and full historical code continuity are not reconciled."]},
            "pagination":{"mode":"full_dump","pages_fetched":len(task_chunks),
                          "resumed":bool(state.get("completed_tasks")),"resume_verified":False,
                          "checkpoint":{"path":"checkpoint.json","sha256":hashlib.sha256(package_checkpoint.read_bytes()).hexdigest()}},
            "files":{"raw":{"path":"raw.jsonl","sha256":hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                     "normalized":{"path":"normalized.jsonl","sha256":hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
            "tests":{"unit_tests_passed":os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1",
                     "unit_test_run_id":run_id if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1" else None,
                     "live_api_passed":bool(task_chunks),"live_run_id":run_id if task_chunks else None,
                     "forced_kill_resume_passed":False},
            "primary_key_fields":["dataset_id","source_record_id"],"strict_pit_ready":False
        }
        atomic_json(package_root/"manifest.json",package_manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 1 if errors else 0



def build_eastmoney_report_periods(start_year: int, end_year: int) -> list[str]:
    if start_year < 1990 or end_year < start_year or end_year > datetime.now().year:
        raise ValueError("invalid Eastmoney report-period year range")
    return [
        f"{year}{month_day}"
        for year in range(start_year, end_year + 1)
        for month_day in ("0331", "0630", "0930", "1231")
    ]


def collect_eastmoney(output: str, report_periods: list[str], provider=None, contract_artifact_root=None) -> int:
    """Bounded/all-period Eastmoney dividend feed collector with durable period checkpoints.

    stock_fhps_em is an all-securities-by-report-period interface. Source date fields
    remain verbatim; date-only announcement fields are not fabricated into timestamps.
    """
    import importlib
    from datetime import timezone

    if not report_periods or any(
        len(period) != 8 or not period.isdigit() for period in report_periods
    ):
        raise ValueError("report_periods must contain YYYYMMDD values")
    fetch_period = provider
    if fetch_period is None:
        ak = importlib.import_module("akshare")
        fetch_period = lambda period: ak.stock_fhps_em(date=period)

    root = Path(output)
    raw_dir, normalized_dir = root / "raw", root / "normalized"
    raw_dir.mkdir(parents=True, exist_ok=True)
    normalized_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = root / "checkpoint.json"
    if checkpoint_path.exists():
        state = safe_read(checkpoint_path)
        if state.get("schema_version") != 1 or state.get("source") != "AkShare.stock_fhps_em":
            raise RuntimeError("Eastmoney checkpoint schema/source mismatch")
    else:
        state = {"schema_version": 1, "source": "AkShare.stock_fhps_em",
                 "completed_periods": [], "snapshots": []}
    completed = set(state.get("completed_periods", []))
    snapshots = {item.get("report_period"): item for item in state.get("snapshots", []) if isinstance(item, dict)}
    tasks, errors = [], []
    counts = {"rows": 0, "failed": 0, "empty_unverified": 0, "duplicate_primary_keys": 0,
              "new_rows": 0, "unchanged": 0}
    for period in sorted(set(report_periods)):
        if period in completed:
            tasks.append({"task_id": period, "status": "skipped_completed",
                          "completed_status": snapshots.get(period, {}).get("status", "candidate_rows_acquired")})
            continue
        captured_at = datetime.now().astimezone().isoformat()
        try:
            frame = fetch_period(period)
            if hasattr(frame, "to_dict"):
                records = frame.to_dict(orient="records")
            elif isinstance(frame, list):
                records = [dict(row) for row in frame]
            else:
                raise TypeError(f"unsupported AkShare response type: {type(frame).__name__}")
        except Exception as exc:
            counts["failed"] += 1
            errors.append({"report_period": period, "error": f"{type(exc).__name__}: {exc}"})
            tasks.append({"task_id": period, "status": "failed", "error": str(exc)})
            state["last_attempt"] = {"report_period": period, "status": "failed", "captured_at": captured_at}
            state["updated_at"] = captured_at
            atomic_json(checkpoint_path, state)
            continue
        if not records:
            counts["empty_unverified"] += 1
            tasks.append({"task_id": period, "status": "empty_unverified", "row_count": 0})
            state["last_attempt"] = {"report_period": period, "status": "empty_unverified", "captured_at": captured_at}
            state["updated_at"] = captured_at
            atomic_json(checkpoint_path, state)
            continue

        raw_lines, normalized_lines, seen = [], [], set()
        for record in records:
            canonical = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
            record_id = hashlib.sha256((period + "\0" + canonical).encode("utf-8")).hexdigest()
            if record_id in seen:
                counts["duplicate_primary_keys"] += 1
                continue
            seen.add(record_id)
            raw_lines.append(json.dumps({
                "dataset_id": "corporate_action_event_history",
                "source_record_id": record_id, "report_period": period,
                "source": "AkShare.stock_fhps_em", "source_record": record,
            }, ensure_ascii=False, sort_keys=True, default=str) + "\n")
            normalized_lines.append(json.dumps({
                "dataset_id": "corporate_action_event_history",
                "source_record_id": record_id,
                "report_period": period,
                "security_code": str(record.get("代码") or record.get("股票代码") or ""),
                "security_name": record.get("名称"),
                "event_type": "dividend_allotment",
                "proposal_announcement_date": record.get("预案公告日"),
                "latest_announcement_date": record.get("最新公告日期"),
                "record_date": record.get("股权登记日"),
                "ex_dividend_date": record.get("除权除息日"),
                "plan_status": record.get("方案进度"),
                "source_public_at": "UNKNOWN",
                "first_public_at": None,
                "known_at": captured_at,
                "captured_at": captured_at,
                "source": "AkShare.stock_fhps_em",
                "source_record": record,
            }, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        raw_payload = "".join(raw_lines).encode("utf-8")
        normalized_payload = "".join(normalized_lines).encode("utf-8")
        raw_name, normalized_name = f"{period}.jsonl", f"{period}.jsonl"
        raw_path, normalized_path = raw_dir / raw_name, normalized_dir / normalized_name
        atomic_bytes(raw_path, raw_payload)
        atomic_bytes(normalized_path, normalized_payload)
        snapshot = {
            "report_period": period,
            "raw_file": f"raw/{raw_name}",
            "raw_sha256": hashlib.sha256(raw_payload).hexdigest(),
            "normalized_file": f"normalized/{normalized_name}",
            "normalized_sha256": hashlib.sha256(normalized_payload).hexdigest(),
            "row_count": len(normalized_lines),
            "status": "candidate_rows_acquired",
            "captured_at": captured_at,
        }
        snapshots[period] = snapshot
        completed.add(period)
        state["completed_periods"] = sorted(completed)
        state["snapshots"] = [snapshots[key] for key in sorted(snapshots)]
        state["last_attempt"] = {"report_period": period, "status": snapshot["status"], "captured_at": captured_at}
        state["updated_at"] = captured_at
        atomic_json(checkpoint_path, state)
        counts["new_rows"] += len(normalized_lines)
        tasks.append({"task_id": period, "status": "candidate_rows_acquired", "row_count": len(normalized_lines)})

    all_normalized = []
    for period in sorted(snapshots):
        path = root / snapshots[period]["normalized_file"]
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == snapshots[period]["normalized_sha256"]:
            all_normalized.extend(line for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    aggregate = root / "corporate-actions-eastmoney-normalized.jsonl"
    atomic_bytes(aggregate, ("\n".join(all_normalized) + ("\n" if all_normalized else "")).encode("utf-8"))
    counts["rows"] = len(all_normalized)
    inventory = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(".tmp"):
            inventory.append({"path": str(path.relative_to(root)), "bytes": path.stat().st_size,
                              "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    manifest = {
        "schema_version": 1, "dataset_id": "corporate_action_event_history",
        "domain": "corporate_action_event_history",
        "source": "AkShare.stock_fhps_em (Eastmoney RPT_SHAREBONUS_DET)",
        "requested_report_periods": sorted(set(report_periods)),
        "tasks": tasks, "counts": counts, "errors": errors,
        "snapshots": [snapshots[key] for key in sorted(snapshots)],
        "data_file": aggregate.name, "data_sha256": hashlib.sha256(aggregate.read_bytes()).hexdigest(),
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "strict_pit_ready": False,
        "coverage_complete": False,
        "limitations": [
            "This is an all-securities-by-report-period dividend/allotment feed, not the complete universe of corporate actions.",
            "Source announcement fields are date-only; they are preserved verbatim and source_public_at remains UNKNOWN rather than inventing a time.",
            "Full report-period history, delisted-security coverage and event-version lineage are not yet reconciled.",
            "Empty responses remain empty_unverified and are retryable.",
        ],
        "file_inventory": inventory,
    }
    atomic_json(root / "manifest.json", manifest)
    if contract_artifact_root is not None:
        package_root=Path(contract_artifact_root)/"corporate_action_event_history"
        (package_root/"task-evidence").mkdir(parents=True,exist_ok=True)
        raw_rows=[]; normalized_rows=[]; task_manifest=[]
        for period in sorted(set(report_periods)):
            snapshot=snapshots.get(period,{})
            raw_file=root/snapshot.get("raw_file","__missing__")
            normalized_file=root/snapshot.get("normalized_file","__missing__")
            if raw_file.is_file() and hashlib.sha256(raw_file.read_bytes()).hexdigest()==snapshot.get("raw_sha256"):
                raw_rows.extend(json.loads(line) for line in raw_file.read_text(encoding="utf-8").splitlines() if line.strip())
            if normalized_file.is_file() and hashlib.sha256(normalized_file.read_bytes()).hexdigest()==snapshot.get("normalized_sha256"):
                normalized_rows.extend(json.loads(line) for line in normalized_file.read_text(encoding="utf-8").splitlines() if line.strip())
            task=next((item for item in tasks if item.get("task_id")==period),{"task_id":period,"status":"failed"})
            evidence_path=package_root/"task-evidence"/f"{period}.json"
            evidence={"source_url":"https://akshare.akfamily.xyz/data/stock/stock.html#id","dataset_id":"corporate_action_event_history",
                      "report_period":period,"status":task.get("status"),"snapshot":snapshot}
            atomic_json(evidence_path,evidence)
            task_manifest.append({**task,"evidence":{"path":f"task-evidence/{evidence_path.name}",
                "sha256":hashlib.sha256(evidence_path.read_bytes()).hexdigest()}})
        raw_path=package_root/"raw.jsonl"; normalized_path=package_root/"normalized.jsonl"
        atomic_bytes(raw_path,("".join(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(",",":" ))+"\n" for row in raw_rows)).encode("utf-8"))
        atomic_bytes(normalized_path,("".join(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(",",":" ))+"\n" for row in normalized_rows)).encode("utf-8"))
        checkpoint=package_root/"checkpoint.json"; shutil.copyfile(checkpoint_path,checkpoint)
        shutil.copyfile(Path(__file__),package_root/"collector.py")
        run_id=os.environ.get("GITHUB_RUN_ID")
        coverage_path=package_root/"coverage-evidence.json"
        atomic_json(coverage_path,{"dataset_id":"corporate_action_event_history",
            "source":"AkShare.stock_fhps_em (Eastmoney RPT_SHAREBONUS_DET)",
            "requested_report_periods":sorted(set(report_periods)),
            "queried_periods":sorted(snapshots),
            "queried_task_statuses":[{"report_period":t.get("task_id"),"status":t.get("status")} for t in tasks],
            "coverage_complete":False,
            "limitations":["Bounded report-period sample; not all corporate action types or full issuer history.",
                           "Date-only source announcement fields do not establish first-public timestamp.",
                           "Empty responses are unverified and retryable."]})
        coverage_path=package_root/"coverage-evidence.json"
        expected_periods=sorted(set(report_periods))
        observed_periods=sorted(
            t.get("task_id") for t in tasks
            if t.get("status") in ("candidate_rows_acquired","skipped_completed")
        )
        coverage_payload={
            "coverage_schema":"longxing.coverage-reconciliation.v1",
            "method":"eastmoney_report_period_task_inventory",
            "requested_start":min(expected_periods),
            "requested_end":max(expected_periods),
            "expected_units":expected_periods,
            "observed_units":observed_periods,
            "missing_units":sorted(set(expected_periods)-set(observed_periods)),
            "source_manifest_sha256":hashlib.sha256((root/"manifest.json").read_bytes()).hexdigest(),
            "scope":"requested report periods only; not full corporate-action history",
        }
        atomic_json(coverage_path,coverage_payload)
        package_manifest={
            "schema":"longxing.collector-contract.v2","contract_version":"v2",
            "dataset_id":"corporate_action_event_history","acceptance_tier":"T2_CORPORATE_CONTEXT",
            "run_id":run_id,"collector_entrypoint":{"path":"collector.py","sha256":hashlib.sha256((package_root/"collector.py").read_bytes()).hexdigest()},
            "created_at":datetime.now().astimezone().isoformat(),
            "source":{"name":"AkShare/Eastmoney","version":"stock_fhps_em RPT_SHAREBONUS_DET"},
            "parameters":{"report_periods":sorted(set(report_periods))},
            "time_window":{"start":min(report_periods),"end":max(report_periods)},
            "tasks":task_manifest,
            "counts":{"failed":sum(t.get("status")=="failed" for t in tasks),
                      "empty_unverified":sum(t.get("status")=="empty_unverified" for t in tasks),
                      "duplicate_primary_keys":counts["duplicate_primary_keys"]},
            "coverage":{"complete":False,"universe":"Eastmoney dividend/allotment rows returned for requested report periods; not all corporate-action types or delisted history",
                        "evidence":[{"path":"coverage-evidence.json","sha256":hashlib.sha256(coverage_path.read_bytes()).hexdigest()}],
                        "limitations":["Bounded report-period smoke only; full-history and complete corporate-action type coverage are not claimed.",
                                       "Date-only announcement fields do not establish precise first-public timestamps.",
                                       "Empty responses remain unverified and retryable.",
                                       "Delisted-security coverage and proposal/approval/effective-event version lineage are not reconciled."]},
            "pagination":{"mode":"date_window","pages_fetched":len(snapshots),
                          "resumed":bool(state.get("completed_periods")),"resume_verified":False,
                          "checkpoint":{"path":"checkpoint.json","sha256":hashlib.sha256(checkpoint.read_bytes()).hexdigest()}},
            "files":{"raw":{"path":"raw.jsonl","sha256":hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                     "normalized":{"path":"normalized.jsonl","sha256":hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
            "tests":{"unit_tests_passed":os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1",
                     "unit_test_run_id":run_id if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1" else None,
                     "live_api_passed":any(t.get("status")=="candidate_rows_acquired" for t in tasks),
                     "live_run_id":run_id if any(t.get("status")=="candidate_rows_acquired" for t in tasks) else None,
                     "forced_kill_resume_passed":False},
            "primary_key_fields":["dataset_id","source_record_id"],"strict_pit_ready":False
        }
        atomic_json(package_root/"manifest.json",package_manifest)
    print(json.dumps({"source": "AkShare.stock_fhps_em", "counts": counts,
                      "completed_periods": len(completed)}, ensure_ascii=False), flush=True)
    return 1 if counts["failed"] else 0

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="corporate-actions-output")
    p.add_argument("--start-year", type=int, default=1990)
    p.add_argument("--end-year", type=int, default=date.today().year)
    p.add_argument("--shard-index", type=int, default=0)
    p.add_argument("--shard-count", type=int, default=20)
    p.add_argument("--delay", type=float, default=0.15)
    p.add_argument("--max-securities", type=int, default=0, help="Optional smoke-test cap; 0 means all shard securities")
    p.add_argument("--source", choices=["baostock", "eastmoney"], default="baostock")
    p.add_argument("--contract-artifact-root", default=None)
    p.add_argument("--report-periods", default="", help="Comma-separated YYYYMMDD periods for --source eastmoney")
    a = p.parse_args()
    if a.delay < 0: p.error("--delay must be nonnegative")
    if a.source == "eastmoney":
        periods = [x.strip() for x in a.report_periods.split(",") if x.strip()]
        if not periods:
            periods = build_eastmoney_report_periods(a.start_year, a.end_year)
        return collect_eastmoney(a.output, periods, contract_artifact_root=a.contract_artifact_root)
    return collect(a.output, a.start_year, a.end_year, a.shard_index, a.shard_count, a.delay, a.max_securities, a.contract_artifact_root)

if __name__ == "__main__":
    sys.exit(main())
