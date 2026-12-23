import json
from scripts.collect_pledge_reduction_unlocks_history import collect

def test_unlock_feed_runs_first_and_rows_survive_later_failures(tmp_path):
    calls=[]
    def pledges():
        calls.append('pledges')
        raise TimeoutError('provider timeout')
    def reductions(symbol):
        calls.append('reductions')
        raise TimeoutError('provider timeout')
    def unlocks(start_date,end_date):
        calls.append('unlocks')
        return [{'股票代码':'600000','解禁时间':'2024-02-01'}]
    p={'pledges':(pledges,{}),'reductions':(reductions,{'symbol':'股东减持'}),'unlocks':(unlocks,{'start_date':'20240101','end_date':'20241231'})}
    r=collect('20240101','20241231',tmp_path,providers=p,retries=1,timeout_seconds=1)
    rows=[json.loads(x) for x in (tmp_path/'pledge_reduction_unlocks.jsonl').read_text().splitlines()]
    assert calls==['unlocks','pledges','reductions']
    assert r['counts']=={'rows':1,'empty_unverified':0,'failed':2}
    assert rows[0]['feed']=='unlocks'
    assert r['strict_pit_ready'] is False
    manifest=json.loads((tmp_path/'manifest.json').read_text())
    assert manifest['tasks'][0]['feed']=='unlocks'

def test_empty_is_unverified(tmp_path):
    p={'pledges':(lambda **kw:[],{}),'reductions':(lambda **kw:[],{}),'unlocks':(lambda **kw:[],{})}
    r=collect('20240101','20241231',tmp_path,providers=p)
    assert r['counts']['empty_unverified']==3

def test_invalid_range_rejected(tmp_path):
    try: collect('20250101','20240101',tmp_path,providers={})
    except ValueError as e: assert 'exceed' in str(e)
    else: assert False


def test_hung_provider_is_killed_and_later_feed_is_collected(tmp_path):
    import time
    calls=[]
    def hangs():
        time.sleep(5)
        return [{'late':'must not be used'}]
    def unlocks(start_date,end_date):
        calls.append('unlocks')
        return [{'股票代码':'000001','解禁时间':'2024-03-01'}]
    p={'pledges':(hangs,{}),'unlocks':(unlocks,{'start_date':'20240101','end_date':'20241231'})}
    started=time.monotonic()
    r=collect('20240101','20241231',tmp_path,providers=p,retries=1,timeout_seconds=1)
    elapsed=time.monotonic()-started
    rows=[json.loads(x) for x in (tmp_path/'pledge_reduction_unlocks.jsonl').read_text().splitlines()]
    assert elapsed < 4
    assert r['counts']=={'rows':1,'empty_unverified':0,'failed':1}
    assert rows[0]['feed']=='unlocks'
    assert r['tasks'][1]['status']=='failed'
    assert 'hard limit' in r['tasks'][1]['error']
