#!/usr/bin/env python3
"""Merge resumable financial PIT shards using the collector's schema."""
import argparse,csv,gzip,json,os,tempfile
from pathlib import Path

FIELDS=["table","code","pubDate","statDate","payload_json"]

def merge(input_dir,output,summary_path,expected_shards=8):
    root=Path(input_dir)
    summaries=sorted(root.glob("financial-summary-*.json"))
    files=sorted(root.glob("financial-shard-*.csv.gz"))
    if len(summaries)!=expected_shards or len(files)!=expected_shards:
        raise SystemExit(f"Expected {expected_shards} financial shards; summaries={len(summaries)} files={len(files)}")
    parts=[json.loads(p.read_text(encoding="utf-8")) for p in summaries]
    if {p.get("shard_index") for p in parts}!=set(range(expected_shards)):
        raise SystemExit("Financial shard index set is incomplete")
    by_index={p["shard_index"]:p for p in parts}
    if len({p.get("shard_count") for p in parts})!=1 or next(iter({p.get("shard_count") for p in parts}))!=expected_shards:
        raise SystemExit("Financial shard_count metadata mismatch")
    if len({(p.get("start_year"),p.get("end_year")) for p in parts})!=1:
        raise SystemExit("Financial shard year ranges differ")
    total_expected=sum(p.get("requests_expected",0) for p in parts)
    total_attempted=sum(p.get("requests_attempted_this_run",0) for p in parts)
    total_skipped=sum(p.get("requests_skipped_from_checkpoint",0) for p in parts)
    states={}
    for p in parts:
        for state,count in p.get("request_states",{}).items():
            states[state]=states.get(state,0)+int(count)
    total_failed=states.get("failed",0)
    if total_expected<=0 or states.get("success",0)+states.get("empty",0)+total_failed>total_expected:
        raise SystemExit("Financial request-state counts exceed or do not match expected universe")
    out=Path(output); out.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=out.name+".",suffix=".tmp",dir=out.parent); os.close(fd)
    total_rows=0; codes=set(); keys=set()
    try:
        with gzip.open(tmp,"wt",newline="",encoding="utf-8") as dst:
            writer=csv.DictWriter(dst,fieldnames=FIELDS); writer.writeheader()
            for path in files:
                with gzip.open(path,"rt",newline="",encoding="utf-8") as src:
                    reader=csv.DictReader(src)
                    if reader.fieldnames!=FIELDS: raise SystemExit(f"Unexpected financial shard schema: {path.name}")
                    for row in reader:
                        if not row.get("pubDate") or not row.get("statDate"): raise SystemExit("Financial row missing PIT dates")
                        key=(row["table"],row["code"],row["pubDate"],row["statDate"])
                        if key in keys: raise SystemExit(f"Duplicate financial PIT key: {key}")
                        keys.add(key); codes.add(row["code"]); writer.writerow(row); total_rows+=1
        os.replace(tmp,out)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    start_year,end_year=next(iter({(p["start_year"],p["end_year"]) for p in parts}))
    summary={"schema_version":2,"status":"COLLECTED_PIT_FINANCIAL_DATA_NOT_YET_COVERAGE_VALIDATED",
      "shards":expected_shards,"codes_with_rows":len(codes),"request_states":states,
      "requests_expected":total_expected,"requests_attempted_this_run":total_attempted,
      "requests_skipped_from_checkpoint":total_skipped,"failed_requests":total_failed,
      "failure_rate":total_failed/total_expected,"rows_written":total_rows,
      "start_year":start_year,"end_year":end_year,"tables":["profit","growth","operation","balance","cash_flow"],
      "pit_join_key":["code","pubDate","statDate"],
      "rule":"Only use rows where pubDate <= event_date; statDate is the reporting period, not publication date.",
      "empty_semantics":"Successful empty API responses are not proof that no filing existed.",
      "source":"BaoStock; availability is based on returned pubDate."}
    sp=Path(summary_path); sp.parent.mkdir(parents=True,exist_ok=True)
    sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    if total_failed/max(total_expected,1)>0.02: raise SystemExit("Financial PIT collection failure rate exceeds 2%")
    return summary

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",default="financial-shards"); p.add_argument("--output",default="financial-output/financial-pit.csv.gz")
    p.add_argument("--summary",default="financial-output/financial-pit-summary.json"); p.add_argument("--expected-shards",type=int,default=8)
    a=p.parse_args(); merge(a.input,a.output,a.summary,a.expected_shards)

if __name__=="__main__": main()
