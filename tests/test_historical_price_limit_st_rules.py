import json
from scripts.collect_historical_price_limit_st_rules import collect,fetch_baostock_st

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
    monkeypatch.setattr(mod,'post_all',lambda token,api,params,fields:[{'trade_date':params['trade_date'],'ts_code':'sh.600000','up_limit':11,'down_limit':9}])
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

def test_baostock_builds_trading_calendar_and_available_universe():
    from scripts.collect_historical_price_limit_st_rules import fetch_baostock_inputs

    class InputBao:
        def query_trade_dates(self, **kwargs):
            return FakeRows([
                ["2026-12-22", "0"],
                ["2026-12-23", "1"],
            ])

        def query_all_stock(self, **kwargs):
            return FakeRows([
                ["sh.600000", "1"],
                ["sz.000001", "1"],
                ["sh.600000", "1"],
            ])

    dates, securities = fetch_baostock_inputs("2026-12-22", "2026-12-23", session=InputBao())
    assert dates == ["20261223"]
    assert securities == ["sh.600000", "sz.000001"]


def test_baostock_input_builder_rejects_empty_calendar():
    from scripts.collect_historical_price_limit_st_rules import fetch_baostock_inputs

    class EmptyCalendarBao:
        def query_trade_dates(self, **kwargs):
            return FakeRows([["2026-12-22", "0"]])

        def query_all_stock(self, **kwargs):
            return FakeRows([["sh.600000", "1"]])

    import pytest
    with pytest.raises(RuntimeError, match="no trading dates"):
        fetch_baostock_inputs("2026-12-22", "2026-12-23", session=EmptyCalendarBao())
