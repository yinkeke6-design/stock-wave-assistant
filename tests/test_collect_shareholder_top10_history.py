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