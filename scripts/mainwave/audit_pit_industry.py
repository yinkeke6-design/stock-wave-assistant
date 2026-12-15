#!/usr/bin/env python3
"""Streaming point-in-time industry shard audit; reports evidence, never repairs data."""
from __future__ import annotations
import argparse, csv, gzip, hashlib, json, re, sqlite3, tempfile
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

REQUIRED = {"snapshot_date", "updateDate", "code", "code_name", "industry", "industryClassification"}
CODE_RE = re.compile(r"^(?:(?:sh|sz|bj)\\.)?\\d{6}$", re.I)

def parse_day(value: str):
    value = (value or "").strip()[:10]
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None

def audit(root: Path, output: Path):
    shards = sorted(root.rglob("*.csv.gz"))
    report = {
        "schema_version": "pit-industry-audit-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_dir": str(root),
        "shard_count": len(shards),
        "scope": "Streaming shard/schema/date/code/duplicate and PIT timestamp audit. Does not prove economic correctness or full daily coverage.",
        "totals": {"rows": 0, "invalid_snapshot_dates": 0, "invalid_update_dates": 0,
                   "invalid_codes": 0, "empty_industry": 0, "update_before_snapshot": 0,
                   "update_after_snapshot": 0, "duplicate_snapshot_code": 0},
        "snapshot_dates": {"min": None, "max": None, "count": 0},
        "files": [],
        "status": "FAILED"
    }
    if not shards:
        report["reason"] = "No *.csv.gz shards found"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\\n", encoding="utf-8")
        return 2

    # Disk-backed uniqueness check avoids retaining millions of keys in RAM.
    with tempfile.TemporaryDirectory(prefix="pit-industry-audit-") as td:
        db = sqlite3.connect(str(Path(td) / "keys.sqlite"))
        db.execute("CREATE TABLE seen (snapshot_date TEXT NOT NULL, code TEXT NOT NULL, PRIMARY KEY(snapshot_date, code))")
        global_snaps = set()
        schema_failures = 0
        for shard in shards:
            item = {"file": shard.name, "bytes": shard.stat().st_size, "rows": 0,
                    "missing_columns": [], "invalid_snapshot_dates": 0, "invalid_update_dates": 0,
                    "invalid_codes": 0, "empty_industry": 0, "update_before_snapshot": 0,
                    "update_after_snapshot": 0, "duplicate_snapshot_code": 0,
                    "snapshot_min": None, "snapshot_max": None, "sha256_compressed": None}
            h = hashlib.sha256()
            with shard.open("rb") as raw:
                for chunk in iter(lambda: raw.read(1024*1024), b""):
                    h.update(chunk)
            item["sha256_compressed"] = h.hexdigest()
            try:
                with gzip.open(shard, "rt", encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream)
                    headers = set(reader.fieldnames or [])
                    item["missing_columns"] = sorted(REQUIRED - headers)
                    if item["missing_columns"]:
                        schema_failures += 1
                    for row in reader:
                        item["rows"] += 1
                        report["totals"]["rows"] += 1
                        sd_raw = (row.get("snapshot_date") or "").strip()
                        ud_raw = (row.get("updateDate") or "").strip()
                        code = (row.get("code") or "").strip().lower()
                        sd, ud = parse_day(sd_raw), parse_day(ud_raw)
                        if not sd:
                            item["invalid_snapshot_dates"] += 1
                        else:
                            ds = sd.isoformat()
                            global_snaps.add(ds)
                            item["snapshot_min"] = ds if item["snapshot_min"] is None else min(item["snapshot_min"], ds)
                            item["snapshot_max"] = ds if item["snapshot_max"] is None else max(item["snapshot_max"], ds)
                        if not ud_raw or (ud_raw.lower() not in {"none","null","nan"} and not ud):
                            item["invalid_update_dates"] += 1
                        if not CODE_RE.fullmatch(code):
                            item["invalid_codes"] += 1
                        if not (row.get("industry") or "").strip():
                            item["empty_industry"] += 1
                        if sd and ud:
                            if ud < sd: item["update_before_snapshot"] += 1
                            if ud > sd: item["update_after_snapshot"] += 1
                        if sd and CODE_RE.fullmatch(code):
                            try:
                                db.execute("INSERT INTO seen VALUES (?,?)", (sd.isoformat(), code))
                            except sqlite3.IntegrityError:
                                item["duplicate_snapshot_code"] += 1
            except Exception as exc:
                item["read_error"] = f"{type(exc).__name__}: {exc}"
                schema_failures += 1
            for key in ("invalid_snapshot_dates","invalid_update_dates","invalid_codes","empty_industry",
                        "update_before_snapshot","update_after_snapshot","duplicate_snapshot_code"):
                report["totals"][key] += item[key]
            report["files"].append(item)
        db.close()

    report["snapshot_dates"] = {
        "min": min(global_snaps) if global_snaps else None,
        "max": max(global_snaps) if global_snaps else None,
        "count": len(global_snaps)
    }
    hard_errors = sum(report["totals"][k] for k in
                      ("invalid_snapshot_dates","invalid_codes","empty_industry","duplicate_snapshot_code"))
    report["status"] = "STRUCTURE_AND_KEYS_CLEAN_WITH_PIT_FLAGS" if schema_failures == 0 and hard_errors == 0 else "QUALITY_GAPS_FOUND"
    report["interpretation"] = "updateDate after snapshot_date is reported, not automatically treated as invalid; confirm provider semantics before using it as an effective-time guard."
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "shards": len(shards), "rows": report["totals"]["rows"],
                      "snapshot_dates": report["snapshot_dates"], "totals": report["totals"]}, ensure_ascii=False))
    # Data-quality findings are reportable evidence, not an execution failure.\n    # Fail only when a shard is unreadable or required schema is absent.\n    return 1 if schema_failures else 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--industry-dir", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    raise SystemExit(audit(args.industry_dir, args.output))
