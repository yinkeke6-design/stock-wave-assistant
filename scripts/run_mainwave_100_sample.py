#!/usr/bin/env python3
"""Deterministic 100-security historical main-wave discovery using existing BaoStock data."""
from __future__ import annotations
import argparse, json, subprocess, sys
from pathlib import Path
import duckdb

def run(daily: str, factors: str, output: str, sample_size: int = 100) -> None:
    if sample_size != 100:
        raise ValueError("This overnight batch is deliberately fixed at 100 securities")
    daily_p, factor_p = Path(daily).resolve(), Path(factors).resolve()
    out = Path(output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='5GB'")
    con.execute("SET temp_directory='/tmp/duckdb-mainwave-100-spill'")
    qd, qf = str(daily_p).replace("'", "''"), str(factor_p).replace("'", "''")
    con.execute(f"""
      CREATE TEMP TABLE universe AS
      SELECT code, min(try_cast(date AS DATE)) first_date,
             max(try_cast(date AS DATE)) last_date, count(*) bar_rows
      FROM read_csv_auto('{qd}', header=true, compression='gzip', all_varchar=true)
      WHERE code IS NOT NULL AND try_cast(date AS DATE) IS NOT NULL
      GROUP BY code
    """)
    # Deterministic hash sample across the complete historical universe.
    # Includes delisted/inactive securities present in the source; no future return ranking.
    con.execute("""
      CREATE TEMP TABLE selected AS
      SELECT code, CAST(first_date AS VARCHAR) first_date,
             CAST(last_date AS VARCHAR) last_date, bar_rows
      FROM universe ORDER BY hash(code), code LIMIT 100
    """)
    selected = con.execute("SELECT code, first_date, last_date, bar_rows FROM selected ORDER BY code").fetchall()
    if len(selected) != 100:
        raise RuntimeError(f"Expected 100 securities, found {len(selected)}")
    codes = [r[0] for r in selected]
    con.execute(f"""
      COPY (
        SELECT * FROM read_csv_auto('{qd}', header=true, compression='gzip', all_varchar=true)
        WHERE code IN (SELECT code FROM selected)
      ) TO '/tmp/mainwave100_daily.csv.gz'
      (HEADER, DELIMITER ',', COMPRESSION GZIP)
    """)
    con.execute(f"""
      COPY (
        SELECT * FROM read_csv_auto('{qf}', header=true, compression='gzip', all_varchar=true)
        WHERE code IN (SELECT code FROM selected)
      ) TO '/tmp/mainwave100_factors.csv.gz'
      (HEADER, DELIMITER ',', COMPRESSION GZIP)
    """)
    con.close()
    subprocess.run([
      sys.executable, "scripts/discover_main_wave_events.py",
      "--daily", "/tmp/mainwave100_daily.csv.gz",
      "--factors", "/tmp/mainwave100_factors.csv.gz",
      "--output", str(out), "--cooldown", "120"
    ], check=True)
    report = json.loads(out.read_text(encoding="utf-8"))
    report["sample_design"] = {
      "requested_securities": 100, "actual_securities": len(codes),
      "method": "deterministic hash sample of distinct codes in the pinned historical daily dataset; not ranked by future returns",
      "codes": codes,
      "security_coverage": [
        {"code": r[0], "first_date": r[1], "last_date": r[2], "daily_rows": r[3]}
        for r in selected
      ],
      "limitations": "A reproducible exploratory sample, not a statistically representative stratified sample. Industry metadata is not joined. The underlying BaoStock universe may contain survivorship and historical coverage gaps."
    }
    report["status"] = "exploratory_100_security_main_wave_discovery_not_strategy"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"sampled_securities": len(codes), "events": report["summary"]["events"],
                      "unique_stocks_with_events": report["summary"]["unique_stocks"],
                      "by_year": report["summary"]["by_year"]}, ensure_ascii=False))

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--daily", required=True); p.add_argument("--factors", required=True)
    p.add_argument("--output", required=True); p.add_argument("--sample-size", type=int, default=100)
    a=p.parse_args()
    run(a.daily,a.factors,a.output,a.sample_size)
