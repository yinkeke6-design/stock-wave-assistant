#!/usr/bin/env python3
"""Merge the 20 BaoStock collection artifacts into one auditable dataset."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import shutil

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="artifact-input")
    p.add_argument("--output", default="merged-dataset")
    p.add_argument("--expected-shards", type=int, default=20)
    a = p.parse_args()
    root, out = Path(a.input), Path(a.output)
    out.mkdir(parents=True, exist_ok=True)

    manifests = sorted(root.glob("**/manifest.json"))
    by_index = {}
    for path in manifests:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            shard_index = int(data["shard_index"])
            if shard_index in by_index:
                raise RuntimeError(f"duplicate artifact for shard {shard_index}: {path}")
            if shard_index not in range(a.expected_shards):
                raise RuntimeError(f"unexpected shard index {shard_index} in {path}")
            by_index[shard_index] = (path.parent, data)
        except Exception as exc:
            raise RuntimeError(f"invalid shard manifest {path}: {exc}") from exc
    expected = set(range(a.expected_shards))
    missing = sorted(expected - set(by_index))
    if missing:
        raise RuntimeError(f"missing shard manifests: {missing}")

    # Never publish a merged dataset when any shard reports per-security failures.
    for index in sorted(by_index):
        folder, manifest = by_index[index]
        manifest_errors = manifest.get("errors") or []
        error_path = folder / "errors.json"
        if not error_path.exists():
            raise RuntimeError(f"missing errors.json for shard {index}")
        try:
            file_errors = json.loads(error_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"invalid errors.json for shard {index}: {exc}") from exc
        if manifest_errors or file_errors:
            raise RuntimeError(
                f"shard {index} has {max(len(manifest_errors), len(file_errors))} "
                "recorded stock errors; refusing to publish partial merged data"
            )
        if manifest_errors != file_errors:
            raise RuntimeError(f"manifest/errors.json mismatch for shard {index}")

    daily_total = factor_total = 0
    errors = []
    shard_summaries = []
    securities = {}
    daily_fields = None
    factor_fields = None

    with gzip.open(out / "daily_all.csv.gz", "wt", newline="", encoding="utf-8") as daily_out:
        daily_writer = None
        for index in range(a.expected_shards):
            folder, manifest = by_index[index]
            daily_path = folder / "daily.csv.gz"
            if not daily_path.exists():
                raise RuntimeError(f"missing daily file for shard {index}")
            with gzip.open(daily_path, "rt", newline="", encoding="utf-8") as source:
                reader = csv.DictReader(source)
                if daily_fields is None:
                    daily_fields = reader.fieldnames
                    daily_writer = csv.DictWriter(daily_out, fieldnames=daily_fields)
                    daily_writer.writeheader()
                elif reader.fieldnames != daily_fields:
                    raise RuntimeError(f"daily schema mismatch in shard {index}")
                for row in reader:
                    daily_writer.writerow(row)
                    daily_total += 1

            sec_path = folder / "securities.csv"
            if sec_path.exists():
                with open(sec_path, newline="", encoding="utf-8-sig") as source:
                    for row in csv.DictReader(source):
                        if row.get("code"):
                            securities.setdefault(row["code"], row)
            err_path = folder / "errors.json"
            if err_path.exists():
                errors.extend(json.loads(err_path.read_text(encoding="utf-8")))
            shard_summaries.append({
                "shard_index": index,
                "selected_securities": manifest.get("selected_securities", 0),
                "daily_rows": manifest.get("daily_rows", 0),
                "adjust_factor_rows": manifest.get("adjust_factor_rows", 0),
                "first_daily_date": manifest.get("first_daily_date"),
                "last_daily_date": manifest.get("last_daily_date"),
            })

    with gzip.open(out / "adjust_factors_all.csv.gz", "wt", newline="", encoding="utf-8") as factor_out:
        factor_writer = None
        for index in range(a.expected_shards):
            folder, _ = by_index[index]
            factor_path = folder / "adjust_factors.csv.gz"
            if not factor_path.exists():
                continue
            with gzip.open(factor_path, "rt", newline="", encoding="utf-8") as source:
                reader = csv.reader(source)
                header = next(reader, None)
                if not header:
                    continue
                if factor_fields is None:
                    factor_fields = header
                    factor_writer = csv.writer(factor_out)
                    factor_writer.writerow(factor_fields)
                elif header != factor_fields:
                    raise RuntimeError(f"adjustment-factor schema mismatch in shard {index}")
                for row in reader:
                    factor_writer.writerow(row)
                    factor_total += 1

    if securities:
        columns = sorted({key for row in securities.values() for key in row})
        with open(out / "securities.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            for code in sorted(securities):
                writer.writerow(securities[code])

    # Preserve the separate Beijing-market probe collected by shard zero.
    bse_dirs = list(root.glob("**/bse-probe"))
    bse_manifest = None
    if bse_dirs:
        shutil.copytree(bse_dirs[0], out / "bse-probe", dirs_exist_ok=True)
        bse_manifest_path = out / "bse-probe" / "bse_probe_manifest.json"
        if bse_manifest_path.exists():
            bse_manifest = json.loads(bse_manifest_path.read_text(encoding="utf-8"))
    bse_complete = bool(bse_manifest and bse_manifest.get("coverage_complete"))

    first_dates = [x["first_daily_date"] for x in shard_summaries if x["first_daily_date"]]
    last_dates = [x["last_daily_date"] for x in shard_summaries if x["last_daily_date"]]
    manifest = {
        "source": "BaoStock public Python SDK",
        "shard_count_expected": a.expected_shards,
        "shard_count_merged": len(by_index),
        "security_master_unique_rows": len(securities),
        "daily_rows_merged": daily_total,
        "adjust_factor_rows_merged": factor_total,
        "first_daily_date": min(first_dates) if first_dates else None,
        "last_daily_date": max(last_dates) if last_dates else None,
        "errors": errors,
        "quality_status": ("partial_with_errors" if errors else "partial_bse_coverage" if not bse_complete or not bool(bse_manifest and bse_manifest.get("historical_delisted_bse_coverage")) else "collected_no_recorded_errors"),
        "bse_current_universe_complete": bse_complete,
        "bse_historical_delisted_coverage": bool(bse_manifest and bse_manifest.get("historical_delisted_bse_coverage")),
        "shards": shard_summaries,
        "limitations": [
            "This merged BaoStock dataset covers the securities present in the BaoStock stock master; current Beijing Stock Exchange daily bars are stored separately in bse-probe and historical delisted BSE coverage is not yet validated.",
            "Raw OHLCV and adjustment factors are separate; no future-adjusted prices are used as execution prices.",
            "Historical daily price limits, point-in-time ST/board rules, and point-in-time fundamentals require additional sources."
        ]
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
