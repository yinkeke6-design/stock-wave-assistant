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