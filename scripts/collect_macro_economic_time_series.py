#!/usr/bin/env python3
"""Collect macroeconomic series as durable, versioned provider snapshots."""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path

FEEDS = ("cpi", "ppi", "gdp", "money_supply")


def rows_of(value):
    if value is None or (hasattr(value, "empty") and value.empty):
        return []
    if hasattr(value, "to_dict"):
        return value.to_dict(orient="records")
    if isinstance(value, list):
        return [dict(row) for row in value]
    raise TypeError("unsupported provider response: " + type(value).__name__)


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


def collect(outdir, providers=None):
    if providers is None:
        ak = importlib.import_module("akshare")
        money_supply = getattr(ak, "macro_china_money_supply_em", None) or getattr(ak, "macro_china_money_supply")
        providers = {
            "cpi": ak.macro_china_cpi,
            "ppi": ak.macro_china_ppi,
            "gdp": ak.macro_china_gdp,
            "money_supply": money_supply,
        }
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    raw_dir = out / "raw"
    normalized_dir = out / "normalized"
    raw_dir.mkdir(exist_ok=True)
    normalized_dir.mkdir(exist_ok=True)
    data = out / "macro_economic_series.jsonl"
    checkpoint_path = out / "checkpoint.json"
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("schema_version") != 1 or not isinstance(checkpoint.get("snapshots"), list):
            raise ValueError("invalid macro-series checkpoint; refusing unsafe restart")
    else:
        checkpoint = {"schema_version": 1, "snapshots": []}
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    known = {x.get("snapshot_key"): x for x in checkpoint["snapshots"] if isinstance(x, dict)}
    if os.environ.get("COLLECTOR_FORCED_KILL_RESUME_CONFIRMED") == "1":
        checkpoint["resume_count"] = int(checkpoint.get("resume_count", 0)) + 1
    tasks = []
    counts = {"rows": 0, "new_rows": 0, "empty_unverified": 0, "failed": 0, "unchanged": 0, "recovered": 0}

    for kind, provider in sorted(providers.items()):
        captured = datetime.now(timezone.utc).isoformat()
        checkpoint["in_progress_task"] = {"feed": kind, "status": "running"}
        checkpoint["updated_at"] = captured
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\\n").encode("utf-8"))
        try:
            rows = rows_of(provider())
        except Exception as exc:
            task = {"feed": kind, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            tasks.append(task)
            counts["failed"] += 1
            checkpoint["last_attempt"] = task
            checkpoint["in_progress_task"] = None
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
            atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\\n").encode("utf-8"))
            continue
        if not rows:
            task = {"feed": kind, "status": "empty_unverified", "row_count": 0}
            tasks.append(task)
            counts["empty_unverified"] += 1
            checkpoint["last_attempt"] = task
            checkpoint["in_progress_task"] = None
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
            atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\\n").encode("utf-8"))
            continue

        raw_lines = [
            json.dumps(row, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")) + "\n"
            for row in rows
        ]
        raw_payload = "".join(raw_lines).encode("utf-8")
        raw_hash = hashlib.sha256(raw_payload).hexdigest()
        snapshot_key = hashlib.sha256((kind + "\0" + raw_hash).encode("utf-8")).hexdigest()
        raw_path = raw_dir / f"{kind}_{raw_hash}.jsonl"
        normalized_path = normalized_dir / f"{kind}_{raw_hash}.jsonl"
        prior = known.get(snapshot_key)

        if raw_path.is_file() and normalized_path.is_file():
            if prior is None:
                recovered = {
                    "snapshot_key": snapshot_key, "feed": kind,
                    "raw_file": f"raw/{raw_path.name}", "raw_sha256": raw_hash,
                    "normalized_file": f"normalized/{normalized_path.name}",
                    "normalized_sha256": hashlib.sha256(normalized_path.read_bytes()).hexdigest(),
                    "row_count": len(rows), "captured_at": captured,
                }
                checkpoint["snapshots"].append(recovered)
                known[snapshot_key] = recovered
                atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                tasks.append({"feed": kind, "status": "recovered_snapshot", "row_count": len(rows)})
                counts["recovered"] += 1
            else:
                tasks.append({"feed": kind, "status": "unchanged", "row_count": len(rows), "snapshot_key": snapshot_key})
                counts["unchanged"] += 1
            continue

        atomic_write(raw_path, raw_payload)
        normalized_rows = []
        for row in rows:
            period = row.get("月份") or row.get("季度") or row.get("日期") or row.get("时间")
            canonical = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
            record_id = hashlib.sha256((kind + "\0" + canonical).encode("utf-8")).hexdigest()
            normalized_rows.append({
                "source_record_id": record_id,
                "dataset_id": "macro_industry_market_time_series",
                "feed": kind,
                "period_raw": period,
                "first_public_at": None,
                "known_at": None,
                "captured_at": captured,
                "source": "AkShare." + kind,
                "raw_record_file": f"raw/{raw_path.name}",
                "raw_payload_sha256": raw_hash,
                "source_record": row,
            })
        normalized_payload = "".join(
            json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in normalized_rows
        ).encode("utf-8")
        atomic_write(normalized_path, normalized_payload)
        snapshot = {
            "snapshot_key": snapshot_key, "feed": kind,
            "raw_file": f"raw/{raw_path.name}", "raw_sha256": raw_hash,
            "normalized_file": f"normalized/{normalized_path.name}",
            "normalized_sha256": hashlib.sha256(normalized_payload).hexdigest(),
            "row_count": len(rows), "captured_at": captured,
        }
        if prior is None:
            checkpoint["snapshots"].append(snapshot)
        else:
            checkpoint["snapshots"] = [
                snapshot if item.get("snapshot_key") == snapshot_key else item
                for item in checkpoint["snapshots"]
            ]
        known[snapshot_key] = snapshot
        # Persist both layers before marking this provider snapshot complete.
        checkpoint["in_progress_task"] = None
        checkpoint["last_attempt"] = {"feed": kind, "status": "candidate_rows_acquired", "snapshot_key": snapshot_key}
        checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
        if pause > 0:
            time.sleep(pause)
        tasks.append({"feed": kind, "status": "candidate_rows_acquired", "row_count": len(rows), "snapshot_key": snapshot_key})
        counts["new_rows"] += len(rows)

    aggregate = []
    seen = set()
    for snapshot in sorted(checkpoint["snapshots"], key=lambda x: (x["feed"], x["snapshot_key"])):
        path = out / snapshot["normalized_file"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != snapshot["normalized_sha256"]:
            counts["failed"] += 1
            tasks.append({"feed": snapshot["feed"], "status": "failed", "error": "normalized snapshot missing or hash mismatch"})
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = (row.get("source_record_id"), row.get("raw_payload_sha256"))
            if key not in seen:
                seen.add(key)
                aggregate.append(json.dumps(row, ensure_ascii=False, default=str))
    aggregate_payload = ("\n".join(aggregate) + ("\n" if aggregate else "")).encode("utf-8")
    atomic_write(data, aggregate_payload)
    counts["rows"] = len(aggregate)
    checkpoint_bytes = checkpoint_path.read_bytes()
    manifest = {
        "dataset_id": "macro_industry_market_time_series",
        "sources": ["AkShare.macro_china_cpi", "AkShare.macro_china_ppi", "AkShare.macro_china_gdp", "AkShare.macro_china_money_supply"],
        "tasks": tasks, "counts": counts,
        "snapshots": checkpoint["snapshots"],
        "raw_dir": raw_dir.name, "normalized_dir": normalized_dir.name,
        "data_file": data.name, "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "checkpoint_file": checkpoint_path.name, "checkpoint_sha256": hashlib.sha256(checkpoint_bytes).hexdigest(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "strict_pit_ready": False,
        "limitations": [
            "This collector covers four national macro series only; it does not yet cover industry prices, inventories, capacity, profit pools or broad market time series.",
            "Provider period labels are retained raw; first-public and known-at timestamps are not inferred from period labels.",
            "Historical source revisions are preserved as new provider snapshots when payload hashes change; release calendars and first-publication timestamps remain unverified.",
            "Empty responses are empty_unverified and remain retryable, not proof of no data.",
        ],
    }
    atomic_write(out / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="artifacts/macro-economic-series")
    args = parser.parse_args()
    try:
        result = collect(args.output_dir)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
