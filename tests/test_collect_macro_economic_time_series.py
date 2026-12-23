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