import importlib.util
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("financial_collector",Path(__file__).with_name("collect_financial_statement_history.py"))
m=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)

def test_provider_symbol_routes_bse_before_szse():
    assert m.provider_symbol("430047")=="bj430047"
    assert m.provider_symbol("920001")=="bj920001"
    assert m.provider_symbol("600000")=="sh600000"
    assert m.provider_symbol("000001")=="sz000001"

def test_success_clears_old_failure_record():
    state={"failed":{"600000":[{"statement_type":"利润表","error":"temporary"}]}}
    m.clear_code_failure(state,"600000")
    assert "600000" not in state["failed"]


def test_sina_adapter_uses_current_akshare_parameter_names():
    class FakeAk:
        def stock_financial_report_sina(self, *, symbol, indicator):
            return (symbol, indicator)
    assert m.fetch_sina_statement(FakeAk(), "sh600584", "利润表") == ("sh600584", "利润表")
