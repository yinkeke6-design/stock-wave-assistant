#!/usr/bin/env python3
"""Collect share-capital change history candidates from CNINFO via AkShare.

Per-security queries preserve provider rows and audit metadata. Historical
coverage, float-share semantics, and original disclosure timestamps require
independent verification before strict PIT use.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def read_codes(path: Path) -> list[str]:
    codes = sorted(set(x.strip() for x in path.read_text(encoding="utf-8-sig").splitlines()
                       if x.strip() and not x.lstrip().startswith("#")))
    if not codes:
        raise ValueError("security code file is empty")
    bad = [x for x in codes if not x.isdigit() or len(x) not in (5, 6)]
    if bad:
        raise ValueError(f"invalid security codes: {bad[:5]}")
    return codes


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


def raw_cninfo_share_change_records(symbol: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
    """Read CNINFO p_stock2215 raw records when AkShare's column mapper is stale.

    AkShare 1.21.x assumes every response contains DECLAREDATE. CNINFO can
    return a non-empty record set with a changed/partial column set; preserve
    those original records rather than dropping the source response on a
    KeyError. No publication timestamp is inferred from the query dates.
    """
    module = importlib.import_module("akshare.stock.finance.stock_share_changes_cninfo")
    js_code = module.py_mini_racer.MiniRacer()
    js_code.eval(module._get_file_content_cninfo("cninfo.js"))
    mcode = js_code.call("getResCode1")
    url = "https://webapi.cninfo.com.cn/api/stock/p_stock2215"
    params = {
        "scode": symbol,
        "sdate": "-".join([start_date[:4], start_date[4:6], start_date[6:]]),
        "edate": "-".join([end_date[:4], end_date[4:6], end_date[6:]]),
    }
    headers = {
        "Accept": "*/*",
        "Accept-Enckey": mcode,
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Cache-Control": "no-cache",
        "Content-Length": "0",
        "Host": "webapi.cninfo.com.cn",
        "Origin": "https://webapi.cninfo.com.cn",
        "Pragma": "no-cache",
        "Proxy-Connection": "keep-alive",
        "Referer": "https://webapi.cninfo.com.cn/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "X-Requested-With": "XMLHttpRequest",
    }
    response = module.http.post(url, params=params, headers=headers)
    payload = response.json()
    records = payload.get("records") if isinstance(payload, dict) else None
    if isinstance(records, list):
        return [dict(row) for row in records if isinstance(row, dict)]
    raise RuntimeError("CNINFO p_stock2215 response has no records array")


def default_provider(symbol: str, start_date: str, end_date: str) -> Any:
    ak = importlib.import_module("akshare")
    try:
        return ak.stock_share_change_cninfo(symbol=symbol, start_date=start_date, end_date=end_date)
    except KeyError as exc:
        if exc.args and str(exc.args[0]) == "公告日期":
            return raw_cninfo_share_change_records(symbol, start_date, end_date)
        raise


def collect(codes: list[str], start_date: str, end_date: str, output_dir: Path,
            provider: Callable[..., Any] | None = None, retries: int = 3,
            sleep_seconds: float = 1.0) -> dict[str, Any]:
    if not codes:
        raise ValueError("at least one security code is required")
    if len(start_date) != 8 or not start_date.isdigit() or len(end_date) != 8 or not end_date.isdigit():
        raise ValueError("dates must be YYYYMMDD")
    if start_date > end_date:
        raise ValueError("start_date must not exceed end_date")
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if provider is None:
        provider = default_provider
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "share_capital_change_candidates.jsonl"
    checkpoint_path = output_dir / "collector_state.json"
    data_path.touch(exist_ok=True)
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    else:
        checkpoint = {"completed_tasks": []}
        checkpoint_path.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    completed = set(checkpoint.get("completed_tasks", []))
    existing_keys = set()
    for line in data_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        record = item.get("source_record", {})
        digest = hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
        existing_keys.add(f"{item.get('security_code')}|{digest}")

    tasks, counts = [], {"rows": 0, "new_rows": 0, "duplicate_rows": 0,
                         "empty_unverified": 0, "failed": 0, "skipped_completed": 0}
    with data_path.open("a", encoding="utf-8") as out:
        for code in sorted(set(codes)):
            task_key = f"{code}:{start_date}:{end_date}"
            if task_key in completed:
                tasks.append({"security_code": code, "status": "skipped_completed"})
                counts["skipped_completed"] += 1
                continue
            result, error, attempt = None, None, 0
            for attempt in range(1, retries + 1):
                try:
                    result = to_records(provider(symbol=code, start_date=start_date, end_date=end_date))
                    break
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    if attempt < retries:
                        time.sleep(sleep_seconds * attempt)
            captured = datetime.now(timezone.utc).isoformat()
            task = {"security_code": code, "attempts": attempt}
            if result is None:
                task.update(status="failed", error=error)
                counts["failed"] += 1
            elif not result:
                task.update(status="empty_unverified", row_count=0)
                counts["empty_unverified"] += 1
            else:
                new_rows, duplicates = 0, 0
                for record in result:
                    digest = hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
                    key = f"{code}|{digest}"
                    if key in existing_keys:
                        duplicates += 1
                        continue
                    out.write(json.dumps({
                        "security_code": code, "requested_start_date": start_date,
                        "requested_end_date": end_date, "captured_at": captured,
                        "source": "AkShare.stock_share_change_cninfo",
                        "source_record": record
                    }, ensure_ascii=False, default=str) + "\n")
                    existing_keys.add(key)
                    new_rows += 1
                out.flush()
                os.fsync(out.fileno())
                completed.add(task_key)
                checkpoint_path.write_text(
                    json.dumps({"completed_tasks": sorted(completed)}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
                if pause > 0:
                    time.sleep(pause)
                task.update(status="candidate_rows_acquired", row_count=len(result),
                            new_rows=new_rows, duplicate_rows=duplicates)
                counts["rows"] += len(result)
                counts["new_rows"] += new_rows
                counts["duplicate_rows"] += duplicates
            tasks.append(task)
    manifest = {
        "dataset_id": "share_capital_free_float_history",
        "source": "AkShare.stock_share_change_cninfo (CNINFO adapter)",
        "requested_codes": sorted(set(codes)),
        "requested_range": {"start_date": start_date, "end_date": end_date},
        "tasks": tasks, "counts": counts,
        "completed_task_count": len(completed),
        "data_file": data_path.name, "data_sha256": sha256(data_path),
        "checkpoint_file": checkpoint_path.name, "checkpoint_sha256": sha256(checkpoint_path),
        "strict_pit_ready": False, "first_public_at": None, "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Provider fields must be mapped and validated to distinguish total, circulating, and free-float shares.",
            "Corporate-action effective dates and announcement publication times require separate reconciliation.",
            "Empty responses are unverified, not proof that share capital did not change; empty tasks remain retryable.",
            "Historical coverage and code-reuse/issuer identity boundaries remain to be validated."
        ]
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--codes-file", required=True, type=Path)
    p.add_argument("--start-date", required=True)
    p.add_argument("--end-date", required=True)
    p.add_argument("--output-dir", type=Path, default=Path("artifacts/share-capital"))
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--sleep-seconds", type=float, default=1.0)
    a = p.parse_args()
    try:
        result = collect(read_codes(a.codes_file), a.start_date, a.end_date, a.output_dir,
                         retries=a.retries, sleep_seconds=a.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
