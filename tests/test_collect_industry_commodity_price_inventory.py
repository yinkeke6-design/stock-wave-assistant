import json
from scripts.collect_industry_commodity_price_inventory import collect

def test_collects_price_basis_and_inventory(tmp_path):
    providers={'daily_spot_basis':lambda:[{'symbol':'CU','spot_price':80000,'date':'20261223'}],'shfe_warehouse_receipt':lambda:{'铜仓库':[{'WRTWGHTS':100,'WRTCHANGE':5}]},'spot_history':lambda:{'铜':[{'日期':'2026-12-23','现货价格':80000}]}}
    r=collect('20261223',tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/'industry_commodity_observations.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==3 and len(rows)==3
    assert {x['feed'] for x in rows}==set(providers)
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
