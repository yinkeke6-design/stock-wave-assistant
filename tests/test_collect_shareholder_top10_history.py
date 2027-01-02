import json
from scripts.collect_shareholder_top10_history import collect

def test_both_snapshots_are_separate(tmp_path):
    def ordinary(symbol,date): return [{'名次':1,'股东名称':'A'}]
    def tradable(symbol,date): return [{'名次':1,'股东名称':'B'}]
    r=collect(['sh600000'],['20241231'],tmp_path,providers=(('top10',ordinary),('top10_tradable',tradable)))
    rows=[json.loads(x) for x in (tmp_path/'shareholder_top10.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==2
    assert {x['feed'] for x in rows}=={'top10','top10_tradable'}
    assert all(x['first_public_at'] is None for x in rows)
    assert r['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    r=collect(['sh600000'],['20241231'],tmp_path,providers=(('top10',lambda **kw:[]),('top10_tradable',lambda **kw:[])))
    assert r['counts']['empty_unverified']==2

def test_requires_market_prefix(tmp_path):
    try: collect(['600000'],['20241231'],tmp_path,providers=(('top10',lambda **kw:[]),))
    except ValueError as e: assert 'prefix' in str(e)
    else: assert False

def test_resume_is_append_only_and_skips_completed_tasks(tmp_path):
    calls={"n":0}
    def ordinary(symbol,date):
        calls["n"]+=1
        return [{"名次":1,"股东名称":"A","持股数量":"100"}]
    providers=(("top10",ordinary),)
    first=collect(["sh600000"],["20241231"],tmp_path,providers=providers)
    second=collect(["sh600000"],["20241231"],tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/"shareholder_top10.jsonl").read_text().splitlines()]
    assert calls["n"]==1
    assert len(rows)==1
    assert second["counts"]["skipped_completed"]==1
    assert second["cumulative_rows"]==1
    assert rows[0]["normalized_record"]["shareholder_name"]=="A"
    assert rows[0]["normalized_record"]["unit_status"]=="source_unit_unverified"


def test_empty_task_is_retried_on_later_run(tmp_path):
    calls={"n":0}
    def provider(symbol,date):
        calls["n"]+=1
        return [] if calls["n"]==1 else [{"名次":1,"股东名称":"B"}]
    providers=(("top10",provider),)
    first=collect(["sh600000"],["20241231"],tmp_path,providers=providers)
    second=collect(["sh600000"],["20241231"],tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/"shareholder_top10.jsonl").read_text().splitlines()]
    assert first["counts"]["empty_unverified"]==1
    assert second["counts"]["new_rows"]==1
    assert calls["n"]==2
    assert len(rows)==1


def test_corrupt_checkpoint_fails_closed(tmp_path):
    (tmp_path/"collector_state.json").write_text("{broken",encoding="utf-8")
    try:
        collect(["sh600000"],["20241231"],tmp_path,providers=(("top10",lambda **kw:[]),))
    except json.JSONDecodeError:
        pass
    else:
        assert False, "corrupt checkpoint must not silently reset completed-task state"
