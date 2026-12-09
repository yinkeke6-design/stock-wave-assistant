#!/usr/bin/env python3
"""Merge monthly BaoStock industry snapshot shard summaries and validate complete coverage."""
import argparse,csv,gzip,json
from collections import defaultdict
from pathlib import Path

def merge(input_dir,output_path,expected_shards=4):
    root=Path(input_dir)
    summaries=sorted(root.glob("industry-summary-*.json"))
    if len(summaries)!=expected_shards:
        raise SystemExit(f"Expected {expected_shards} shard summaries, found {len(summaries)}")
    parts=[json.loads(p.read_text(encoding="utf-8")) for p in summaries]
    indices={p.get("shard_index") for p in parts}
    if indices!=set(range(expected_shards)):
        raise SystemExit(f"Incomplete shard index set: {indices}")
    snapshots=sorted((x for p in parts for x in p["snapshots"]),key=lambda x:x["date"])
    dates=[x["date"] for x in snapshots]
    if len(dates)!=len(set(dates)):
        raise SystemExit("Duplicate month-end snapshot dates across shards")
    csv_files=sorted(root.glob("industry-snapshots-*.csv.gz"))
    if len(csv_files)!=expected_shards:
        raise SystemExit(f"Expected {expected_shards} CSV shards, found {len(csv_files)}")
    codes=set(); rows_written=0
    for path in csv_files:
        with gzip.open(path,"rt",newline="",encoding="utf-8") as f:
            reader=csv.DictReader(f)
            if not {"snapshot_date","code","industry"}.issubset(reader.fieldnames or []):
                raise SystemExit(f"Unexpected columns in {path.name}")
            for row in reader:
                if row.get("code"): codes.add(row["code"])
                rows_written+=1
    class_counts=defaultdict(int)
    for part in parts:
        for name,count in part["coverage"].get("classification_types_row_counts",{}).items():
            class_counts[name]+=count
    coverage={
      "first_snapshot":min(dates),"last_snapshot":max(dates),
      "requested_months":sum(p["coverage"]["requested_months"] for p in parts),
      "nonempty_months":sum(p["coverage"]["nonempty_months"] for p in parts),
      "failed_months":sum(p["coverage"]["failed_months"] for p in parts),
      "unique_codes_seen":len(codes),"rows_written":rows_written,
      "calendar_trading_days":parts[0].get("calendar_trading_days"),
      "classification_types_row_counts":dict(class_counts),
      "csv_gzip_files":[p.name for p in csv_files],
      "shard_count":expected_shards
    }
    merged={"schema_version":2,"source":"BaoStock query_trade_dates + monthly query_stock_industry snapshots",
      "snapshot_frequency":parts[0]["snapshot_frequency"],"start_date":parts[0]["start_date"],
      "requested_snapshots":coverage["requested_months"],"snapshots":snapshots,
      "limitations":parts[0]["limitations"],"coverage":coverage}
    if coverage["failed_months"] or coverage["nonempty_months"]<max(1,int(coverage["requested_months"]*.9)):
        raise SystemExit(f"Coverage validation failed: {coverage}")
    out=Path(output_path); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(merged,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(coverage,ensure_ascii=False,indent=2),flush=True)
    return merged

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="industry-shards")
    p.add_argument("--output",default="industry-output/industry-summary.json")
    p.add_argument("--expected-shards",type=int,default=4)
    a=p.parse_args()
    merge(a.input,a.output,a.expected_shards)

if __name__=="__main__": main()
