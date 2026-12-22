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

def test_statement_result_states_are_distinct():
    assert m.classify_statement_result(row_count=5) == "success"
    assert m.classify_statement_result(row_count=0) == "empty"
    assert m.classify_statement_result(error="timeout") == "failed"
    assert m.classify_statement_result(attempted=False) == "not_attempted"

def test_coverage_ledger_requires_all_three_statements():
    rows=m.build_statement_coverage(["600000"], {
        "600000": {"资产负债表":{"status":"success","rows":3},
                   "利润表":{"status":"empty","rows":0}}
    })
    assert len(rows)==3
    states={x["statement_type"]:x["status"] for x in rows}
    assert states["资产负债表"]=="success"
    assert states["利润表"]=="empty"
    assert states["现金流量表"]=="not_attempted"



def test_shard_assignment_is_stable_when_universe_membership_changes():
    original = ["000001", "000002", "600000", "430047"]
    expanded = ["000001", "000002", "000003", "600000", "430047"]
    before = {code: m.shard_for_security(code, 8) for code in original}
    after = {code: m.shard_for_security(code, 8) for code in expanded}
    assert all(after[code] == shard for code, shard in before.items())


def test_shard_assignment_is_bounded_and_rejects_invalid_count():
    for code in ("000001", "600000", "430047", "920001"):
        shard = m.shard_for_security(code, 8)
        assert 0 <= shard < 8
    import pytest
    with pytest.raises(ValueError):
        m.shard_for_security("600000", 0)
