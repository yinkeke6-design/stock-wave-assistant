import json
from scripts.collect_pledge_reduction_unlocks_history import collect

def test_reduction_and_unlock_events_are_separate(tmp_path):
    def reductions(symbol): return [{'代码':'600000','变动截止日':'2024-01-01','公告日':'2024-01-02'}]
    def unlocks(start_date,end_date): return [{'股票代码':'600000','解禁时间':'2024-02-01'}]
    r=collect('20240101','20241231',tmp_path,providers={'reductions':(reductions,{'symbol':'股东减持'}),'unlocks':(unlocks,{'start_date':'20240101','end_date':'20241231'})})
    rows=[json.loads(x) for x in (tmp_path/'pledge_reduction_unlocks.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==2 and {x['feed'] for x in rows}=={'reductions','unlocks'}
    assert r['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    p={'reductions':(lambda **kw:[],{}),'unlocks':(lambda **kw:[],{})}
    r=collect('20240101','20241231',tmp_path,providers=p)
    assert r['counts']['empty_unverified']==2

def test_invalid_range_rejected(tmp_path):
    try: collect('20250101','20240101',tmp_path,providers={})
    except ValueError as e: assert 'exceed' in str(e)
    else: assert False