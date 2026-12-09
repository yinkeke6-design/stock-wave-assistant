#!/usr/bin/env python3
"""Synthetic integration test for the 20-shard merge pipeline."""
import csv
import gzip
import json
import subprocess
import sys
import tempfile
from pathlib import Path

def write_gzip(path, header, rows):
    with gzip.open(path, "wt", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)

def main():
    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "input"
        out = Path(temp) / "output"
        for index in range(20):
            folder = root / f"shard-{index}"
            folder.mkdir(parents=True)
            write_gzip(folder / "daily.csv.gz",
                       ["date", "code", "open", "close"],
                       [[f"2026-01-{index+1:02d}", f"sh.{600000+index}", "10", "11"]])
            write_gzip(folder / "adjust_factors.csv.gz",
                       ["code", "date", "factor"],
                       [[f"sh.{600000+index}", "2026-01-01", "1.0"]])
            (folder / "securities.csv").write_text(
                "code,code_name,status\n"
                f"sh.{600000+index},TEST{index},1\n", encoding="utf-8")
            (folder / "errors.json").write_text("[]", encoding="utf-8")
            manifest = {
                "shard_index": index,
                "selected_securities": 1,
                "daily_rows": 1,
                "adjust_factor_rows": 1,
                "first_daily_date": f"2026-01-{index+1:02d}",
                "last_daily_date": f"2026-01-{index+1:02d}",
            }
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        bse = root / "shard-0" / "bse-probe"
        bse.mkdir()
        (bse / "bse_probe_manifest.json").write_text(json.dumps({
            "coverage_complete": True,
            "historical_delisted_bse_coverage": False,
        }), encoding="utf-8")
        subprocess.run([
            sys.executable, str(repo / "scripts" / "merge_baostock_shards.py"),
            "--input", str(root), "--output", str(out), "--expected-shards", "20"
        ], check=True)
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["shard_count_merged"] == 20
        assert manifest["security_master_unique_rows"] == 20
        assert manifest["daily_rows_merged"] == 20
        assert manifest["adjust_factor_rows_merged"] == 20
        assert manifest["bse_current_universe_complete"] is True
        assert manifest["bse_historical_delisted_coverage"] is False
        assert manifest["quality_status"] == "partial_bse_coverage"
        with gzip.open(out / "daily_all.csv.gz", "rt", encoding="utf-8") as f:
            assert sum(1 for _ in f) == 21
        # A shard with any recorded stock error must never be merged as complete.
        failed_folder = root / "shard-0"
        recorded_error = [{"code": "sh.600000", "stage": "history", "error": "synthetic failure"}]
        (failed_folder / "errors.json").write_text(json.dumps(recorded_error), encoding="utf-8")
        failed_manifest = json.loads((failed_folder / "manifest.json").read_text(encoding="utf-8"))
        failed_manifest["errors"] = recorded_error
        (failed_folder / "manifest.json").write_text(json.dumps(failed_manifest), encoding="utf-8")
        rejected = subprocess.run([
            sys.executable, str(repo / "scripts" / "merge_baostock_shards.py"),
            "--input", str(root), "--output", str(Path(temp) / "must-not-publish"),
            "--expected-shards", "20"
        ], capture_output=True, text=True)
        assert rejected.returncode != 0
        assert "refusing to publish partial merged data" in rejected.stderr
        duplicate_folder = root / "duplicate-shard-0"
        duplicate_folder.mkdir()
        (duplicate_folder / "manifest.json").write_text(
            (failed_folder / "manifest.json").read_text(encoding="utf-8"), encoding="utf-8")
        duplicate = subprocess.run([
            sys.executable, str(repo / "scripts" / "merge_baostock_shards.py"),
            "--input", str(root), "--output", str(Path(temp) / "must-not-merge-duplicate"),
            "--expected-shards", "20"
        ], capture_output=True, text=True)
        assert duplicate.returncode != 0
        assert "duplicate artifact for shard 0" in duplicate.stderr
        print("PASS: 20 synthetic shards merged; failed and duplicate shards correctly rejected.")

if __name__ == "__main__":
    main()
