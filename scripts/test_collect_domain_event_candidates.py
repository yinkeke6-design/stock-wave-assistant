import gzip, importlib.util, json
from datetime import date
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("event_candidates",Path(__file__).with_name("collect_domain_event_candidates.py"))
m=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)

def test_calendar_shards_are_disjoint_and_complete():
    start=date(1990,12,19); end=date(2026,12,21)
    shards=[list(m.shard_dates(start,end,i,8)) for i in range(8)]
    flat=[d for part in shards for d in part]
    assert len(flat)==(end-start).days+1
    assert len(set(flat))==len(flat)

def test_recovered_date_removed_from_failure_list():
    state={"failed_dates":[{"date":"2024-01-01","error":"timeout"},{"date":"2024-01-02","error":"timeout"}]}
    m.clear_date_failure(state,"2024-01-01")
    assert state["failed_dates"]==[{"date":"2024-01-02","error":"timeout"}]

def test_manifest_counts_include_restored_date_files(tmp_path):
    payload={"domain":"D4_business_technology"}
    with gzip.open(tmp_path/"2024-01-01.jsonl.gz","wt",encoding="utf-8") as f:
        f.write(json.dumps(payload)+"\n")
    total,counts=m.summarize_candidate_files(tmp_path)
    assert total==1
    assert counts["D4_business_technology"]==1
