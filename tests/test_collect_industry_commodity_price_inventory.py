import json
from scripts.collect_industry_commodity_price_inventory import collect

def test_collects_price_basis_and_inventory(tmp_path):
    providers={'daily_spot_basis':lambda:[{'symbol':'CU','spot_price':80000,'date':'20261223'}],'shfe_warehouse_receipt':lambda:{'铜仓库':[{'WRTWGHTS':100,'WRTCHANGE':5}]},'spot_history':lambda:{'铜':[{'日期':'2026-12-23','现货价格':80000}]}}
    r=collect('20261223',tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/'industry_commodity_observations.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==3 and len(rows)==3
    assert {x['feed'] for x in rows}==set(providers)
    raw_rows = [
        json.loads(line)
        for path in (tmp_path / "raw").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    normalized_ids = {row["source_record_id"] for row in rows}
    assert all(row["source_record_id"] in normalized_ids for row in raw_rows)
    assert len({row["source_record_id"] for row in raw_rows}) == len(raw_rows)
    assert r['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    r=collect('20261223',tmp_path,providers={'daily_spot_basis':lambda:[]})
    assert r['counts']['empty_unverified']==1

def test_bad_date_rejected(tmp_path):
    try: collect('2026-12-23',tmp_path,providers={})
    except ValueError: pass
    else: assert False

def test_identical_daily_provider_snapshots_are_idempotent(tmp_path):
    providers = {"daily_spot_basis": lambda: [{"symbol": "CU", "spot_price": 80000, "date": "20261223"}]}
    first = collect("20261223", tmp_path, providers=providers)
    second = collect("20261223", tmp_path, providers=providers)
    rows = (tmp_path / "industry_commodity_observations.jsonl").read_text(encoding="utf-8").splitlines()
    assert first["counts"]["new_rows"] == 1
    assert second["counts"]["unchanged"] == 1
    assert len(rows) == 1


def test_changed_daily_provider_snapshot_preserves_revision(tmp_path):
    payloads = iter([
        [{"symbol": "CU", "spot_price": 80000, "date": "20261223"}],
        [{"symbol": "CU", "spot_price": 80100, "date": "20261223"}],
    ])
    first = collect("20261223", tmp_path, providers={"daily_spot_basis": lambda: next(payloads)})
    second = collect("20261223", tmp_path, providers={"daily_spot_basis": lambda: next(payloads)})
    rows = [json.loads(x) for x in (tmp_path / "industry_commodity_observations.jsonl").read_text(encoding="utf-8").splitlines()]
    assert first["counts"]["rows"] == 1
    assert second["counts"]["rows"] == 2
    assert {x["source_record"]["spot_price"] for x in rows} == {80000, 80100}


def test_empty_commodity_feed_is_retryable(tmp_path):
    calls = []
    def empty():
        calls.append(1)
        return []
    collect("20261223", tmp_path, providers={"daily_spot_basis": empty})
    collect("20261223", tmp_path, providers={"daily_spot_basis": empty})
    assert len(calls) == 2
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["snapshots"] == []

def test_checkpoint_marks_feed_before_provider_call(tmp_path):
    def provider():
        checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint["in_progress_feed"] == "daily_spot_basis"
        assert checkpoint["updated_at"]
        return [{"symbol": "CU", "spot_price": 80000, "date": "20261223"}]
    collect("20261223", tmp_path, providers={"daily_spot_basis": provider})
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["in_progress_feed"] is None
    assert checkpoint["last_attempt"]["status"] == "candidate_rows_acquired"


def test_parse_nbs_annual_profit_pool_preserves_classification_break():
    from scripts.collect_industry_commodity_price_inventory import (
        NBS_OLD_PROFIT_COLUMNS, NBS_NEW_PROFIT_COLUMNS, parse_nbs_profit_response
    )
    old_id = next(key for key, value in NBS_OLD_PROFIT_COLUMNS.items() if value == "利润总额")
    new_id = next(key for key, value in NBS_NEW_PROFIT_COLUMNS.items() if value == "制造业")
    old_rows = parse_nbs_profit_response(
        {"success": True, "data": [{"code": "2022YY", "name": "2022年",
          "values": [{"_id": old_id, "value": "84000.5"}]}]},
        NBS_OLD_PROFIT_COLUMNS, "registration_type_through_2022"
    )
    new_rows = parse_nbs_profit_response(
        {"success": True, "data": [{"code": "2023YY", "name": "2023年",
          "values": [{"_id": new_id, "value": "76000.2"}]}]},
        NBS_NEW_PROFIT_COLUMNS, "statistical_category_from_2023"
    )
    assert old_rows[0]["利润总额"] == 84000.5
    assert old_rows[0]["classification_version"] == "registration_type_through_2022"
    assert new_rows[0]["制造业"] == 76000.2
    assert new_rows[0]["classification_version"] == "statistical_category_from_2023"


def test_nbs_profit_pool_checkpoint_before_fetch_and_resume(tmp_path, monkeypatch):
    import json
    import hashlib
    import scripts.collect_industry_commodity_price_inventory as mod
    out = tmp_path / "out"
    artifacts = tmp_path / "artifacts"
    calls = []
    def fake_fetch(start, end, classification):
        checkpoint = json.loads((out / "profit-pool-history" / "checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint["in_progress_task"]["dataset_id"] == "industry_supply_demand_profit_pool_history"
        assert checkpoint["in_progress_task"]["task_id"].startswith(classification)
        calls.append(classification)
        column_map = mod.NBS_OLD_PROFIT_COLUMNS if classification == "registration_type_through_2022" else mod.NBS_NEW_PROFIT_COLUMNS
        field_id = next(iter(column_map))
        year = start
        payload = {"success": True, "data": [{
            "code": f"{year}YY", "name": f"{year}年",
            "values": [{"_id": field_id, "value": "123.4"}]
        }]}
        rows = mod.parse_nbs_profit_response(payload, column_map, classification)
        return payload, rows, "a" * 64
    monkeypatch.setattr(mod, "fetch_nbs_profit_segment", fake_fetch)
    first = mod.collect_profit_pool_history(out, artifacts, "2022", "2023")
    assert len(calls) == 2
    assert len(first["tasks"]) == 2
    assert first["coverage"]["complete"] is False
    package = artifacts / "industry_supply_demand_profit_pool_history"
    normalized = [json.loads(line) for line in (package / "normalized.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["year"] for row in normalized} == {"2022", "2023"}
    assert all(row["source_public_at"] == "UNKNOWN" for row in normalized)
    assert all(row["known_at"] != "UNKNOWN" and row.get("known_at_evidence") for row in normalized)
    coverage_ref = first["coverage"]["evidence"][0]
    coverage_file = package / coverage_ref["path"]
    assert coverage_file.is_file()
    assert hashlib.sha256(coverage_file.read_bytes()).hexdigest() == coverage_ref["sha256"]
    for row in normalized:
        evidence = package / row["known_at_evidence"]["path"]
        assert evidence.is_file()
        assert hashlib.sha256(evidence.read_bytes()).hexdigest() == row["known_at_evidence"]["sha256"]

    def must_not_fetch(*args, **kwargs):
        raise AssertionError("completed NBS segments must resume from durable checkpoint")
    monkeypatch.setattr(mod, "fetch_nbs_profit_segment", must_not_fetch)
    second = mod.collect_profit_pool_history(out, artifacts, "2022", "2023")
    assert len(second["tasks"]) == 2
    assert all(task.get("source_status") == "skipped_completed" for task in second["tasks"])
    checkpoint = json.loads((out / "profit-pool-history" / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["resume_count"] >= 1


def test_price_inventory_contract_package_is_separate_and_hash_verified(tmp_path, monkeypatch):
    import hashlib
    from scripts.collect_industry_commodity_price_inventory import emit_price_inventory_contract
    monkeypatch.setenv("GITHUB_RUN_ID","987654323")
    monkeypatch.setenv("COLLECTOR_UNIT_TESTS_PASSED","1")
    providers={
        "daily_spot_basis":lambda:[{"symbol":"CU","spot_price":80000,"date":"20261223"}],
        "shfe_warehouse_receipt":lambda:{"铜仓库":[{"WRTWGHTS":100,"WRTCHANGE":5}]},
        "spot_history":lambda:{"铜":[{"日期":"2026-12-23","现货价格":80000}]},
    }
    result=collect("20261223",tmp_path/"source",providers=providers)
    package_root=tmp_path/"contract"
    manifest=emit_price_inventory_contract(tmp_path/"source",package_root,result)
    domain=package_root/"industry_price_inventory_capacity_history"
    assert manifest["dataset_id"]=="industry_price_inventory_capacity_history"
    assert manifest["coverage"]["complete"] is False
    assert manifest["strict_pit_ready"] is False
    assert len([json.loads(x) for x in (domain/"normalized.jsonl").read_text().splitlines()])==3
    for label in ("raw","normalized"):
        ref=manifest["files"][label]
        assert ref["sha256"]==hashlib.sha256((domain/ref["path"]).read_bytes()).hexdigest()
    row=json.loads((domain/"normalized.jsonl").read_text().splitlines()[0])
    assert row["dataset_id"]=="industry_price_inventory_capacity_history"
    assert row["source_public_at"]=="UNKNOWN"
    assert row["known_at"]=="UNKNOWN"
