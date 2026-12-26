import json
from scripts.reconcile_bse_official_daily_bars import reconcile,suspension_coverage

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
    assert rows[1]["zero_trade_codes"]==["920001"]
    assert rows[1]["missing_codes"]==[]
    assert rows[1]["positive_turnover_codes_list"]==["920000"]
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


def test_bse_daily_report_reuses_official_reports_when_kline_input_expands(tmp_path):
    bars=tmp_path/"bars.jsonl"
    write_bars(bars,[{"code":"920000","trade_date":"2021-11-15","turnover_cny":100,"volume_shares":10}])
    out=tmp_path/"out";calls=[]
    reconcile(bars,out,fetcher=lambda day:(calls.append(day) or report(day,100)),sleep_seconds=0)
    write_bars(bars,[{"code":"920000","trade_date":"2021-11-15","turnover_cny":101,"volume_shares":10}])
    result=reconcile(bars,out,fetcher=lambda day:(_ for _ in ()).throw(AssertionError("daily report is independent of K-line changes")),
                     sleep_seconds=0)
    assert result["all_sessions_turnover_reconciled"] is False
    assert result["checkpoint"]["bars_input_changed"] is True
    assert calls==["2021-11-15"]


def test_bse_reconciliation_classifies_zero_volume_only_with_hash_verified_cninfo_intervals(tmp_path):
    import hashlib
    bars=tmp_path/"bars.jsonl"
    write_bars(bars,[
        {"code":"920000","trade_date":"2021-11-15","turnover_cny":0,"volume_shares":0},
        {"code":"920001","trade_date":"2021-11-15","turnover_cny":100,"volume_shares":10},
        {"code":"920000","trade_date":"2021-11-16","turnover_cny":0,"volume_shares":0},
        {"code":"920001","trade_date":"2021-11-16","turnover_cny":100,"volume_shares":10},
        {"code":"920000","trade_date":"2021-11-17","turnover_cny":50,"volume_shares":5},
        {"code":"920001","trade_date":"2021-11-17","turnover_cny":50,"volume_shares":5},
    ])
    artifact_root=tmp_path/"artifacts";payload_dir=artifact_root/"cninfo";payload_dir.mkdir(parents=True)
    payload_path=payload_dir/"920000-page-001.json";payload_path.write_bytes(b'{"announcements":[]}') 
    payload_hash=hashlib.sha256(payload_path.read_bytes()).hexdigest()
    event_dir=tmp_path/"events";pdf_dir=event_dir/"raw-pdfs";pdf_dir.mkdir(parents=True)
    events=[]
    for kind,day,aid in [("suspension","2021-11-15","S1"),("resumption","2021-11-17","R1")]:
        pdf_path=pdf_dir/f"{aid}.pdf";pdf_path.write_bytes(f"%PDF-{aid}".encode())
        pdf_hash=hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        url=f"https://static.cninfo.com.cn/2021/{aid}.pdf"
        events.append({
            "code":"920000","event_type":kind,"event_date":day,"event_date_verified":True,
            "source_public_at":None,"publication_time_status":"UNKNOWN",
            "source_pdf_sha256":pdf_hash,"source_pdf_path":f"raw-pdfs/{aid}.pdf",
            "source_pdf_pages":1,"source_pdf_bytes":len(pdf_path.read_bytes()),
            "event_date_evidence":[{"date":day,"evidence":f"stock {kind} effective {day}"}],
            "source_event_evidence":{"document_id":aid,"publisher":"cninfo","url":url,
                "source_payload_path":"cninfo/920000-page-001.json","source_payload_sha256":payload_hash,
                "source_pdf_path":f"raw-pdfs/{aid}.pdf","source_pdf_sha256":pdf_hash,
                "effective_date":day,"event_type":kind}
        })
    event_jsonl=event_dir/"bse_suspension_resumption_events.jsonl"
    event_jsonl.write_text("".join(json.dumps(x)+"\n" for x in events),encoding="utf-8")
    reports={d:report(d,100) for d in ("2021-11-15","2021-11-16","2021-11-17")}
    result=reconcile(bars,tmp_path/"out",fetcher=lambda day:reports[day],sleep_seconds=0,
                     suspension_events_jsonl=event_jsonl,artifact_root=artifact_root)
    assert result["suspension_classification_verified"] is True
    assert result["verified_suspension_notice_rows"]==1
    assert result["verified_resumption_notice_rows"]==1
    assert result["zero_volume_rows_covered_by_verified_suspension"]==2
    assert result["zero_volume_rows_unclassified"]==0
    assert result["independent_historical_roster_verified"] is False


def test_verified_delisting_date_closes_open_suspension_without_faking_resumption(tmp_path):
    from scripts.reconcile_bse_official_daily_bars import load_verified_delisting_dates
    artifact_root=tmp_path/"artifacts";identity_dir=artifact_root/"bse-current";identity_dir.mkdir(parents=True)
    identity={
        "code":"920305","row_status":"delisted_candidate","outDate":"2026-07-30",
        "outDate_verified":True,"source_url":"https://static.cninfo.com.cn/finalpage/2026-07-29/1225446929.PDF",
        "source_pdf_pages":3,"source_payload_sha256":"a"*64,"source_ipo_pdf_hashes":["b"*64]
    }
    (identity_dir/"bse_historical_identity.jsonl").write_text(json.dumps(identity)+"\n",encoding="utf-8")
    dates=load_verified_delisting_dates(artifact_root)
    zero=[{"code":"920305","trade_date":"2026-04-30"},{"code":"920305","trade_date":"2026-07-08"}]
    events=[{"code":"920305","event_type":"suspension","event_date":"2026-04-30"}]
    covered,unclassified=suspension_coverage(zero,events,dates)
    assert dates=={"920305":"2026-07-30"}
    assert covered==zero
    assert unclassified==[]


def test_open_ended_suspension_without_resumption_does_not_classify_zero_volume_rows():
    zero=[{"code":"920000","trade_date":"2021-11-15"}]
    events=[{"code":"920000","event_type":"suspension","event_date":"2021-11-15"}]
    covered,unclassified=suspension_coverage(zero,events)
    assert covered==[]
    assert unclassified==zero
