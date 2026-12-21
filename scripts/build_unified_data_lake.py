#!/usr/bin/env python3
"""Build a read-only, source-preserving DuckDB staging lake for the four A-share sources.

This importer never edits upstream files and never treats staged data as PIT-approved.
It accepts exported CNEquity/a-hist files, a tdx2db DuckDB file, and Hithink JSON artifacts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import duckdb


def ident(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_]+", "_", value).strip("_").lower()
    if not value or value[0].isdigit():
        value = "t_" + value
    return value[:120]


def quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def record_file(con, source: str, path: Path, table: str, status: str, detail: str = ""):
    con.execute(
        """INSERT INTO source_files VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [source, str(path), table, status, detail,
         path.stat().st_size if path.exists() else None,
         datetime.now(timezone.utc).isoformat()],
    )


def ingest_columnar_dir(con, source: str, root: Path):
    if not root.exists():
        print(f"[SKIP] {source}: directory not supplied")
        return
    files = sorted(p for p in root.rglob("*") if p.is_file() and (p.suffix.lower() in {".parquet", ".csv"} or p.name.lower().endswith(".csv.gz")))
    for path in files:
        digest = hashlib.sha1(str(path.relative_to(root)).encode()).hexdigest()[:8]
        table = ident(f"raw_{source}_{path.stem}_{digest}")
        try:
            p = str(path.resolve()).replace("'", "''")
            if path.name.lower().endswith((".parquet", ".pq")):
                reader = f"read_parquet('{p}', union_by_name=true)"
            else:
                reader = f"read_csv_auto('{p}', header=true, union_by_name=true, all_varchar=true)"
            con.execute(f"CREATE OR REPLACE TABLE {quote(table)} AS SELECT * FROM {reader}")
            count = con.execute(f"SELECT COUNT(*) FROM {quote(table)}").fetchone()[0]
            record_file(con, source, path, table, "staged", f"rows={count}")
            print(f"[OK] {source}: {path.name} -> {table} ({count} rows)")
        except Exception as exc:
            record_file(con, source, path, table, "error", f"{type(exc).__name__}: {exc}")
            print(f"[WARN] {source}: {path.name}: {type(exc).__name__}: {exc}")


def ingest_tdx(con, db_path: Path):
    if not db_path.exists():
        print("[SKIP] tdx2db: DuckDB file not supplied")
        return
    con.execute(f"ATTACH '{str(db_path.resolve()).replace(chr(39), chr(39)*2)}' AS tdx_source (READ_ONLY)")
    names = con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_catalog='tdx_source'"
    ).fetchall()
    for (name,) in names:
        target = ident("raw_tdx2db_" + name)
        try:
            con.execute(f"CREATE OR REPLACE TABLE {quote(target)} AS SELECT * FROM tdx_source.main.{quote(name)}")
            count = con.execute(f"SELECT COUNT(*) FROM {quote(target)}").fetchone()[0]
            record_file(con, "tdx2db", db_path, target, "staged", f"table={name}; rows={count}")
            print(f"[OK] tdx2db: {name} -> {target} ({count} rows)")
        except Exception as exc:
            record_file(con, "tdx2db", db_path, target, "error", f"{type(exc).__name__}: {exc}")


def ingest_hithink_json(con, root: Path):
    if not root.exists():
        print("[SKIP] hithink: JSON artifact directory not supplied")
        return
    for path in sorted(root.rglob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            table = ident("raw_hithink_" + path.stem)
            con.execute(f"CREATE OR REPLACE TABLE {quote(table)} AS SELECT ?::JSON AS payload", [json.dumps(payload, ensure_ascii=False)])
            record_file(con, "hithink", path, table, "staged", "raw JSON preserved; endpoint-specific mapping pending")
            print(f"[OK] hithink: {path.name} -> {table}")
        except Exception as exc:
            record_file(con, "hithink", path, "", "error", f"{type(exc).__name__}: {exc}")
            print(f"[WARN] hithink: {path.name}: {type(exc).__name__}: {exc}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--database", default="unified-data/staging.duckdb")
    p.add_argument("--cnequity-dir", default="")
    p.add_argument("--a-hist-dir", default="")
    p.add_argument("--tdx2db-db", default="")
    p.add_argument("--hithink-dir", default="")
    args = p.parse_args()
    output = Path(args.database)
    output.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(output))
    con.execute("""CREATE TABLE IF NOT EXISTS source_files (
        source VARCHAR, path VARCHAR, table_name VARCHAR, status VARCHAR,
        detail VARCHAR, file_size_bytes BIGINT, ingested_at_utc VARCHAR
    )""")
    if args.cnequity_dir:
        ingest_columnar_dir(con, "cnequity", Path(args.cnequity_dir))
    if args.a_hist_dir:
        ingest_columnar_dir(con, "a_hist_dataset", Path(args.a_hist_dir))
    if args.tdx2db_db:
        ingest_tdx(con, Path(args.tdx2db_db))
    if args.hithink_dir:
        ingest_hithink_json(con, Path(args.hithink_dir))
    summary = con.execute(
        "SELECT source, status, COUNT(*) AS files FROM source_files GROUP BY source, status ORDER BY source, status"
    ).fetchall()
    con.close()
    print(json.dumps({"database": str(output), "source_file_status": summary,
                      "warning": "Raw staging only. Do not use for backtests until schema mapping, source coverage, adjustment basis, and PIT audits pass."},
                     ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
