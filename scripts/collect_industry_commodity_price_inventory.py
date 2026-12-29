#!/usr/bin/env python3
"""Collect commodity spot/basis and warehouse-receipt snapshots with checkpoints."""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path


def rows_of(value):
    if value is None or (hasattr(value, "empty") and value.empty):
        return []
    if hasattr(value, "to_dict"):
        return value.to_dict(orient="records")
    if isinstance(value, list):
        return [dict(row) for row in value]
    raise TypeError("unsupported response: " + type(value).__name__)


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


def flatten_result(result):
    rows = []
    if isinstance(result, dict):
        for category, value in result.items():
            for row in rows_of(value):
                rows.append({"commodity_or_category": str(category), "source_record": row})
    else:
        rows = [{"source_record": row} for row in rows_of(result)]
    return rows


def collect(trade_date, outdir, commodities=None, providers=None):
    if len(trade_date) != 8 or not trade_date.isdigit():
        raise ValueError("trade_date must be YYYYMMDD")
    datetime.strptime(trade_date, "%Y%m%d")
    commodities = commodities or ["铜", "铝", "螺纹钢"]
    if providers is None:
        ak = importlib.import_module("akshare")
        providers = {
            "daily_spot_basis": lambda: ak.futures_spot_price(trade_date),
            "shfe_warehouse_receipt": lambda: (getattr(ak, "futures_warehouse_receipt_shfe", None) or getattr(ak, "futures_shfe_warehouse_receipt"))(date=trade_date),
            "spot_history": lambda: {name: ak.futures_spot_sys(symbol=name, indicator="市场价格") for name in commodities},
        }
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    raw_dir = out / "raw"
    normalized_dir = out / "normalized"
    raw_dir.mkdir(exist_ok=True)
    normalized_dir.mkdir(exist_ok=True)
    data = out / "industry_commodity_observations.jsonl"
    checkpoint_path = out / "checkpoint.json"
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("schema_version") != 1 or not isinstance(checkpoint.get("snapshots"), list):
            raise ValueError("invalid industry-commodity checkpoint; refusing unsafe restart")
    else:
        checkpoint = {"schema_version": 1, "snapshots": []}
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    known = {x.get("snapshot_key"): x for x in checkpoint["snapshots"] if isinstance(x, dict)}
    tasks = []
    counts = {"rows": 0, "new_rows": 0, "empty_unverified": 0, "failed": 0, "unchanged": 0, "recovered": 0}

    for feed, provider in sorted(providers.items()):
        captured = datetime.now(timezone.utc).isoformat()
        # Persist an attempt boundary before the remote call so forced termination
        # can recover even when the provider stalls before returning any rows.
        checkpoint["in_progress_feed"] = feed
        checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        try:
            flattened = flatten_result(provider())
        except Exception as exc:
            checkpoint["in_progress_feed"] = None
            checkpoint["last_attempt"] = {"feed": feed, "status": "failed", "attempted_at": captured}
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
            atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            tasks.append({"feed": feed, "status": "failed", "error": f"{type(exc).__name__}: {exc}"})
            counts["failed"] += 1
            continue
        if not flattened:
            checkpoint["in_progress_feed"] = None
            checkpoint["last_attempt"] = {"feed": feed, "status": "empty_unverified", "attempted_at": captured}
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
            atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            tasks.append({"feed": feed, "status": "empty_unverified", "row_count": 0})
            counts["empty_unverified"] += 1
            continue

        raw_lines = [
            json.dumps(row, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")) + "\n"
            for row in flattened
        ]
        raw_payload = "".join(raw_lines).encode("utf-8")
        raw_hash = hashlib.sha256(raw_payload).hexdigest()
        snapshot_key = hashlib.sha256((trade_date + "\0" + feed + "\0" + raw_hash).encode("utf-8")).hexdigest()
        raw_path = raw_dir / f"{trade_date}_{feed}_{raw_hash}.jsonl"
        normalized_path = normalized_dir / f"{trade_date}_{feed}_{raw_hash}.jsonl"
        prior = known.get(snapshot_key)

        if raw_path.is_file() and normalized_path.is_file():
            if prior is None:
                recovered = {
                    "snapshot_key": snapshot_key, "trade_date": trade_date, "feed": feed,
                    "raw_file": f"raw/{raw_path.name}", "raw_sha256": raw_hash,
                    "normalized_file": f"normalized/{normalized_path.name}",
                    "normalized_sha256": hashlib.sha256(normalized_path.read_bytes()).hexdigest(),
                    "row_count": len(flattened), "captured_at": captured,
                }
                checkpoint["snapshots"].append(recovered)
                known[snapshot_key] = recovered
                atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                tasks.append({"feed": feed, "status": "recovered_snapshot", "row_count": len(flattened)})
                counts["recovered"] += 1
            else:
                tasks.append({"feed": feed, "status": "unchanged", "row_count": len(flattened), "snapshot_key": snapshot_key})
                counts["unchanged"] += 1
            continue

        atomic_write(raw_path, raw_payload)
        normalized_rows = []
        for item in flattened:
            source_row = item["source_record"]
            period = source_row.get("日期") or source_row.get("date")
            canonical = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
            record_id = hashlib.sha256((trade_date + "\0" + feed + "\0" + canonical).encode("utf-8")).hexdigest()
            normalized_rows.append({
                "source_record_id": record_id,
                "dataset_id": "industry_supply_demand_profit_chain",
                "feed": feed,
                "query_trade_date": trade_date,
                "period_raw": period,
                "commodity_or_category": item.get("commodity_or_category"),
                "first_public_at": None,
                "known_at": None,
                "captured_at": captured,
                "source": "AkShare",
                "raw_record_file": f"raw/{raw_path.name}",
                "raw_payload_sha256": raw_hash,
                "source_record": source_row,
            })
        normalized_payload = "".join(
            json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in normalized_rows
        ).encode("utf-8")
        atomic_write(normalized_path, normalized_payload)
        snapshot = {
            "snapshot_key": snapshot_key, "trade_date": trade_date, "feed": feed,
            "raw_file": f"raw/{raw_path.name}", "raw_sha256": raw_hash,
            "normalized_file": f"normalized/{normalized_path.name}",
            "normalized_sha256": hashlib.sha256(normalized_payload).hexdigest(),
            "row_count": len(flattened), "captured_at": captured,
        }
        if prior is None:
            checkpoint["snapshots"].append(snapshot)
        else:
            checkpoint["snapshots"] = [
                snapshot if item.get("snapshot_key") == snapshot_key else item
                for item in checkpoint["snapshots"]
            ]
        known[snapshot_key] = snapshot
        checkpoint["in_progress_feed"] = None
        checkpoint["last_attempt"] = {"feed": feed, "status": "candidate_rows_acquired", "attempted_at": captured}
        checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
        if pause > 0:
            time.sleep(pause)
        tasks.append({"feed": feed, "status": "candidate_rows_acquired", "row_count": len(flattened), "snapshot_key": snapshot_key})
        counts["new_rows"] += len(flattened)

    aggregate = []
    seen = set()
    for snapshot in sorted(checkpoint["snapshots"], key=lambda x: (x["trade_date"], x["feed"], x["snapshot_key"])):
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
        "dataset_id": "industry_supply_demand_profit_chain",
        "sources": ["AkShare.futures_spot_price", "AkShare.futures_warehouse_receipt_shfe (renamed from futures_shfe_warehouse_receipt)", "AkShare.futures_spot_sys"],
        "query_trade_date": trade_date, "commodities": commodities,
        "tasks": tasks, "counts": counts, "snapshots": checkpoint["snapshots"],
        "raw_dir": raw_dir.name, "normalized_dir": normalized_dir.name,
        "data_file": data.name, "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "checkpoint_file": checkpoint_path.name, "checkpoint_sha256": hashlib.sha256(checkpoint_bytes).hexdigest(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "strict_pit_ready": False,
        "limitations": [
            "This is a partial commodity price/basis and SHFE warehouse-receipt subset, not complete industry supply-demand/profit-pool coverage.",
            "SHFE warehouse receipt history requires day-by-day acquisition; DCE warehouse receipt endpoint is currently blocked by anti-scraping according to provider docs.",
            "100ppi spot history coverage and exact historical publication timestamps require independent validation.",
            "No company-level capacity, utilization, production cost or realized profit is inferred.",
            "Empty responses are empty_unverified and remain retryable, not proof of no data.",
        ],
    }
    atomic_write(out / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trade-date", required=True)
    parser.add_argument("--output-dir", default="artifacts/industry-commodity")
    parser.add_argument("--commodities", default="铜,铝,螺纹钢")
    args = parser.parse_args()
    try:
        result = collect(args.trade_date, args.output_dir, [x.strip() for x in args.commodities.split(",") if x.strip()])
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
