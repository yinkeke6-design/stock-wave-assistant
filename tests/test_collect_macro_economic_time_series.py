import json
from scripts.collect_macro_economic_time_series import collect

def test_collects_macro_series(tmp_path):
    providers={'cpi':lambda:[{'月份':'2026年11月份','当月同比增长':1.2}],'ppi':lambda:[{'月份':'2026年11月份','当月同比增长':-1.0}],'gdp':lambda:[{'季度':'2026-09-01','国内生产总值-同比增长':4.5}],'money_supply':lambda:[{'月份':'2026年11月份','M2':8.0}]}
    r=collect(tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/'macro_economic_series.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==4 and len(rows)==4
    assert all(x['first_public_at'] is None and x['known_at'] is None for x in rows)
    assert r['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    r=collect(tmp_path,providers={'cpi':lambda:[]})
    assert r['counts']['empty_unverified']==1

def test_failure_is_recorded(tmp_path):
    def fail(): raise RuntimeError('source unavailable')
    r=collect(tmp_path,providers={'ppi':fail})
    assert r['counts']['failed']==1 and r['tasks'][0]['status']=='failed'

def test_identical_provider_snapshot_is_idempotent(tmp_path):
    providers = {"cpi": lambda: [{"月份": "2026年11月份", "当月同比增长": 1.2}]}
    first = collect(tmp_path, providers=providers)
    second = collect(tmp_path, providers=providers)
    rows = (tmp_path / "macro_economic_series.jsonl").read_text(encoding="utf-8").splitlines()
    assert first["counts"]["new_rows"] == 1
    assert second["counts"]["unchanged"] == 1
    assert len(rows) == 1


def test_changed_provider_snapshot_preserves_revision(tmp_path):
    payloads = iter([
        [{"月份": "2026年11月份", "当月同比增长": 1.2}],
        [{"月份": "2026年11月份", "当月同比增长": 1.3}],
    ])
    first = collect(tmp_path, providers={"cpi": lambda: next(payloads)})
    second = collect(tmp_path, providers={"cpi": lambda: next(payloads)})
    rows = [json.loads(x) for x in (tmp_path / "macro_economic_series.jsonl").read_text(encoding="utf-8").splitlines()]
    assert first["counts"]["rows"] == 1
    assert second["counts"]["rows"] == 2
    assert {x["source_record"]["当月同比增长"] for x in rows} == {1.2, 1.3}
    assert len(second["snapshots"]) == 2


def test_empty_macro_feed_remains_retryable(tmp_path):
    calls = []
    def empty():
        calls.append(1)
        return []
    collect(tmp_path, providers={"cpi": empty})
    collect(tmp_path, providers={"cpi": empty})
    assert len(calls) == 2
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["snapshots"] == []


def test_empty_and_failed_macro_attempts_are_checkpointed_but_retryable(tmp_path):
    def fail():
        raise RuntimeError("temporary provider failure")
    collect(tmp_path, providers={"cpi": lambda: [], "ppi": fail})
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["in_progress_task"] is None
    assert checkpoint["last_attempt"]["status"] in {"empty_unverified", "failed"}
    assert checkpoint["updated_at"]
    assert checkpoint["snapshots"] == []
