import json
from scripts.collect_market_daily_breadth_sentiment_history import collect,read_dates

def test_collects_each_proxy_feed_and_writes_two_layers(tmp_path):
    providers={k:(lambda date,k=k:[{'date':date,'feed':k}]) for k in ('limit_up','limit_down','broken_board','previous_limit_up','sse_turnover')}
    r=collect(['20261223'],tmp_path,providers=providers)
    raw=[json.loads(x) for x in (tmp_path/'raw.jsonl').read_text().splitlines()]
    norm=[json.loads(x) for x in (tmp_path/'normalized.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==5 and {x['feed'] for x in raw}==set(providers)
    assert len(norm)==5 and r['files']['raw']['sha256'] and r['files']['normalized']['sha256']
    assert r['coverage_complete'] is False and r['strict_pit_ready'] is False

def test_empty_is_unverified_and_retried_on_next_run(tmp_path):
    calls={'n':0}
    def empty(date):
        calls['n']+=1
        return []
    r=collect(['20261223'],tmp_path,providers={'limit_up':empty})
    assert r['counts']['empty_unverified']==1
    collect(['20261223'],tmp_path,providers={'limit_up':empty})
    assert calls['n']==2

def test_successful_task_resumes_without_duplicate_rows(tmp_path):
    calls={'n':0}
    def source(date):
        calls['n']+=1
        return [{'date':date}]
    collect(['20261223'],tmp_path,providers={'limit_up':source})
    r=collect(['20261223'],tmp_path,providers={'limit_up':source})
    assert calls['n']==1 and r['counts']['resumed']==1
    assert r['tasks'][0]['resumed_from_checkpoint'] is True
    assert len((tmp_path/'raw.jsonl').read_text().splitlines())==1

def test_failed_task_is_not_checkpointed(tmp_path):
    calls={'n':0}
    def source(date):
        calls['n']+=1
        if calls['n']==1: raise RuntimeError('temporary')
        return [{'date':date}]
    r=collect(['20261223'],tmp_path,providers={'limit_up':source},retries=1)
    assert r['counts']['failed']==1
    r=collect(['20261223'],tmp_path,providers={'limit_up':source},retries=1)
    assert r['counts']['rows']==1

def test_read_dates_validates(tmp_path):
    p=tmp_path/'dates.txt'; p.write_text('20261223',encoding='utf-8')
    assert read_dates(p)==['20261223']


def test_empty_or_failed_run_still_writes_checkpoint(tmp_path):
    result = collect(['20261223'], tmp_path, providers={'limit_up': lambda date: []})
    checkpoint = json.loads((tmp_path / 'checkpoint.json').read_text())
    assert checkpoint == {'completed': []}
    assert (tmp_path / 'manifest.json').is_file()
    assert result['counts']['empty_unverified'] == 1
