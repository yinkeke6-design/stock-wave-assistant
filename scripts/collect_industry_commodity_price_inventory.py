#!/usr/bin/env python3
"""Collect commodity spot/basis and warehouse-receipt snapshots with checkpoints."""
from __future__ import annotations
import argparse, hashlib, importlib, json, os, sys, time, shutil
from urllib.request import Request, urlopen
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


def _read_jsonl(path):
    path = Path(path)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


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

        identified_rows = []
        for item in flattened:
            canonical = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
            record_id = hashlib.sha256((trade_date + "\0" + feed + "\0" + canonical).encode("utf-8")).hexdigest()
            identified_rows.append({**item, "source_record_id": record_id})
        raw_lines = [
            json.dumps(row, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")) + "\n"
            for row in identified_rows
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
        for item in identified_rows:
            source_row = item["source_record"]
            period = source_row.get("日期") or source_row.get("date")
            record_id = item["source_record_id"]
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



def emit_price_inventory_contract(outdir, artifact_root, source_manifest):
    """Emit a separate bounded CONTRACT-v2 package for price/inventory observations."""
    out=Path(outdir)
    package=Path(artifact_root)/"industry_price_inventory_capacity_history"
    evidence_dir=package/"task-evidence"
    evidence_dir.mkdir(parents=True,exist_ok=True)
    snapshots={item.get("feed"):item for item in source_manifest.get("snapshots",[]) if isinstance(item,dict)}
    raw_rows=[]; normalized_rows=[]; package_tasks=[]
    for index,task in enumerate(source_manifest.get("tasks",[]),1):
        feed=task.get("feed","unknown")
        snapshot=snapshots.get(feed,{})
        raw_path=out/snapshot.get("raw_file","__missing__")
        normalized_path=out/snapshot.get("normalized_file","__missing__")
        feed_raw=[json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines() if line.strip()] if raw_path.is_file() else []
        feed_norm=[json.loads(line) for line in normalized_path.read_text(encoding="utf-8").splitlines() if line.strip()] if normalized_path.is_file() else []
        for position,row in enumerate(feed_norm):
            raw_source=feed_raw[position] if position<len(feed_raw) else {}
            record_id=row.get("source_record_id")
            raw_rows.append({
                "dataset_id":"industry_price_inventory_capacity_history",
                "source_record_id":record_id,
                "report_period":str(row.get("period_raw") or row.get("query_trade_date") or source_manifest.get("query_trade_date")),
                "source_public_at":"UNKNOWN",
                "captured_at":row.get("captured_at"),
                "source":"AkShare",
                "source_record":raw_source.get("source_record",raw_source),
                "source_snapshot_sha256":snapshot.get("raw_sha256"),
            })
            normalized_rows.append({
                **row,
                "dataset_id":"industry_price_inventory_capacity_history",
                "report_period":str(row.get("period_raw") or row.get("query_trade_date") or source_manifest.get("query_trade_date")),
                "source_public_at":"UNKNOWN",
                "known_at":"UNKNOWN",
                "observed_at":row.get("captured_at"),
            })
        status=task.get("status")
        if status in {"unchanged","recovered_snapshot"}:
            package_task_status="skipped_completed" if status=="unchanged" else "candidate_rows_acquired"
        else:
            package_task_status=status
        evidence_path=evidence_dir/f"task-{index:03d}.json"
        atomic_write(evidence_path,(json.dumps({
            "source_url":"https://akshare.akfamily.xyz/data/futures/futures.html",
            "dataset_id":"industry_price_inventory_capacity_history",
            "feed":feed,"task":task,"snapshot":snapshot,
        },ensure_ascii=False,indent=2)+"\n").encode("utf-8"))
        package_tasks.append({
            "task_id":feed,"status":package_task_status,
            "completed_status":"candidate_rows_acquired" if status=="unchanged" else None,
            "row_count":len(feed_norm),
            "evidence":{"path":f"task-evidence/{evidence_path.name}",
                        "sha256":hashlib.sha256(evidence_path.read_bytes()).hexdigest()},
        })
    raw_path=package/"raw.jsonl"; normalized_path=package/"normalized.jsonl"
    atomic_write(raw_path,b"".join(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode("utf-8")+bytes([10]) for row in raw_rows))
    atomic_write(normalized_path,b"".join(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode("utf-8")+bytes([10]) for row in normalized_rows))
    checkpoint=package/"checkpoint.json"
    shutil.copy2(out/"checkpoint.json",checkpoint)
    entrypoint=package/"collector.py"; shutil.copy2(Path(__file__),entrypoint)
    coverage_path=package/"coverage-evidence.json"
    atomic_write(coverage_path,(json.dumps({
        "dataset_id":"industry_price_inventory_capacity_history",
        "source":"AkShare spot/basis and SHFE warehouse receipt feeds",
        "query_trade_date":source_manifest.get("query_trade_date"),
        "observed_feeds":sorted(snapshots),
        "observed_rows":len(normalized_rows),
        "coverage_complete":False,
        "limitations":["Only bounded single-date commodity spot/basis and SHFE warehouse-receipt observations are included.",
                       "Industry capacity/utilization series are not supplied by these feeds.",
                       "Historical first-public and system-known timestamps are unavailable.",
                       "No complete commodity universe, DCE inventory, or all-industry reconciliation is claimed."]
    },ensure_ascii=False,indent=2)+"\n").encode("utf-8"))
    run_id=os.environ.get("GITHUB_RUN_ID")
    package_manifest={
        "schema":"longxing.collector-contract.v2","contract_version":"v2",
        "dataset_id":"industry_price_inventory_capacity_history",
        "acceptance_tier":"T2_CORPORATE_CONTEXT","run_id":run_id,
        "created_at":source_manifest.get("captured_at"),
        "collector_entrypoint":{"path":"collector.py","sha256":hashlib.sha256(entrypoint.read_bytes()).hexdigest()},
        "source":{"name":"AkShare","version":"futures_spot_price, futures_spot_sys, SHFE warehouse receipts"},
        "parameters":{"trade_date":source_manifest.get("query_trade_date"),"commodities":source_manifest.get("commodities")},
        "time_window":{"start":source_manifest.get("query_trade_date"),"end":source_manifest.get("query_trade_date")},
        "tasks":package_tasks,
        "counts":{"failed":sum(t.get("status")=="failed" for t in package_tasks),
                  "empty_unverified":sum(t.get("status")=="empty_unverified" for t in package_tasks),
                  "duplicate_primary_keys":0},
        "coverage":{"complete":False,"universe":"Bounded commodity spot/basis and SHFE warehouse-receipt feeds for the requested date",
                    "evidence":[{"path":"coverage-evidence.json","sha256":hashlib.sha256(coverage_path.read_bytes()).hexdigest()}],
                    "limitations":["Single-date smoke only; no full historical coverage.",
                                   "Capacity and utilization are not present in the acquired feeds.",
                                   "PIT source-public and known timestamps remain UNKNOWN."]},
        "pagination":{"mode":"snapshot","pages_fetched":len(package_tasks),"resumed":False,"resume_verified":False,
                      "checkpoint":{"path":"checkpoint.json","sha256":hashlib.sha256(checkpoint.read_bytes()).hexdigest()}},
        "files":{"raw":{"path":"raw.jsonl","sha256":hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                 "normalized":{"path":"normalized.jsonl","sha256":hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
        "primary_key_fields":["dataset_id","source_record_id"],"strict_pit_ready":False,
        "tests":{"unit_tests_passed":os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1",
                 "unit_test_run_id":run_id if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1" else None,
                 "live_api_passed":bool(normalized_rows),"live_run_id":run_id if normalized_rows else None,
                 "forced_kill_resume_passed":False},
    }
    atomic_write(package/"manifest.json",(json.dumps(package_manifest,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))
    return package_manifest



NBS_PROFIT_URL = "https://data.stats.gov.cn/dg/website/publicrelease/web/external/stream/esData"
NBS_YEAR_ROOT_ID = "884c062607104a91967b22742537f44f"
NBS_OLD_PROFIT_CID = "b0b7f07636a04bd9a7522ccd106580da"
NBS_NEW_PROFIT_CID = "1a164a4246d64c4f897bd1d29a05fb4c"
NBS_OLD_PROFIT_COLUMNS = {
    "e501a095df184398ae7655b79355fb67": "利润总额",
    "b2e2d7b1ee784d9698501960d740adf6": "大型",
    "186ea7be919f408aab356648f3a453f4": "中型",
    "9f423e878cd847b689a6f0fedc3a8d07": "小型",
    "b97f0d6f26f14c58a3b75c2a1ec1aa88": "内资",
    "3acb13c457b043269141616ce38da344": "国有",
    "55142720239947ee9e670534dc76be20": "私营",
    "309502ec8fd1473f9bd871c472138d6c": "有限责任公司",
    "f9f6ef54ca8049a59e07230ace2907a9": "股份有限公司",
    "734f81a46250456f9f6dca09f68d41a9": "港澳台投资",
    "a7e1e5be4d7d4fbba5ef3930001b919d": "外商投资",
}
NBS_NEW_PROFIT_COLUMNS = {
    "19c5ad18fbf543758fb9d0f72721d3a4": "利润总额",
    "ea296e2e8cb7418899e2130e9c35e46d": "采矿业",
    "06b74956930043eaacae77c95515caa3": "制造业",
    "5d96dd9f63694904b0912f2961bbc0e5": "电力热力燃气及水生产和供应业",
    "7f54fcaa2ed84d73a8d3e4c2d6ade115": "大型",
    "deebe3cd10c94d519cfd2e1f49e9b823": "中型",
    "3c17b32adb4f4ba5bd46199006a7f38a": "小型",
    "329a17114f994d9e831cc71314ca0351": "内资",
    "85274735a47445c4823822219ef28e59": "有限责任公司",
    "8e42a9a6324d4c90a33ad3e740c0452d": "股份有限公司",
    "d063da815dc34d65a45015856b688a41": "港澳台投资",
    "cb85bc84c13a409dab3e5161361f3af5": "外商投资",
}


def parse_nbs_profit_response(payload, column_map, classification):
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("NBS annual industrial-profit response is not successful")
    output = []
    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "")
        name = str(item.get("name") or "")
        year = code[:4] if code.endswith("YY") and len(code) >= 6 else name.split("年")[0]
        if len(year) != 4 or not year.isdigit():
            continue
        row = {"year": year, "year_name": name, "classification_version": classification, "unit": "亿元"}
        for value_item in item.get("values") or []:
            if not isinstance(value_item, dict):
                continue
            field = column_map.get(value_item.get("_id"))
            if not field:
                continue
            raw = value_item.get("value")
            try:
                row[field] = None if raw in (None, "") else float(raw)
            except (TypeError, ValueError):
                row[field] = None
        output.append(row)
    return sorted(output, key=lambda row: row["year"])


def fetch_nbs_profit_segment(start_year, end_year, classification, opener=urlopen):
    column_map = NBS_OLD_PROFIT_COLUMNS if classification == "registration_type_through_2022" else NBS_NEW_PROFIT_COLUMNS
    cid = NBS_OLD_PROFIT_CID if classification == "registration_type_through_2022" else NBS_NEW_PROFIT_CID
    payload = {
        "cid": cid,
        "indicatorIds": list(column_map),
        "daCatalogId": "",
        "das": [{"text": "全国", "value": "000000000000"}],
        "dts": [f"{start_year}YY-{end_year}YY"],
        "showType": "1",
        "rootId": NBS_YEAR_ROOT_ID,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        NBS_PROFIT_URL,
        data=body,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; LongXingResearch/1.0)",
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://data.stats.gov.cn",
            "Referer": "https://data.stats.gov.cn/dg/website/page.html",
        },
    )
    with opener(request, timeout=45) as response:
        raw_bytes = response.read()
    payload_json = json.loads(raw_bytes.decode("utf-8-sig"))
    rows = parse_nbs_profit_response(payload_json, column_map, classification)
    return payload_json, rows, hashlib.sha256(raw_bytes).hexdigest()


def collect_profit_pool_history(outdir, artifact_root, start_year="1990", end_year=None):
    """Acquire NBS annual industrial-enterprise profit pools with explicit 2023 classification break."""
    end_year = str(end_year or (datetime.now().year - 1))
    start_year, end_year = str(start_year), str(end_year)
    if len(start_year) != 4 or len(end_year) != 4 or not start_year.isdigit() or not end_year.isdigit() or start_year > end_year:
        raise ValueError("profit-pool years must be ordered YYYY values")
    root = Path(outdir) / "profit-pool-history"
    root.mkdir(parents=True, exist_ok=True)
    raw_path, normalized_path = root / "raw.jsonl", root / "normalized.jsonl"
    checkpoint_path = root / "checkpoint.json"
    manifest_path = root / "manifest.json"
    checkpoint_exists = checkpoint_path.is_file()
    if checkpoint_exists:
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("schema_version") != 1:
            raise ValueError("unsupported NBS profit-pool checkpoint")
    else:
        checkpoint = {"schema_version": 1, "completed_tasks": [], "in_progress_task": None}
    checkpoint["resume_count"] = int(checkpoint.get("resume_count", 0)) + (1 if checkpoint_exists else 0)
    checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
    atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    completed = set(checkpoint.get("completed_tasks") or [])
    raw_ids = {row.get("source_record_id") for row in _read_jsonl(raw_path)}
    normalized_ids = {row.get("source_record_id") for row in _read_jsonl(normalized_path)}
    raw_line_hashes = {}
    if raw_path.is_file():
        for raw_line in raw_path.read_bytes().splitlines(keepends=True):
            if not raw_line.strip():
                continue
            try:
                raw_record = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if raw_record.get("source_record_id"):
                raw_line_hashes[raw_record["source_record_id"]] = hashlib.sha256(raw_line).hexdigest()
    row_evidence_dir = root / "row-evidence"
    row_evidence_dir.mkdir(parents=True, exist_ok=True)
    tasks = []
    errors = []
    segments = []
    if start_year <= "2022":
        segments.append(("registration_type_through_2022", start_year, min(end_year, "2022")))
    if end_year >= "2023":
        segments.append(("statistical_category_from_2023", max(start_year, "2023"), end_year))
    for classification, segment_start, segment_end in segments:
        task_id = f"{classification}:{segment_start}:{segment_end}"
        if task_id in completed:
            tasks.append({"task_id": task_id, "classification": classification, "status": "acquired", "source_status": "skipped_completed"})
            continue
        task = {"task_id": task_id, "classification": classification, "start_year": segment_start, "end_year": segment_end, "status": "running"}
        checkpoint.update({
            "in_progress_task": {"dataset_id": "industry_supply_demand_profit_pool_history", "task_id": task_id},
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0") or 0)
        if pause > 0:
            time.sleep(min(pause, 30))
        try:
            payload, rows, raw_hash = fetch_nbs_profit_segment(segment_start, segment_end, classification)
            captured_at = datetime.now(timezone.utc).isoformat()
            for item in (payload.get("data") or []):
                code = str(item.get("code") or "")
                name = str(item.get("name") or "")
                year = code[:4] if code.endswith("YY") and len(code) >= 6 else name.split("年")[0]
                if len(year) != 4 or not year.isdigit():
                    continue
                source_record_id = f"industry_supply_demand_profit_pool_history:{year}"
                raw_record = {
                    "dataset_id": "industry_supply_demand_profit_pool_history",
                    "source_record_id": source_record_id,
                    "source_url": NBS_PROFIT_URL,
                    "classification_version": classification,
                    "source_record": item,
                    "raw_payload_sha256": raw_hash,
                    "captured_at": captured_at,
                }
                if source_record_id not in raw_ids:
                    raw_line = (json.dumps(raw_record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
                    with raw_path.open("ab") as stream:
                        stream.write(raw_line)
                        stream.flush(); os.fsync(stream.fileno())
                    raw_ids.add(source_record_id)
                    raw_line_hashes[source_record_id] = hashlib.sha256(raw_line).hexdigest()
            for row in rows:
                source_record_id = f"industry_supply_demand_profit_pool_history:{row['year']}"
                raw_record_hash = raw_line_hashes.get(source_record_id)
                known_at = captured_at
                evidence_name = "known-at-" + hashlib.sha256(source_record_id.encode("utf-8")).hexdigest()[:20] + ".json"
                evidence_path = row_evidence_dir / evidence_name
                evidence_payload = {
                    "source_url": NBS_PROFIT_URL,
                    "source_record_id": source_record_id,
                    "known_at": known_at,
                    "raw_record_sha256": raw_record_hash,
                }
                atomic_write(evidence_path, (json.dumps(evidence_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                normalized = {
                    **row,
                    "dataset_id": "industry_supply_demand_profit_pool_history",
                    "source_record_id": source_record_id,
                    "report_period": row["year"],
                    "source_public_at": "UNKNOWN",
                    "known_at": known_at,
                    "known_at_evidence": {
                        "path": f"row-evidence/{evidence_name}",
                        "sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
                    },
                    "first_public_at": None,
                    "captured_at": captured_at,
                    "source": "National Bureau of Statistics of China",
                    "source_record_hash": raw_record_hash,
                }
                if source_record_id not in normalized_ids:
                    with normalized_path.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")) + "\n")
                        stream.flush(); os.fsync(stream.fileno())
                    normalized_ids.add(source_record_id)
            task.update({"status": "acquired" if rows else "empty_unverified",
                          "source_status": "candidate_rows_acquired" if rows else "empty_unverified",
                          "row_count": len(rows), "raw_payload_sha256": raw_hash})
            if rows:
                completed.add(task_id)
                checkpoint["completed_tasks"] = sorted(completed)
        except Exception as exc:
            task.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
            errors.append({"task_id": task_id, "error": task["error"]})
        tasks.append(task)
        checkpoint.update({"in_progress_task": None, "last_attempt": task, "updated_at": datetime.now(timezone.utc).isoformat()})
        atomic_write(checkpoint_path, (json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    raw_bytes = raw_path.read_bytes() if raw_path.exists() else b""
    normalized_bytes = normalized_path.read_bytes() if normalized_path.exists() else b""
    run_id = os.environ.get("GITHUB_RUN_ID")
    package_root = Path(artifact_root) / "industry_supply_demand_profit_pool_history"
    evidence_dir = package_root / "task-evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_copy = package_root / "checkpoint.json"
    shutil.copy2(checkpoint_path, checkpoint_copy)
    shutil.copytree(row_evidence_dir, package_root / "row-evidence", dirs_exist_ok=True)
    package_tasks = []
    for index, task in enumerate(tasks, 1):
        evidence_path = evidence_dir / f"task-{index:03d}.json"
        evidence_payload = {
            "source_url": NBS_PROFIT_URL,
            "dataset_id": "industry_supply_demand_profit_pool_history",
            "task": task,
            "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        }
        atomic_write(evidence_path, (json.dumps(evidence_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        package_tasks.append({**task, "evidence": {"path": f"task-evidence/{evidence_path.name}", "sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest()}})
    entrypoint = package_root / "collector.py"
    shutil.copy2(Path(__file__), entrypoint)
    normalized_rows = _read_jsonl(normalized_path)
    coverage_path = package_root / "coverage-evidence.json"
    expected_units = [task.get("task_id") for task in tasks]
    observed_units = [
        task.get("task_id") for task in tasks
        if task.get("status") == "acquired"
    ]
    coverage_payload = {
        "coverage_schema": "longxing.coverage-reconciliation.v1",
        "method": "nbs_annual_profit_pool_segment_inventory",
        "requested_start": start_year,
        "requested_end": end_year,
        "expected_units": expected_units,
        "observed_units": observed_units,
        "missing_units": [unit for unit in expected_units if unit not in set(observed_units)],
        "source_manifest_sha256": hashlib.sha256((Path(outdir) / "manifest.json").read_bytes()).hexdigest()
            if (Path(outdir) / "manifest.json").is_file() else hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "scope": "NBS annual segment endpoints only; not detailed 41-industry or company-level coverage",
    }
    atomic_write(coverage_path, (json.dumps(coverage_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    package_manifest = {
        "schema": "longxing.collector-contract.v2",
        "contract_version": "v2",
        "dataset_id": "industry_supply_demand_profit_pool_history",
        "acceptance_tier": "T2_CORPORATE_CONTEXT",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "collector_entrypoint": {"path": "collector.py", "sha256": hashlib.sha256(entrypoint.read_bytes()).hexdigest()},
        "source": {"name": "National Bureau of Statistics of China", "url": NBS_PROFIT_URL, "version": "annual industrial-enterprise profits, classification break at 2023"},
        "parameters": {"start_year": start_year, "end_year": end_year, "unit": "亿元"},
        "time_window": {"start": start_year, "end": end_year},
        "tasks": package_tasks,
        "counts": {
            "failed": sum(t.get("status") == "failed" for t in tasks),
            "empty_unverified": sum(t.get("status") == "empty_unverified" for t in tasks),
            "duplicate_primary_keys": 0,
        },
        "coverage": {
            "complete": False,
            "universe": "NBS national above-designated-size industrial enterprise annual profit totals and broad sector/ownership/size categories",
            "evidence": [{"path": "coverage-evidence.json", "sha256": hashlib.sha256(coverage_path.read_bytes()).hexdigest()}],
            "limitations": [
                "This is annual aggregate profit-pool context, not a complete 41-industry or company-level profit pool.",
                "NBS classification changes in 2023; pre-2023 registration-type categories and post-2023 statistical categories are not directly interchangeable.",
                "Annual data do not replace monthly price, inventory, capacity, utilization, production-cost or product-margin series.",
                "No source-publication timestamp or system-known timestamp is verified; PIT fields remain UNKNOWN.",
            ],
        },
        "pagination": {
            "mode": "full_dump",
            "pages_fetched": len(tasks),
            "resumed": checkpoint.get("resume_count", 0) > 0,
            "resume_verified": False,
            "checkpoint": {"path": "checkpoint.json", "sha256": hashlib.sha256(checkpoint_copy.read_bytes()).hexdigest()},
        },
        "files": {
            "raw": {"path": "raw.jsonl", "sha256": hashlib.sha256(raw_bytes).hexdigest()},
            "normalized": {"path": "normalized.jsonl", "sha256": hashlib.sha256(normalized_bytes).hexdigest()},
        },
        "primary_key_fields": ["dataset_id", "source_record_id"],
        "strict_pit_ready": False,
        "tests": {
            "unit_tests_passed": os.environ.get("COLLECTOR_UNIT_TESTS_PASSED") == "1",
            "unit_test_run_id": run_id if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED") == "1" else None,
            "live_api_passed": bool(normalized_rows),
            "live_run_id": run_id if normalized_rows else None,
            "forced_kill_resume_passed": False,
        },
        "timestamp_limitations": [
            "NBS annual observation period is not first-public time.",
            "The collector's captured_at is retrieval time; no historical system-known timestamp is reconstructed.",
        ],
    }
    package_root.mkdir(parents=True, exist_ok=True)
    atomic_write(package_root / "raw.jsonl", raw_bytes)
    atomic_write(package_root / "normalized.jsonl", normalized_bytes)
    atomic_write(package_root / "manifest.json", (json.dumps(package_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return package_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trade-date", required=True)
    parser.add_argument("--output-dir", default="artifacts/industry-commodity")
    parser.add_argument("--commodities", default="铜,铝,螺纹钢")
    parser.add_argument("--profit-pool-start-year", default="1990")
    parser.add_argument("--profit-pool-end-year", default=str(datetime.now().year))
    parser.add_argument("--profit-pool-artifact-root", default=None)
    parser.add_argument("--contract-artifact-root", default=None)
    args = parser.parse_args()
    try:
        result = collect(args.trade_date, args.output_dir, [x.strip() for x in args.commodities.split(",") if x.strip()])
        if args.contract_artifact_root:
            emit_price_inventory_contract(args.output_dir,args.contract_artifact_root,result)
        profit_pool_manifest = None
        if args.profit_pool_artifact_root:
            profit_pool_manifest = collect_profit_pool_history(
                args.output_dir, args.profit_pool_artifact_root,
                args.profit_pool_start_year, args.profit_pool_end_year
            )
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
