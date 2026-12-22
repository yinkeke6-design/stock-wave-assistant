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



def test_universe_source_audit_fails_closed_when_required_exchange_source_missing():
    audit = m.summarize_universe_sources({
        "sse_main": "success",
        "sse_star": "success",
        "szse_a": "success",
        "bse_active": "failed",
        "sina_fallback": "success",
    })
    assert audit["required_sources_complete"] is False
    assert audit["failed_or_missing_required_sources"] == ["bse_active"]
    assert audit["optional_sources_status"] == "success"


def test_universe_source_audit_does_not_treat_optional_fallback_as_required():
    audit = m.summarize_universe_sources({
        "sse_main": "success",
        "sse_star": "success",
        "szse_a": "success",
        "bse_active": "success",
        "sina_fallback": "failed",
    })
    assert audit["required_sources_complete"] is True
    assert audit["failed_or_missing_required_sources"] == []


def test_stable_shard_assignment_survives_universe_membership_changes():
    before = ["000001", "600000", "600584", "830799"]
    after = before + ["920001"]
    prior = {code: m.shard_for_security(code, 8) for code in before}
    later = {code: m.shard_for_security(code, 8) for code in after}
    assert all(prior[code] == later[code] for code in before)
    assert all(0 <= shard < 8 for shard in later.values())


def test_stable_shard_assignment_rejects_invalid_count():
    import pytest
    with pytest.raises(ValueError):
        m.shard_for_security("600000", 0)


def test_required_universe_source_failure_blocks_collection_even_if_fallback_succeeds():
    import pytest
    audit = m.summarize_universe_sources({
        "sse_main": "success", "sse_star": "success", "szse_a": "success",
        "bse_active": "failed", "sina_fallback": "success",
    })
    with pytest.raises(SystemExit, match="bse_active"):
        m.require_complete_universe_sources(audit)


def test_invalid_schema_required_source_blocks_collection():
    import pytest
    audit = m.summarize_universe_sources({
        "sse_main": "success", "sse_star": "success", "szse_a": "success",
        "bse_active": "invalid_schema", "sina_fallback": "success",
    })
    with pytest.raises(SystemExit, match="bse_active"):
        m.require_complete_universe_sources(audit)



def test_pit_readiness_never_infers_publication_from_report_period():
    rows = [{
        "report_period": "2025-12-31",
        "first_public_at": None,
        "known_at": None,
        "captured_at": "2026-12-23T00:00:00+00:00",
        "source_time_precision": None,
        "time_semantics_verified": False,
    }]
    result = m.summarize_pit_readiness(rows)
    assert result["observations"] == 1
    assert result["pit_ready_observations"] == 0
    assert result["strict_pit_ready"] is False
    assert result["reason_counts"]["first_public_at:missing"] == 1
    assert result["reason_counts"]["known_at:missing"] == 1


def test_empty_financial_dataset_is_not_strict_pit_ready():
    result = m.summarize_pit_readiness([])
    assert result["observations"] == 0
    assert result["strict_pit_ready"] is False



def test_pit_readiness_rejects_naive_timestamp():
    rows = [{
        "first_public_at": "2025-01-02T10:00:00+08:00",
        "known_at": "2025-01-02T09:00:00",
        "captured_at": "2025-01-02T11:00:00+08:00",
        "source_time_precision": "timestamp",
        "time_semantics_verified": True,
    }]
    result = m.summarize_pit_readiness(rows)
    assert result["strict_pit_ready"] is False
    assert result["reason_counts"]["known_at:timezone_missing"] == 1


def test_pit_readiness_rejects_known_time_before_publication():
    rows = [{
        "first_public_at": "2025-01-02T10:00:00+08:00",
        "known_at": "2025-01-02T09:00:00+08:00",
        "captured_at": "2025-01-02T11:00:00+08:00",
        "source_time_precision": "timestamp",
        "time_semantics_verified": True,
    }]
    result = m.summarize_pit_readiness(rows)
    assert result["strict_pit_ready"] is False
    assert result["reason_counts"]["known_before_first_publication"] == 1


def test_overall_pit_admission_rejects_incomplete_coverage_even_if_timestamps_ready():
    ready = {"strict_pit_ready": True}
    complete_rows = [{"status": "success"}]
    assert m.strict_pit_admission_ready(ready, True, complete_rows, 1, 10) is True
    assert m.strict_pit_admission_ready(ready, False, complete_rows, 1, 10) is False
    assert m.strict_pit_admission_ready(ready, True, [{"status": "empty"}], 1, 10) is False
    assert m.strict_pit_admission_ready(ready, True, complete_rows, 0, 10) is False
    assert m.strict_pit_admission_ready(ready, True, complete_rows, 1, 0) is False
