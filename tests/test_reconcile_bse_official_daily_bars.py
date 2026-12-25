import json
from scripts.reconcile_bse_official_daily_bars import reconcile

def write_bars(path,rows):
    path.write_text("".join(json.dumps(x)+"\n" for x in rows),encoding="utf-8")

def report(day,turnover):
    return json.dumps([{"xxzrlx":"2","rq":day.replace("-",""),"hqcjje":turnover,"gpgsjs":2,"hqcjzs":2,"hqcjbs":0,"drxzjs":0}]).encode()

def test_bse_kline_turnover_matches_official_daily_report_and_counts_zero_trade(tmp_path):
    bars=tmp_path/"bars.jsonl"
    write_bars(bars,[
        {"code":"920000","trade_date":"2021-11-15","turnover_cny":100,"volume_shares":10},
        {"code":"920000","trade_date":"2021-11-16","turnover_cny":150,"volume_shares":15},
        {"code":"920001","trade_date":"2021-11-16","turnover_cny":0,"volume_shares":0},
    ])
    reports={"2021-11-15":report("2021-11-15",100),"2021-11-16":report("2021-11-16",150)}
    result=reconcile(bars,tmp_path/"out",fetcher=lambda day:reports[day],sleep_seconds=0)
    assert result["sessions_expected"]==2
    assert result["turnover_exact_match_sessions"]==2
    assert result["all_sessions_turnover_reconciled"] is True
    assert result["zero_volume_rows"]==1
    rows=[json.loads(x) for x in (tmp_path/"out/bse_session_reconciliation.jsonl").read_text().splitlines()]
    assert rows[1]["expected_codes_by_observed_lifecycle_interval"]==2
    assert rows[1]["zero_trade_no_volume_codes"]==1
    assert rows[1]["unexplained_missing_codes"]==0
    assert result["c2_eligible"] is False

def test_bse_kline_reconciliation_fails_on_unexplained_gap(tmp_path):
    bars=tmp_path/"bars.jsonl"
    write_bars(bars,[
        {"code":"920000","trade_date":"2021-11-15","turnover_cny":100,"volume_shares":10},
        {"code":"920000","trade_date":"2021-11-17","turnover_cny":100,"volume_shares":10},
        {"code":"920001","trade_date":"2021-11-16","turnover_cny":50,"volume_shares":5},
    ])
    reports={d:report(d,t) for d,t in [("2021-11-15",100),("2021-11-16",50),("2021-11-17",100)]}
    result=reconcile(bars,tmp_path/"out",fetcher=lambda day:reports[day],sleep_seconds=0)
    assert result["all_sessions_turnover_reconciled"] is True
    assert result["all_observed_lifecycle_intervals_gap_free"] is False
    assert result["unexplained_missing_rows"]==1


def test_bse_daily_report_reconciliation_resumes_from_hash_verified_raw_pages(tmp_path):
    bars=tmp_path/"bars.jsonl"
    write_bars(bars,[{"code":"920000","trade_date":"2021-11-15","turnover_cny":100,"volume_shares":10}])
    out=tmp_path/"out"
    calls=[]
    first=reconcile(bars,out,fetcher=lambda day:(calls.append(day) or report(day,100)),sleep_seconds=0,workers=2)
    assert first["checkpoint"]["completed_reports"]==1
    second=reconcile(bars,out,fetcher=lambda day:(_ for _ in ()).throw(AssertionError("must resume")),
                     sleep_seconds=0,workers=2)
    assert second["all_sessions_turnover_reconciled"] is True
    assert calls==["2021-11-15"]


def test_bse_daily_report_reconciliation_rejects_stale_checkpoint_input(tmp_path):
    bars=tmp_path/"bars.jsonl"
    write_bars(bars,[{"code":"920000","trade_date":"2021-11-15","turnover_cny":100,"volume_shares":10}])
    out=tmp_path/"out"
    reconcile(bars,out,fetcher=lambda day:report(day,100),sleep_seconds=0)
    write_bars(bars,[{"code":"920000","trade_date":"2021-11-15","turnover_cny":101,"volume_shares":10}])
    try:
        reconcile(bars,out,fetcher=lambda day:report(day,101),sleep_seconds=0)
    except ValueError as exc:
        assert "input changed" in str(exc)
    else:
        raise AssertionError("stale report checkpoint must be rejected")
