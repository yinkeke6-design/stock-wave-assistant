import json
from scripts.collect_index_constituents_weights_history import collect

def test_constituent_and_weight_snapshots(tmp_path):
    def members(symbol): return [{'日期':'2024-01-04','指数代码':symbol,'成分券代码':'600000'}]
    def weights(symbol): return [{'日期':'2024-01-04','指数代码':symbol,'成分券代码':'600000','权重':1.2}]
    r=collect(['000300'],tmp_path,providers={'constituents':members,'weights':weights})
    rows=[json.loads(x) for x in (tmp_path/'index_constituents_weights.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==2 and {x['feed'] for x in rows}=={'constituents','weights'}
    assert all(x['source_date']=='2024-01-04' for x in rows)
    assert r['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    r=collect(['000300'],tmp_path,providers={'constituents':lambda **kw:[]})
    assert r['counts']['empty_unverified']==1

def test_requires_index_codes(tmp_path):
    try: collect([],tmp_path,providers={})
    except ValueError: pass
    else: assert False