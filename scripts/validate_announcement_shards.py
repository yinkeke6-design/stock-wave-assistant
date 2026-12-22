#!/usr/bin/env python3
"""Validate that all announcement shards produced auditable artifacts."""
import argparse, hashlib, json
from pathlib import Path

def validate(root, expected_shards=20):
    root=Path(root)
    manifests=sorted(root.glob("**/manifest_*.json"))
    issues=[]; found={}
    for path in manifests:
        try: m=json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            issues.append({"file":str(path),"issue":"invalid_manifest","detail":repr(exc)}); continue
        idx=m.get("shard_index"); count=m.get("shard_count")
        if count != expected_shards or not isinstance(idx,int) or not 0 <= idx < expected_shards:
            issues.append({"file":str(path),"issue":"invalid_shard_identity"}); continue
        if idx in found:
            # A cache may contain older manifests; use newest by filename stamp.
            if path.name > found[idx][0].name: found[idx]=(path,m)
        else: found[idx]=(path,m)
    for idx in range(expected_shards):
        if idx not in found:
            issues.append({"shard":idx,"issue":"missing_shard_manifest"})
            continue
        path,m=found[idx]
        data=path.parent / m.get("data_file","")
        if not data.is_file():
            issues.append({"shard":idx,"issue":"missing_data_file"})
        elif hashlib.sha256(data.read_bytes()).hexdigest() != m.get("data_sha256"):
            issues.append({"shard":idx,"issue":"data_sha256_mismatch"})
        if m.get("failed_days"):
            issues.append({"shard":idx,"issue":"failed_calendar_dates","count":len(m["failed_days"])})
        daily=path.parent / m.get("daily_status_file","")
        if not daily.is_file():
            issues.append({"shard":idx,"issue":"missing_daily_status"})
        else:
            rows=json.loads(daily.read_text(encoding="utf-8"))
            if len(rows) != m.get("queried_calendar_days"):
                issues.append({"shard":idx,"issue":"daily_status_count_mismatch"})
    queried=sum(found[i][1].get("queried_calendar_days",0) for i in found)
    requested=max((found[i][1].get("requested_calendar_days",0) for i in found),default=0)
    if len(found)==expected_shards and queried != requested:
        issues.append({"issue":"shard_partition_total_mismatch","queried":queried,"requested":requested})
    return {"expected_shards":expected_shards,"found_shards":len(found),"queried_calendar_days":queried,
            "requested_calendar_days":requested,"empty_unverified_days":sum(found[i][1].get("empty_unverified_days",0) for i in found),
            "deduplicated_records":sum(found[i][1].get("deduplicated_records",0) for i in found),
            "issues":issues,"passed":not issues,"strict_pit_ready":False}

def main():
    p=argparse.ArgumentParser(); p.add_argument("--root",required=True); p.add_argument("--expected-shards",type=int,default=20)
    a=p.parse_args(); result=validate(a.root,a.expected_shards)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result["passed"] else 1)
if __name__=="__main__": main()
