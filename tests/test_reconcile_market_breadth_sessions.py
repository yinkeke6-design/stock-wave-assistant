from scripts.reconcile_market_breadth_sessions import reconcile


def test_reconciles_traded_suspended_missing_and_unexpected_separately():
    universe = [
        {"code": "sh.600000", "ipoDate": "2000-01-01", "outDate": ""},
        {"code": "sz.000001", "ipoDate": "2001-01-01", "outDate": ""},
        {"code": "bj.430001", "ipoDate": "2015-01-01", "outDate": "2020-12-31"},
    ]
    bars = [
        {"date": "2020-01-02", "code": "sh.600000", "tradestatus": "1"},
        {"date": "2020-01-02", "code": "sz.000001", "tradestatus": "0"},
        {"date": "2020-01-02", "code": "bj.430001", "tradestatus": "1"},
    ]
    report = reconcile(universe, bars, ["2020-01-02"])
    day = report["daily"][0]
    assert day["expected"] == 3
    assert day["traded"] == 2
    assert day["suspended_explicit"] == 1
    assert day["missing_unexplained"] == 0
    assert day["unexpected"] == 0
    assert report["all_sessions_reconciled"] is True


def test_absent_bar_is_missing_not_suspension():
    universe = [{"code": "sh.600000", "ipoDate": "2000-01-01", "outDate": ""}]
    report = reconcile(universe, [], ["2020-01-02"])
    day = report["daily"][0]
    assert day["suspended_explicit"] == 0
    assert day["missing_unexplained"] == 1
    assert report["all_sessions_reconciled"] is False


def test_out_of_interval_bar_is_unexpected_and_duplicate_keys_fail_gate():
    universe = [{"code": "bj.430001", "ipoDate": "2015-01-01", "outDate": "2018-01-01"}]
    bars = [
        {"date": "2020-01-02", "code": "bj.430001", "tradestatus": "1"},
        {"date": "2020-01-02", "code": "bj.430001", "tradestatus": "1"},
    ]
    report = reconcile(universe, bars, ["2020-01-02"])
    assert report["daily"][0]["expected"] == 0
    assert report["daily"][0]["unexpected"] == 1
    assert report["duplicate_bar_keys"] == 1
    assert report["all_sessions_reconciled"] is False


def test_bse_probe_exposes_current_history_boundary_and_never_claims_delisted_history():
    from scripts.probe_bse_eastmoney import (
        BSE_DAILY_HISTORY_START_DATE,
        BSE_HISTORICAL_DELISTED_COVERAGE_VERIFIED,
    )

    assert BSE_DAILY_HISTORY_START_DATE == "20210101"
    assert BSE_HISTORICAL_DELISTED_COVERAGE_VERIFIED is False
