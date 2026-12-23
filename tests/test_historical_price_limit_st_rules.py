import json
from scripts.collect_historical_price_limit_st_rules import collect,read_dates

def test_collects_limit_and_st_rows(tmp_path):
    def fake(token,api_name,params,fields):
        if api_name=='stk_limit': return [{'trade_date':params['trade_date'],'ts_code':'600000.SH','up_limit':11,'down_limit':9}]
        return [{'trade_date':params['trade_date'],'ts_code':'600000.SH','name':'ST浦发','type':'ST','type_name':'风险警示'}]
    import scripts.collect_historical_price_limit_st_rules as mod
    mod.post=fake
    r=collect(['20261223'],tmp_path,token='test-token')
    rows=[json.loads(x) for x in (tmp_path/'price_limit_st_status.jsonl').read_text().splitlines()]
    assert r['counts']['price_limit_rows']==1 and r['counts']['st_status_rows']==1
    assert {x['dataset_id'] for x in rows}=={'historical_price_limit_rules','historical_st_board_rules'}
    assert r['strict_pit_ready'] is False

def test_missing_token_is_blocked_not_empty(tmp_path):
    r=collect(['20261223'],tmp_path,token='')
    assert r['status']=='blocked_credentials'

def test_date_file_validation(tmp_path):
    p=tmp_path/'dates.txt'; p.write_text('20261223',encoding='utf-8')
    assert read_dates(p)==['20261223']