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


def test_resume_requeries_when_completed_task_rows_are_truncated(tmp_path):
    calls={"n":0}
    def provider(symbol,date):
        calls["n"]+=1
        return [{"名次":1,"股东名称":"A"},{"名次":2,"股东名称":"B"}]
    providers=(("top10",provider),)
    collect(["sh600000"],["20241231"],tmp_path,providers=providers)
    data=tmp_path/"shareholder_top10.jsonl"
    original=data.read_text(encoding="utf-8").splitlines()
    assert len(original)==2
    data.write_text(original[0]+"\n",encoding="utf-8")
    resumed=collect(["sh600000"],["20241231"],tmp_path,providers=providers)
    rows=[json.loads(x) for x in data.read_text(encoding="utf-8").splitlines()]
    assert calls["n"]==2
    assert len(rows)==2
    assert resumed["counts"]["skipped_completed"]==0
    state=json.loads((tmp_path/"collector_state.json").read_text(encoding="utf-8"))
    assert state["completed_task_row_counts"]["sh600000|20241231|top10"]==2


def test_legacy_checkpoint_without_row_hashes_is_requeried(tmp_path):
    (tmp_path/"collector_state.json").write_text(json.dumps({
        "schema_version":1,
        "completed_tasks":["sh600000|20241231|top10"],
        "completed_task_row_counts":{"sh600000|20241231|top10":1}
    }),encoding="utf-8")
    calls={"n":0}
    def provider(symbol,date):
        calls["n"]+=1
        return [{"名次":1,"股东名称":"A"}]
    collect(["sh600000"],["20241231"],tmp_path,providers=(("top10",provider),))
    assert calls["n"]==1


def test_same_count_source_row_corruption_fails_closed(tmp_path):
    def provider(symbol,date):
        return [{"名次":1,"股东名称":"A"},{"名次":2,"股东名称":"B"}]
    collect(["sh600000"],["20241231"],tmp_path,providers=(("top10",provider),))
    data=tmp_path/"shareholder_top10.jsonl"
    rows=[json.loads(line) for line in data.read_text(encoding="utf-8").splitlines()]
    rows[0]["source_record"]["股东名称"]="CORRUPTED"
    data.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows),encoding="utf-8")
    try:
        collect(["sh600000"],["20241231"],tmp_path,providers=(("top10",provider),))
    except ValueError as exc:
        assert "source_record_hash mismatch" in str(exc)
    else:
        assert False, "same-count source corruption must not be trusted"

def test_attempt_checkpoint_is_durable_before_provider_call(tmp_path):
    def provider(symbol,date):
        state=json.loads((tmp_path/"collector_state.json").read_text(encoding="utf-8"))
        assert state["completed_tasks"]==[]
        assert state["in_progress_task"]=="sh600000|20241231|top10"
        assert state["updated_at"]
        return []
    result=collect(["sh600000"],["20241231"],tmp_path,providers=(("top10",provider),))
    assert result["counts"]["empty_unverified"]==1
