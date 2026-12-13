#!/usr/bin/env python3
"""Merge financial PIT collection shards with coverage and duplicate-key checks."""
import argparse,csv,gzip,json
from pathlib import Path

def merge(input_dir,output,summary_path,expected_shards=8):
    root=Path(input_dir)
    summaries=sorted(root.glob("financial-summary-*.json"))
    files=sorted(root.glob("financial-shard-*.csv.gz"))
    if len(summaries)!=expected_shards or len(files)!=expected_shards:
        raise SystemExit(f"Expected {expected_shards} financial shards; summaries={len(summaries)} files={len(files)}")
    parts=[json.loads(p.read_text(encoding="utf-8")) for p in summaries]
    if {p["shard_index"] for p in parts}!=set(range(expected_shards)):
        raise SystemExit("Financial shard index set is incomplete")
    total_requests=sum(p["requests"] for p in parts)
    total_errors=sum(p["failed_requests"] for p in parts)
    total_rows=0; codes=set(); keys=set()
    out=Path(output);out.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(out,"wt",newline="",encoding="utf-8") as dst:
        writer=csv.DictWriter(dst,fieldnames=["table","code","pubDate","statDate","payload_json"])
        writer.writeheader()
        for path in files:
            with gzip.open(path,"rt",newline="",encoding="utf-8") as src:
                reader=csv.DictReader(src)
                for row in reader:
                    key=(row["table"],row["code"],row["pubDate"],row["statDate"])
                    if key in keys: raise SystemExit(f"Duplicate financial PIT key: {key}")
                    keys.add(key);codes.add(row["code"]);writer.writerow(row);total_rows+=1
    summary={"schema_version":1,"status":"COLLECTED_PIT_FINANCIAL_DATA",
      "shards":expected_shards,"codes_with_rows":len(codes),
      "requests":total_requests,"failed_requests":total_errors,
      "failure_rate":total_errors/total_requests if total_requests else 1,
      "rows_written":total_rows,"tables":["profit","growth","operation","balance","cash_flow"],
      "period_start":"2025Q1","period_end":"2026Q4",
      "pit_join_key":["code","pubDate","statDate"],
      "rule":"Only use rows where pubDate <= event_date; do not treat statDate as publication date.",
      "source":"BaoStock; point-in-time availability is based on returned pubDate."}
    Path(summary_path).write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    if total_requests==0 or total_errors/total_requests>0.02: raise SystemExit("Financial PIT coverage gate failed")
    return summary

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="financial-shards")
    p.add_argument("--output",default="financial-output/financial-pit.csv.gz")
    p.add_argument("--summary",default="financial-output/financial-pit-summary.json")
    p.add_argument("--expected-shards",type=int,default=8)
    a=p.parse_args()
    merge(a.input,a.output,a.summary,a.expected_shards)

if __name__=="__main__":main()
