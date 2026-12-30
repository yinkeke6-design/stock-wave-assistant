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
        return FakeRows([['2026-12-23',symbol,'1','1']])

def test_collects_baostock_st_and_tushare_limits(tmp_path,monkeypatch):
    import scripts.collect_historical_price_limit_st_rules as mod
    monkeypatch.setattr(mod,'post_all',lambda token,api,params,fields:[{'trade_date':params['trade_date'],'ts_code':'sh.600000','up_limit':11,'down_limit':9}])
    r=collect(['20261223'],['sh.600000'],tmp_path,token='test-token',baostock_session=FakeBao())
    rows=[json.loads(x) for x in (tmp_path/'price_limit_st_status.jsonl').read_text().splitlines()]
    assert r['counts']['price_limit_rows']==1 and r['counts']['st_status_rows']==1
    assert {x['dataset_id'] for x in rows}=={'historical_price_limit_rules','historical_st_board_rules'}
    assert r['strict_pit_ready'] is False

def test_missing_tushare_token_does_not_block_baostock_st(tmp_path):
    r=collect(['20261223'],['sh.600000'],tmp_path,token='',baostock_session=FakeBao(),limit_pool_provider=lambda day,securities: [])
    assert r['counts']['st_status_rows']==1 and r['counts']['blocked_credentials']==1

def test_empty_baostock_is_unverified(tmp_path):
    class EmptyBao:
        def query_history_k_data_plus(self,*a,**k): return FakeRows([])
    r=collect(['20261223'],['sh.600000'],tmp_path,token='',baostock_session=EmptyBao(),limit_pool_provider=lambda day,securities: [])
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


def test_contract_artifacts_separate_price_limit_credentials_from_st_evidence(tmp_path, monkeypatch):
    import hashlib
    import json
    import scripts.collect_historical_price_limit_st_rules as mod
    monkeypatch.setenv("GITHUB_RUN_ID", "987654321")
    monkeypatch.setenv("COLLECTOR_UNIT_TESTS_PASSED", "1")
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    monkeypatch.setattr(mod, "fetch_baostock_st", lambda securities, start, end, dates, session=None, **kwargs: (
        [{
            "dataset_id": "historical_st_board_rules",
            "source_record_id": "historical_st_board_rules:sh.600000:2026-12-23",
            "report_period": "UNKNOWN", "source_public_at": "UNKNOWN",
            "trade_date": "2026-12-23", "symbol": "sh.600000",
            "risk_warning": True, "is_trading": True,
            "first_public_at": None, "known_at": "2026-12-23T08:00:00+00:00",
            "captured_at": "2026-12-23T08:00:00+00:00",
            "source": "BaoStock.isST", "source_record": {
                "date": "2026-12-23", "code": "sh.600000",
                "tradestatus": "1", "isST": "1"
            }
        }],
        [{"symbol": "sh.600000", "dataset_id": "historical_st_board_rules",
          "status": "candidate_rows_acquired", "row_count": 1}]
    ))
    root = tmp_path / "collectors"
    mod.collect(["20261223"], ["sh.600000"], tmp_path / "smoke",
                token="", contract_artifact_root=root, limit_pool_provider=lambda day,securities: [])
    st = root / "historical_st_board_rules"
    price = root / "historical_price_limit_rules"
    st_manifest = json.loads((st / "manifest.json").read_text(encoding="utf-8"))
    price_manifest = json.loads((price / "manifest.json").read_text(encoding="utf-8"))
    assert st_manifest["strict_pit_ready"] is False
    assert st_manifest["coverage"]["complete"] is False
    coverage_ref = st_manifest["coverage"]["evidence"][0]
    coverage_file = st / coverage_ref["path"]
    assert coverage_ref["sha256"] == hashlib.sha256(coverage_file.read_bytes()).hexdigest()
    assert st_manifest["tests"]["unit_tests_passed"] is True
    st_rows = [json.loads(line) for line in (st / "normalized.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert st_rows[0]["known_at"] == st_rows[0]["captured_at"]
    known_evidence = st / st_rows[0]["known_at_evidence"]["path"]
    assert known_evidence.is_file()
    assert hashlib.sha256(known_evidence.read_bytes()).hexdigest() == st_rows[0]["known_at_evidence"]["sha256"]
    assert st_manifest["files"]["raw"]["sha256"] == hashlib.sha256((st / "raw.jsonl").read_bytes()).hexdigest()
    assert price_manifest["counts"]["blocked_credentials"] == 1
    assert price_manifest["tests"]["live_api_passed"] is False
    assert price_manifest["coverage"]["complete"] is False


def test_baostock_universe_excludes_shanghai_index_series():
    import scripts.collect_historical_price_limit_st_rules as mod
    class Result:
        error_code = "0"
        def __init__(self, rows): self.rows, self.index = rows, -1
        def next(self):
            self.index += 1
            return self.index < len(self.rows)
        def get_row_data(self): return self.rows[self.index]
    class Session:
        def query_trade_dates(self, **kwargs): return Result([["2026-12-23", "1"]])
        def query_all_stock(self, **kwargs):
            return Result([["sh.000001"], ["sh.000002"], ["sh.600000"],
                           ["sz.000001"], ["sz.399001"], ["sz.300750"]])
    dates, securities = mod.fetch_baostock_inputs("2026-12-23", "2026-12-23", session=Session())
    assert dates == ["20261223"]
    assert securities == ["sh.600000", "sz.000001", "sz.300750"]


def test_st_attempt_checkpoint_is_durable_before_provider_call_and_resume_skips_completed(tmp_path):
    import json
    from scripts.collect_historical_price_limit_st_rules import collect
    checkpoint = tmp_path / "checkpoint.json"
    class InspectBao:
        def query_history_k_data_plus(self, symbol, fields, **kwargs):
            state = json.loads(checkpoint.read_text(encoding="utf-8"))
            assert state["in_progress_task"] == {
                "dataset_id": "historical_st_board_rules", "symbol": symbol
            }
            return FakeRows([["2026-12-23", symbol, "1", "1"]])
    first = collect(["20261223"], ["sh.600000"], tmp_path, token="",
                    baostock_session=InspectBao(), limit_pool_provider=lambda day,securities: [])
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert state["completed_st_symbols"] == ["sh.600000"]
    assert first["counts"]["st_status_rows"] == 1

    class MustNotFetch:
        def query_history_k_data_plus(self, *args, **kwargs):
            raise AssertionError("completed ST task must resume from durable checkpoint")
    second = collect(["20261223"], ["sh.600000"], tmp_path, token="",
                     baostock_session=MustNotFetch(), limit_pool_provider=lambda day,securities: [])
    assert second["counts"]["st_status_rows"] == 1
    assert any(t["status"] == "skipped_completed" for t in second["tasks"])
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["resume_count"] >= 1


def test_baostock_blacklist_is_persisted_as_blocked_provider(tmp_path, monkeypatch):
    import json
    import scripts.collect_historical_price_limit_st_rules as mod
    class LoginResult:
        error_code = "1"
        error_msg = "黑名单用户，请与管理员联系"
    class BlockedBaoStock:
        @staticmethod
        def login():
            return LoginResult()
    monkeypatch.setattr(mod.importlib, "import_module", lambda name: BlockedBaoStock)
    checkpoint = tmp_path / "checkpoint.json"
    rows, tasks = mod.fetch_baostock_st(
        ["sh.600000"], "2026-12-23", "2026-12-23", ["20261223"],
        checkpoint_path=checkpoint, data_path=tmp_path / "rows.jsonl",
        completed_symbols=set()
    )
    assert rows == []
    assert tasks[0]["status"] == "blocked_provider"
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert state["in_progress_task"] is None
    assert state["last_attempt"]["status"] == "blocked_provider"
    assert state["last_attempt"]["symbol"] == "sh.600000"


def test_baostock_login_failure_still_emits_blocked_domain_packages(tmp_path, monkeypatch):
    import json
    import scripts.collect_historical_price_limit_st_rules as mod
    monkeypatch.delenv("TUSHARE_TOKEN",raising=False)
    monkeypatch.setattr(mod,"fetch_baostock_st",lambda *a,**k: (_ for _ in ()).throw(RuntimeError("blacklisted")))
    artifact_root=tmp_path/"collectors"
    result=mod.collect(["20261223"],["sh.600000"],tmp_path/"smoke",
                       token="",contract_artifact_root=artifact_root,limit_pool_provider=lambda day,securities: [])
    assert result["counts"]["failed"]==1
    st=json.loads((artifact_root/"historical_st_board_rules"/"manifest.json").read_text())
    price=json.loads((artifact_root/"historical_price_limit_rules"/"manifest.json").read_text())
    assert st["counts"]["failed"]==1
    assert st["tests"]["live_api_passed"] is False
    checkpoint=json.loads((tmp_path/"smoke"/"checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["in_progress_task"] is None
    assert checkpoint["last_attempt"]["status"]=="blocked_credentials"
    assert checkpoint["last_attempt"]["dataset_id"]=="historical_price_limit_rules"
    assert any(task.get("status")=="failed" for task in st["tasks"])
    assert price["counts"]["blocked_credentials"]==1
    assert st["coverage"]["complete"] is False
    assert price["coverage"]["complete"] is False


def test_eastmoney_limit_hit_fallback_is_real_but_explicitly_partial(tmp_path):
    result=collect(
        ['20261223'],['sz.000001'],tmp_path,token='',baostock_session=FakeBao(),
        limit_pool_provider=lambda day,securities:[{
            'trade_date':day,'ts_code':'sz.000001','up_limit':10.0,'down_limit':None,
            'observed_limit_price':10.0,'limit_side':'up',
            'source_provider':'AkShare/Eastmoney stock_zt_pool_em',
            'source_record':{'代码':'000001','最新价':10.0},
        }]
    )
    rows=[json.loads(x) for x in (tmp_path/'price_limit_st_status.jsonl').read_text().splitlines()]
    price=[row for row in rows if row['dataset_id']=='historical_price_limit_rules']
    assert result['counts']['price_limit_rows']==1
    assert result['counts']['blocked_credentials']==0
    assert price[0]['up_limit']==10.0
    assert price[0]['observation_scope']=='limit_hit_only'
    assert any(task.get('scope')=='limit_hit_only' for task in result['tasks'])
    # A hit-pool observation is retryable: it must not checkpoint the full date
    # as complete, so a later configured Tushare run can fill non-hit securities.
    checkpoint=json.loads((tmp_path/'checkpoint.json').read_text())
    assert '20261223' not in checkpoint['completed_price_limit_dates']


def test_eastmoney_limit_pool_adapter_uses_only_observed_prices():
    from types import SimpleNamespace
    from scripts.collect_historical_price_limit_st_rules import fetch_eastmoney_limit_pool_prices
    fake=SimpleNamespace(
        stock_zt_pool_em=lambda date:[{'代码':'000001','最新价':10.0}],
        stock_zt_pool_dtgc_em=lambda date:[{'代码':'600000','最新价':8.5}],
    )
    rows=fetch_eastmoney_limit_pool_prices('20261223',['sz.000001','sh.600000'],akshare_module=fake)
    assert {(row['ts_code'],row['limit_side'],row['observed_limit_price']) for row in rows}=={
        ('sz.000001','up',10.0),('sh.600000','down',8.5)
    }
