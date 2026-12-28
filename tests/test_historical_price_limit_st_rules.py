import json
from scripts.collect_historical_price_limit_st_rules import collect,fetch_baostock_st,price_limit_task_id

class FakeRows:
    error_code='0'; error_msg=''
    def __init__(self,rows): self.rows=iter(rows)
    def next(self):
        try: self.current=next(self.rows); return True
        except StopIteration: return False
    def get_row_data(self): return self.current
class FakeBao:
    def query_history_k_data_plus(self,symbol,fields,**kwargs):
        return FakeRows([['2026-12-23',symbol,'1','1'],['2026-12-23',symbol,'1','0']])

def test_collects_baostock_st_and_tushare_limits(tmp_path,monkeypatch):
    import scripts.collect_historical_price_limit_st_rules as mod
    monkeypatch.setattr(mod,'post_all',lambda token,api,params,fields,**kwargs:[{'trade_date':params['trade_date'],'ts_code':'sh.600000','up_limit':11,'down_limit':9}])
    r=collect(['20261223'],['sh.600000'],tmp_path,token='test-token',baostock_session=FakeBao())
    rows=[json.loads(x) for x in (tmp_path/'price_limit_st_status.jsonl').read_text().splitlines()]
    assert r['counts']['price_limit_rows']==1 and r['counts']['st_status_rows']==2
    assert {x['dataset_id'] for x in rows}=={'historical_price_limit_rules','historical_st_board_rules'}
    assert r['strict_pit_ready'] is False

def test_missing_tushare_token_does_not_block_baostock_st(tmp_path):
    r=collect(['20261223'],['sh.600000'],tmp_path,token='',baostock_session=FakeBao())
    assert r['counts']['st_status_rows']==2 and r['counts']['blocked_credentials']==1

def test_empty_baostock_is_unverified(tmp_path):
    class EmptyBao:
        def query_history_k_data_plus(self,*a,**k): return FakeRows([])
    r=collect(['20261223'],['sh.600000'],tmp_path,token='',baostock_session=EmptyBao())
    assert r['counts']['empty_unverified']==1

def test_collector_appends_deduplicates_and_skips_completed_tasks(tmp_path,monkeypatch):
    import scripts.collect_historical_price_limit_st_rules as mod
    calls={'st':0,'limit':0}
    class OneBao:
        def query_history_k_data_plus(self,symbol,fields,**kwargs):
            calls['st']+=1
            return FakeRows([['2026-12-23',symbol,'1','1']])
    def fake_limits(token,api,params,fields,**kwargs):
        calls['limit']+=1
        return [{'trade_date':params['trade_date'],'ts_code':'sh.600000','up_limit':11,'down_limit':9}]
    monkeypatch.setattr(mod,'post_all',fake_limits)
    first=collect(['20261223'],['sh.600000'],tmp_path,token='test-token',baostock_session=OneBao())
    second=collect(['20261223'],['sh.600000'],tmp_path,token='test-token',baostock_session=OneBao())
    rows=[json.loads(x) for x in (tmp_path/'price_limit_st_status.jsonl').read_text().splitlines()]
    assert len(rows)==2
    assert calls=={'st':1,'limit':1}
    assert second['counts']['skipped_completed_tasks']==2
    assert second['cumulative_rows']==2
    assert second['strict_pit_ready'] is False


def test_collector_retries_empty_task_and_preserves_prior_rows(tmp_path,monkeypatch):
    import scripts.collect_historical_price_limit_st_rules as mod
    calls={'limit':0}
    class OneBao:
        def query_history_k_data_plus(self,symbol,fields,**kwargs):
            return FakeRows([['2026-12-23',symbol,'1','1']])
    def fake_limits(token,api,params,fields,**kwargs):
        calls['limit']+=1
        return [] if calls['limit']==1 else [{'trade_date':params['trade_date'],'ts_code':'sh.600000','up_limit':11,'down_limit':9}]
    monkeypatch.setattr(mod,'post_all',fake_limits)
    first=collect(['20261223'],['sh.600000'],tmp_path,token='test-token',baostock_session=OneBao())
    second=collect(['20261223'],['sh.600000'],tmp_path,token='test-token',baostock_session=OneBao())
    rows=[json.loads(x) for x in (tmp_path/'price_limit_st_status.jsonl').read_text().splitlines()]
    assert first['counts']['empty_unverified']==1
    assert second['counts']['price_limit_rows']==1
    assert len(rows)==2
    assert second['cumulative_rows']==2


def test_tushare_task_identity_changes_when_page_size_changes():
    assert price_limit_task_id("20261223", page_size=5000) != price_limit_task_id("20261223", page_size=2000)
