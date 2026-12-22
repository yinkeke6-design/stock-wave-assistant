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
        daily=folder/"daily.json"; daily.write_text(json.dumps([{"date":f"2020-01-0{i+1}","status":"success"}]))
        manifest={"shard_index":i,"shard_count":2,"requested_start":"2020-01-01",
                  "requested_end":"2020-01-02","requested_calendar_days":2,
                  "queried_calendar_days":1,"successful_days":1,"empty_unverified_days":0,
                  "failed_days":[],"data_file":data.name,"data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
                  "daily_status_file":daily.name,"deduplicated_records":1}
        (folder/"manifest_20200101.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,2)
    assert result["passed"]
    assert result["queried_calendar_days"]==2
    assert result["strict_pit_ready"] is False
    assert result["provider_query_complete"] is True
    assert result["coverage_complete"] is False
    assert result["coverage_status"] == "source_reconciliation_required"

def test_hash_mismatch_is_failure(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"actual")
    daily=folder/"daily.json"; daily.write_text("[]")
    m={"shard_index":0,"shard_count":1,"requested_calendar_days":1,"queried_calendar_days":1,
       "failed_days":[],"data_file":data.name,"data_sha256":"wrong","daily_status_file":daily.name}
    (folder/"manifest_1.json").write_text(json.dumps(m))
    result=validate(tmp_path,1)
    assert any(x["issue"]=="data_sha256_mismatch" for x in result["issues"])


def test_daily_dates_must_match_stable_shard_partition(tmp_path):
    for i in range(2):
        folder=tmp_path/f"shard-{i}"; folder.mkdir()
        data=folder/"rows.gz"; data.write_bytes(b"payload"+bytes([i]))
        daily=folder/"daily.json"
        # For a 3-day range and two shards, shard 0 owns days 1 and 3,
        # shard 1 owns day 2. Repeating day 1 on shard 1 must be rejected.
        day="2020-01-01" if i == 0 else "2020-01-01"
        daily.write_text(json.dumps([{"date":day,"status":"success","row_count":1}]))
        manifest={"shard_index":i,"shard_count":2,"requested_start":"2020-01-01",
                  "requested_end":"2020-01-03","requested_calendar_days":3,
                  "queried_calendar_days":1,"successful_days":1,"empty_unverified_days":0,
                  "failed_days":[],"data_file":data.name,
                  "data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
                  "daily_status_file":daily.name,"deduplicated_records":1}
        (folder/f"manifest_2020010{i+1}.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,2)
    assert not result["passed"]
    assert any(x["issue"]=="daily_dates_do_not_match_shard_partition" for x in result["issues"])


def test_duplicate_daily_date_is_rejected(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"payload")
    daily=folder/"daily.json"
    daily.write_text(json.dumps([
        {"date":"2020-01-01","status":"success","row_count":1},
        {"date":"2020-01-01","status":"empty_unverified","row_count":0}
    ]))
    manifest={"shard_index":0,"shard_count":1,"requested_calendar_days":2,
              "queried_calendar_days":2,"failed_days":[],"data_file":data.name,
              "data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
              "daily_status_file":daily.name}
    (folder/"manifest_20200101.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,1)
    assert any(x["issue"]=="duplicate_daily_dates" for x in result["issues"])


def test_empty_unverified_dates_do_not_count_as_complete_coverage(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"payload")
    daily=folder/"daily.json"
    daily.write_text(json.dumps([{"date":"2020-01-01","status":"empty_unverified","row_count":0}]))
    manifest={"shard_index":0,"shard_count":1,"requested_start":"2020-01-01",
              "requested_end":"2020-01-01","requested_calendar_days":1,
              "queried_calendar_days":1,"successful_days":0,"empty_unverified_days":1,
              "failed_days":[],"data_file":data.name,
              "data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
              "daily_status_file":daily.name,"deduplicated_records":0}
    (folder/"manifest_20200101.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,1)
    assert result["passed"] is True
    assert result["operational_integrity_passed"] is True
    assert result["coverage_complete"] is False
    assert result["provider_query_complete"] is False
    assert result["coverage_status"] == "provider_query_incomplete"


def test_duplicate_manifests_for_same_shard_are_rejected(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"payload")
    daily=folder/"daily.json"
    daily.write_text(json.dumps([{"date":"2020-01-01","status":"success","row_count":1}]))
    manifest={"shard_index":0,"shard_count":1,"requested_start":"2020-01-01",
              "requested_end":"2020-01-01","requested_calendar_days":1,
              "queried_calendar_days":1,"successful_days":1,"empty_unverified_days":0,
              "failed_days":[],"data_file":data.name,
              "data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
              "daily_status_file":daily.name,"deduplicated_records":1}
    (folder/"manifest_20200101T000000Z.json").write_text(json.dumps(manifest))
    (folder/"manifest_20200101T010000Z.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,1)
    assert not result["passed"]
    assert any(x["issue"]=="duplicate_shard_manifests" for x in result["issues"])



def test_missing_requested_range_cannot_claim_provider_query_complete(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"payload")
    daily=folder/"daily.json"
    daily.write_text(json.dumps([{"date":"2020-01-01","status":"success","row_count":1}]))
    manifest={"shard_index":0,"shard_count":1,"requested_calendar_days":1,
              "queried_calendar_days":1,"successful_days":1,"empty_unverified_days":0,
              "failed_days":[],"data_file":data.name,
              "data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
              "daily_status_file":daily.name}
    (folder/"manifest_20200101.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,1)
    assert not result["passed"]
    assert result["provider_query_complete"] is False
    assert result["coverage_complete"] is False
    assert any(x["issue"]=="missing_requested_date_range" for x in result["issues"])


def test_requested_calendar_days_must_match_inclusive_range(tmp_path):
    folder=tmp_path/"shard-0"; folder.mkdir()
    data=folder/"rows.gz"; data.write_bytes(b"payload")
    daily=folder/"daily.json"
    daily.write_text(json.dumps([{"date":"2020-01-01","status":"success","row_count":1}]))
    manifest={"shard_index":0,"shard_count":1,"requested_start":"2020-01-01",
              "requested_end":"2020-01-02","requested_calendar_days":1,
              "queried_calendar_days":1,"successful_days":1,"empty_unverified_days":0,
              "failed_days":[],"data_file":data.name,
              "data_sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
              "daily_status_file":daily.name}
    (folder/"manifest_20200101.json").write_text(json.dumps(manifest))
    result=validate(tmp_path,1)
    assert not result["passed"]
    assert any(x["issue"]=="requested_calendar_days_mismatch" for x in result["issues"])
