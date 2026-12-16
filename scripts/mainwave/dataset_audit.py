#!/usr/bin/env python3
"""Streaming structural/quality audit for the BaoStock merged historical dataset.

This is a data-integrity gate, not a strategy backtest. It never repairs source data.
"""
from __future__ import annotations

import argparse
from array import array
import csv
import gzip
import hashlib
import json
import math
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

REQUIRED_DAILY = {
    "date", "code", "open", "high", "low", "close", "preclose",
    "volume", "amount", "adjustflag", "turn", "tradestatus", "pctChg", "isST",
}
REQUIRED_ADJUST = {"code", "dividOperateDate", "backAdjustFactor"}
REQUIRED_SECURITIES = {"code", "code_name", "ipoDate", "outDate", "status", "type"}


def audit_csv_gz(path: Path, required: set[str], kind: str) -> dict:
    result = {
        "file": path.name, "exists": path.is_file(), "bytes": path.stat().st_size if path.is_file() else 0,
        "rows": 0, "header": [], "missing_columns": [], "invalid_dates": 0,
        "invalid_codes": 0, "numeric_parse_errors": 0, "nonpositive_ohlc": 0,
        "ohlc_order_errors": 0, "negative_volume_or_amount": 0,
        "duplicate_adjacent_key": 0, "out_of_order_keys": 0,
        "key_order_monotonic": True, "duplicate_detection_complete": True,
        "date_min": None, "date_max": None,
        "year_rows": {}, "sample_errors": [], "out_of_order_samples": [], "duplicate_adjacent_samples": [],
        "numeric_missing_values": 0, "numeric_missing_by_column": {}, "numeric_invalid_by_column": {},
        "numeric_missing_samples": [], "ohlc_order_samples": [],
        "full_duplicate_key_count": None, "nonadjacent_duplicate_key_count": None,
        "duplicate_key_samples": [], "duplicate_detection_method": "adjacent_only_fallback",
        "key_encoding_skipped_rows": 0, "code_group_reentries": 0, "code_group_reentry_samples": [],
    }
    if not path.is_file():
        result["status"] = "MISSING"
        return result
    digest = hashlib.sha256()
    with gzip.open(path, "rb") as raw:
        while True:
            chunk = raw.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    result["sha256_compressed"] = digest.hexdigest()
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        result["header"] = reader.fieldnames or []
        result["missing_columns"] = sorted(required - set(result["header"]))
        previous_key = None
        previous_code = None
        last_date_by_code = {}
        seen_codes = set()
        key_buffer = array("Q")
        for row in reader:
            result["rows"] += 1
            d = (row.get("date") or row.get("dividOperateDate") or "").strip()[:10]
            code = (row.get("code") or "").strip().lower()
            key_is_valid = False
            if kind == "daily":
                try:
                    date.fromisoformat(d)
                    key_is_valid = True
                    result["year_rows"][d[:4]] = result["year_rows"].get(d[:4], 0) + 1
                    result["date_min"] = d if result["date_min"] is None else min(result["date_min"], d)
                    result["date_max"] = d if result["date_max"] is None else max(result["date_max"], d)
                except ValueError:
                    result["invalid_dates"] += 1
                if not (len(code) == 9 and code[2] == "." and code[:2] in {"sh", "sz", "bj"} and code[3:].isdigit()):
                    result["invalid_codes"] += 1
                nums = {}
                for key in ("open", "high", "low", "close", "preclose", "volume", "amount"):
                    raw_value = (row.get(key) or "").strip()
                    if not raw_value:
                        result["numeric_missing_values"] += 1
                        if len(result["numeric_missing_samples"]) < 20:
                            result["numeric_missing_samples"].append({"row": result["rows"], "code": code, "date": d, "column": key, "tradestatus": row.get("tradestatus"), "adjustflag": row.get("adjustflag")})
                        result["numeric_missing_by_column"][key] = result["numeric_missing_by_column"].get(key, 0) + 1
                        continue
                    try:
                        nums[key] = float(raw_value)
                        if not math.isfinite(nums[key]):
                            raise ValueError("non-finite")
                    except (TypeError, ValueError):
                        result["numeric_parse_errors"] += 1
                        result["numeric_invalid_by_column"][key] = result["numeric_invalid_by_column"].get(key, 0) + 1
                        if len(result["sample_errors"]) < 20:
                            result["sample_errors"].append({"row": result["rows"], "code": code, "date": d, "kind": "numeric_invalid", "column": key, "value": raw_value})
                if all(k in nums for k in ("open", "high", "low", "close")):
                    if min(nums[k] for k in ("open", "high", "low", "close")) <= 0:
                        result["nonpositive_ohlc"] += 1
                    if nums["high"] < max(nums["open"], nums["close"], nums["low"]) or nums["low"] > min(nums["open"], nums["close"], nums["high"]):
                        result["ohlc_order_errors"] += 1
                        if len(result["ohlc_order_samples"]) < 20:
                            result["ohlc_order_samples"].append({"row": result["rows"], "code": code, "date": d, "open": nums["open"], "high": nums["high"], "low": nums["low"], "close": nums["close"]})
                if nums.get("volume", 0) < 0 or nums.get("amount", 0) < 0:
                    result["negative_volume_or_amount"] += 1
                key = (code, d)
                valid_key = key_is_valid and len(code) == 9 and code[2] == "." and code[:2] in {"sh", "sz", "bj"} and code[3:].isdigit()
                if valid_key:
                    if previous_key == key:
                        result["duplicate_adjacent_key"] += 1
                        if len(result["duplicate_adjacent_samples"]) < 20:
                            result["duplicate_adjacent_samples"].append({"key": key, "row": result["rows"]})
                    if code != previous_code:
                        if code in seen_codes:
                            result["code_group_reentries"] += 1
                            if len(result["code_group_reentry_samples"]) < 20:
                                result["code_group_reentry_samples"].append({"code": code, "row": result["rows"]})
                        seen_codes.add(code)
                    previous_date = last_date_by_code.get(code)
                    if previous_date is not None and d < previous_date:
                        result["out_of_order_keys"] += 1
                        result["key_order_monotonic"] = False
                        if len(result["out_of_order_samples"]) < 20:
                            result["out_of_order_samples"].append({"previous_key": (code, previous_date), "current_key": key, "row": result["rows"]})
                    last_date_by_code[code] = d
                    previous_key = key
                    previous_code = code
                    market_id = {"sh": 0, "sz": 1, "bj": 2}[code[:2]]
                    key_buffer.append(((market_id * 1_000_000 + int(code[3:])) << 32) | int(d.replace("-", "")))
            elif kind == "adjust":
                try:
                    date.fromisoformat(d)
                    key_is_valid = True
                except ValueError:
                    result["invalid_dates"] += 1
                raw_factor = (row.get("backAdjustFactor") or "").strip()
                if not raw_factor:
                    result["numeric_missing_values"] += 1
                    result["numeric_missing_by_column"]["backAdjustFactor"] = result["numeric_missing_by_column"].get("backAdjustFactor", 0) + 1
                else:
                    try:
                        factor = float(raw_factor)
                        if not math.isfinite(factor) or factor <= 0:
                            raise ValueError("invalid factor")
                    except ValueError:
                        result["numeric_parse_errors"] += 1
                        result["numeric_invalid_by_column"]["backAdjustFactor"] = result["numeric_invalid_by_column"].get("backAdjustFactor", 0) + 1
                        if len(result["sample_errors"]) < 20:
                            result["sample_errors"].append({"row": result["rows"], "code": code, "date": d, "kind": "numeric_invalid", "column": "backAdjustFactor", "value": raw_factor})
                key = (code, d)
                valid_key = key_is_valid and len(code) == 9 and code[2] == "." and code[:2] in {"sh", "sz", "bj"} and code[3:].isdigit()
                if valid_key:
                    if previous_key == key:
                        result["duplicate_adjacent_key"] += 1
                        if len(result["duplicate_adjacent_samples"]) < 20:
                            result["duplicate_adjacent_samples"].append({"key": key, "row": result["rows"]})
                    if code != previous_code:
                        if code in seen_codes:
                            result["code_group_reentries"] += 1
                            if len(result["code_group_reentry_samples"]) < 20:
                                result["code_group_reentry_samples"].append({"code": code, "row": result["rows"]})
                        seen_codes.add(code)
                    previous_date = last_date_by_code.get(code)
                    if previous_date is not None and d < previous_date:
                        result["out_of_order_keys"] += 1
                        result["key_order_monotonic"] = False
                        if len(result["out_of_order_samples"]) < 20:
                            result["out_of_order_samples"].append({"previous_key": (code, previous_date), "current_key": key, "row": result["rows"]})
                    last_date_by_code[code] = d
                    previous_key = key
                    previous_code = code
                    market_id = {"sh": 0, "sz": 1, "bj": 2}[code[:2]]
                    key_buffer.append(((market_id * 1_000_000 + int(code[3:])) << 32) | int(d.replace("-", "")))
            if len(result["sample_errors"]) < 20 and (
                (kind == "daily" and (not d or not code))
                or (kind == "adjust" and (not d or not code))
            ):
                result["sample_errors"].append({"row": result["rows"], "date": d, "code": code})
    try:
        import numpy as np
        key_array = np.frombuffer(key_buffer, dtype=np.uint64)
        key_array.sort()
        duplicate_positions = np.flatnonzero(key_array[1:] == key_array[:-1])
        result["full_duplicate_key_count"] = int(duplicate_positions.size)
        result["nonadjacent_duplicate_key_count"] = max(
            0, result["full_duplicate_key_count"] - result["duplicate_adjacent_key"]
        )
        result["key_encoding_skipped_rows"] = max(0, result["rows"] - len(key_buffer))
        result["duplicate_detection_complete"] = result["key_encoding_skipped_rows"] == 0
        result["duplicate_detection_method"] = "numpy_sorted_uint64_code_date_keys"
        for pos in duplicate_positions[:20]:
            encoded = int(key_array[pos])
            code_id = encoded >> 32
            date_id = encoded & 0xFFFFFFFF
            market_id, digits = divmod(code_id, 1_000_000)
            market = ("sh", "sz", "bj")[market_id] if market_id in (0, 1, 2) else "??"
            date_text = f"{date_id // 10000:04d}-{(date_id // 100) % 100:02d}-{date_id % 100:02d}"
            result["duplicate_key_samples"].append({"code": f"{market}.{digits:06d}", "date": date_text})
    except Exception as exc:
        result["duplicate_detection_complete"] = False
        result["duplicate_detection_method"] = f"adjacent_only_fallback: {type(exc).__name__}"
    structural_ok = bool(result["rows"]) and not result["missing_columns"]
    result["status"] = "STRUCTURE_OK_WITH_QUALITY_FLAGS" if structural_ok else "FAILED"
    return result


def audit_securities(path: Path) -> dict:
    out = {"file": path.name, "exists": path.is_file(), "rows": 0, "active": 0, "inactive_or_delisted": 0, "missing_ipo_date": 0, "duplicate_codes": 0}
    if not path.is_file():
        out["status"] = "MISSING"
        return out
    seen_codes = set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        out["header"] = reader.fieldnames or []
        out["missing_columns"] = sorted(REQUIRED_SECURITIES - set(out["header"]))
        for row in reader:
            out["rows"] += 1
            code = (row.get("code") or "").strip().lower()
            if code in seen_codes:
                out["duplicate_codes"] += 1
            seen_codes.add(code)
            if (row.get("status") or "").strip() == "1":
                out["active"] += 1
            else:
                out["inactive_or_delisted"] += 1
            if not (row.get("ipoDate") or "").strip():
                out["missing_ipo_date"] += 1
    out["status"] = "STRUCTURE_OK_WITH_QUALITY_FLAGS" if out["rows"] and not out["missing_columns"] else "FAILED"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    base = args.data_dir
    report = {
        "schema_version": "dataset-audit-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "streaming structural and basic quality audit; no repairs; full duplicate-key counts use sorted uint64 (market,code,date) keys; date order is checked within each code, and code-group reentries are reported separately",
        "files": {
            "daily": audit_csv_gz(base / "daily_all.csv.gz", REQUIRED_DAILY, "daily"),
            "adjust_factors": audit_csv_gz(base / "adjust_factors_all.csv.gz", REQUIRED_ADJUST, "adjust"),
            "securities": audit_securities(base / "securities.csv"),
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: {"status": v.get("status"), "rows": v.get("rows"), "missing_columns": v.get("missing_columns", [])} for k, v in report["files"].items()}, ensure_ascii=False))
    return 0 if all(v.get("status") != "MISSING" and v.get("status") != "FAILED" for v in report["files"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
