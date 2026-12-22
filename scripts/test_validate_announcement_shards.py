import json, hashlib
from pathlib import Path
from scripts.validate_announcement_shards import validate

def test_missing_shard_is_failure(tmp_path):
    result=validate(tmp_path,2)
    assert not result["passed"]
    assert any(x["issue"]=="missing_shard_manifest" for x in result["issues"])

def test_complete_shard_set_checks_hashes_and_calendar_accounting(tmp_path):
    for i in range(2):
        folder=tmp_path/f"shard-{i}"; folder.mkdir()
        data=folder/"rows.jsonl.gz"; data.write_bytes(b"data"+bytes([i]))
        daily=folder/"daily.json"; daily.write_text(json.dumps([{"date":"2020-01-01","status":"success"}]))
        manifest={"shard_index":i,"shard_count":2,"requested_calendar_days":2,
                  "queried_calendar_days":1,"successful_days":1,"empty_unverified_days":0,
                  "failed_days":[],"data_file":data.name,"data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
                  "daily_status_file":daily.name,"deduplicated_records":1}
        (folder/"manifest_20200101.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,2)
    assert result["passed"]
    assert result["queried_calendar_days"]==2
    assert result["strict_pit_ready"] is False

def test_hash_mismatch_is_failure(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"actual")
    daily=folder/"daily.json"; daily.write_text("[]")
    m={"shard_index":0,"shard_count":1,"requested_calendar_days":1,"queried_calendar_days":1,
       "failed_days":[],"data_file":data.name,"data_sha256":"wrong","daily_status_file":daily.name}
    (folder/"manifest_1.json").write_text(json.dumps(m))
    result=validate(tmp_path,1)
    assert any(x["issue"]=="data_sha256_mismatch" for x in result["issues"])
