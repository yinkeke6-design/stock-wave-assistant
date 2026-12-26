import json
from scripts.audit_market_breadth_identity_and_pit import audit

def setup_inputs(tmp_path, normalized):
    src=tmp_path/"source"; bse=tmp_path/"bse"; market=tmp_path/"market"
    src.mkdir(); bse.mkdir(); market.mkdir()
    (src/"security-master-all-instruments.jsonl").write_text(json.dumps({"code":"sh.600000","type":"1"})+"\n")
    (src/"equity-universe.jsonl").write_text(json.dumps({"code":"sh.600000","type":"1"})+"\n")
    (bse/"bse_probe_manifest.json").write_text(json.dumps({"source":"Eastmoney","current_universe_complete":True}))
    (bse/"bse_securities.csv").write_text("code,name,list_date\n830001,Example,20200101\n")
    (market/"normalized.jsonl").write_text("".join(json.dumps(row)+"\n" for row in normalized))
    return src,bse,market

def test_c2_c6_fail_closed_without_delisted_bse_and_official_publish_time(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[{"source_public_at":None,"known_at":"2026-12-24T00:00:00Z","source_record":{"trade_date":"20261223"}}])
    report=audit(src,bse,market)
    assert report["bse_current_unique_codes"] == 1
    assert report["historical_bse_delisted_rows"] == 0
    assert report["C2"]["pass"] is False
    assert report["C6"]["pass"] is False
    assert report["contract_pass"] is False

def test_c6_rejects_timestamp_without_official_provenance(tmp_path):
    row={"source_public_at":"2026-12-23T16:00:00+08:00","known_at":"2026-12-24T00:00:00Z"}
    src,bse,market=setup_inputs(tmp_path,[row])
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is False
    assert report["records_with_verified_official_source_public_at"] == 0

def test_c6_accepts_only_explicit_official_document_evidence(tmp_path):
    timestamp="2026-12-23T16:00:00+08:00"
    src,bse,market=setup_inputs(tmp_path,[])
    payload=b'{"publishTime":"2026-12-23T16:00:00+08:00","documentId":"daily-20261223"}'
    (market/"official-payload.json").write_bytes(payload)
    import hashlib
    row={"source_public_at":timestamp,"source_public_at_verified":True,
         "source_publication_evidence":{"published_at":timestamp,"publisher":"sse","document_id":"daily-20261223",
                                        "source_field":"publishTime","source_payload_path":"official-payload.json",
                                        "source_payload_sha256":hashlib.sha256(payload).hexdigest(),
                                        "url":"https://www.sse.com.cn/market/stockdata/overview/"}}
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is True
    assert report["records_with_verified_official_source_public_at"] == 1

def test_c6_rejects_non_official_host_even_with_verification_flag(tmp_path):
    timestamp="2026-12-23T16:00:00+08:00"
    src,bse,market=setup_inputs(tmp_path,[])
    payload=b'{"publishTime":"2026-12-23T16:00:00+08:00"}'
    (market/"official-payload.json").write_bytes(payload)
    import hashlib
    row={"source_public_at":timestamp,"source_public_at_verified":True,
         "source_publication_evidence":{"published_at":timestamp,"publisher":"sse","document_id":"fake",
                                        "source_field":"publishTime","source_payload_path":"official-payload.json",
                                        "source_payload_sha256":hashlib.sha256(payload).hexdigest(),
                                        "url":"https://example.com/fake"}}
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is False

def test_c2_rejects_roster_without_complete_official_manifest(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    rows=[{"code":"bj.830001","ipoDate":"2020-01-01","outDate":"2024-01-01",
           "source_url":"https://www.bse.cn/example","source_public_at":"2020-01-01T09:00:00+08:00"}]
    (bse/"bse_historical_identity.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    # Per-row official URLs and timestamps alone do not prove the roster is complete.
    report=audit(src,bse,market)
    assert report["historical_bse_roster_official_and_timestamped"] is False
    assert report["C2"]["pass"] is False

def test_c2_reports_partial_bse_lifecycle_master_without_claiming_coverage(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    known="2026-12-25T00:00:00+00:00"
    rows=[
        {"code":"920000","row_status":"current","ipoDate":None,"ipoDate_verified":False,"outDate":None,
         "source_url":"https://www.bse.cn/nqxxController/nqxxCnzq.do","source_payload_sha256":"a"*64,"known_at":known},
        {"code":"920001","row_status":"current","ipoDate":None,"ipoDate_verified":False,"outDate":None,
         "source_url":"https://www.bse.cn/nqxxController/nqxxCnzq.do","source_payload_sha256":"a"*64,"known_at":known},
        {"code":"920680","row_status":"delisted_candidate","ipoDate":"2021-11-15","ipoDate_verified":True,
         "outDate":"2026-01-05","outDate_verified":True,"source_url":"https://static.cninfo.com.cn/finalpage/delist.pdf",
         "source_payload_sha256":"b"*64,"known_at":known,"source_public_at":"2025-12-30T16:00:00+00:00",
         "source_public_at_verified":True},
    ]
    (bse/"bse_historical_identity.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    (bse/"bse_historical_identity_manifest.json").write_text(json.dumps({
        "source_authenticity_verified":True,"coverage_complete":False,"combined_unique_codes":3,
        "current_roster_pages_fetched":18,"current_roster_pages_expected":18
    }))
    report=audit(src,bse,market)
    assert report["historical_bse_roster_rows"]==3
    assert report["historical_bse_current_rows"]==2
    assert report["historical_bse_delisted_rows"]==1
    assert report["historical_bse_lifecycle_rows_with_verified_ipo_out_dates"]==0
    assert report["historical_bse_rows_with_invalid_lifecycle_status_or_dates"]==1
    assert report["C2"]["pass"] is False


def test_c2_consumes_hash_verified_bse_daily_reconciliation_manifest(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    rec=bse/"daily-reconciliation"
    rec.mkdir()
    (rec/"bse_session_reconciliation_manifest.json").write_text(json.dumps({
        "source_authenticity_verified":True,
        "all_sessions_turnover_reconciled":True,
        "all_observed_lifecycle_intervals_gap_free":True,
        "unexplained_missing_rows":0,
        "independent_historical_roster_verified":True,
        "suspension_classification_verified":True,
        "verified_suspension_notice_rows":0,
        "zero_volume_rows":0,
        "turnover_mismatch_sessions":0,
        "sessions_with_official_report":1,
        "sessions_expected":1,
        "raw_report_hashes":[{"trade_date":"2021-11-15","sha256":"a"*64}],
        "inputs":{"bse_official_daily_bars":{"sha256":"b"*64}},
        "output_jsonl":{"sha256":"c"*64}
    }))
    report=audit(src,bse,market)
    assert report["per_session_reconciliation_present"] is True
    # The independent historical-master completeness gate still prevents a false C2 pass.
    assert report["C2"]["pass"] is False


def test_c2_rejects_daily_reconciliation_without_raw_report_hashes(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    rec=bse/"daily-reconciliation"
    rec.mkdir()
    (rec/"bse_session_reconciliation_manifest.json").write_text(json.dumps({
        "source_authenticity_verified":True,
        "all_sessions_turnover_reconciled":True,
        "all_observed_lifecycle_intervals_gap_free":True,
        "unexplained_missing_rows":0,
        "turnover_mismatch_sessions":0,
        "sessions_with_official_report":1,
        "sessions_expected":1,
        "raw_report_hashes":[],
        "inputs":{"bse_official_daily_bars":{"sha256":"b"*64}},
        "output_jsonl":{"sha256":"c"*64}
    }))
    report=audit(src,bse,market)
    assert report["per_session_reconciliation_present"] is False


def test_c2_rejects_reconciliation_without_independent_roster_and_suspension_classification(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    rec=bse/"daily-reconciliation"
    rec.mkdir()
    (rec/"bse_session_reconciliation_manifest.json").write_text(json.dumps({
        "source_authenticity_verified":True,
        "all_sessions_turnover_reconciled":True,
        "all_observed_lifecycle_intervals_gap_free":True,
        "unexplained_missing_rows":0,
        "independent_historical_roster_verified":False,
        "suspension_classification_verified":False,
        "verified_suspension_notice_rows":0,
        "zero_volume_rows":293,
        "turnover_mismatch_sessions":0,
        "sessions_with_official_report":1,
        "sessions_expected":1,
        "raw_report_hashes":[{"trade_date":"2021-11-15","sha256":"a"*64}],
        "inputs":{"bse_official_daily_bars":{"sha256":"b"*64}},
        "output_jsonl":{"sha256":"c"*64}
    }))
    report=audit(src,bse,market)
    assert report["per_session_reconciliation_present"] is False
    # Daily-bar reconciliation and zero-volume classification are not C2 issuer-lifecycle gates.
    assert not any("independent complete historical BSE roster" in x for x in report["C2"]["blockers"])
    assert not any("293 zero-volume" in x for x in report["C2"]["blockers"])


def test_cli_returns_blocked_exit_code_when_contract_is_partial(monkeypatch):
    import sys
    from scripts import audit_market_breadth_identity_and_pit as module

    monkeypatch.setattr(
        sys,
        "argv",
        ["audit", "--source-audit", "source", "--bse-dir", "bse", "--market-dir", "market"],
    )
    monkeypatch.setattr(module, "audit", lambda *args: {"contract_pass": False})
    assert module.main() == 2


def test_c2_blocks_when_lifecycle_probe_status_records_failure(tmp_path):
    src, bse, market = setup_inputs(tmp_path, [])
    (bse.parent / "bse-probe-command-status.tsv").write_text(
        "0\tpython current roster probe\n124\tSUITE_DEADLINE_EXCEEDED historical K-line probe\n",
        encoding="utf-8",
    )
    report = audit(src, bse, market)
    assert report["C2"]["pass"] is False
    assert report["C2"]["blockers"]  # Missing issuer lifecycle evidence still blocks C2.
    assert any("exit=124" in item for item in report["failed_probe_commands_diagnostic_only"])


def test_c6_accepts_reproducible_derived_metric_without_official_publication_time(tmp_path):
    import hashlib
    src,bse,market=setup_inputs(tmp_path,[])
    snapshot=b'{"dataset":"daily_bars","trade_date":"20261223","rows":2}'
    (market/"inputs.json").write_bytes(snapshot)
    row={
        "data_class":"derived_metric",
        "observation_date":"2026-12-23",
        "formula_id":"limit_up_count",
        "formula_version":"1.0.0",
        "input_dataset_ids":["a_share_daily_bars"],
        "input_snapshot_path":"inputs.json",
        "input_snapshot_sha256":hashlib.sha256(snapshot).hexdigest(),
        "computed_at":"2026-12-24T01:00:00+00:00",
        "available_at":"2026-12-24T01:00:00+00:00",
        "known_at":"2026-12-24T01:00:00+00:00",
    }
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is True
    assert report["records_with_verified_derived_metric_lineage"] == 1
    assert report["records_with_verified_official_source_public_at"] == 0
    assert report["strict_pit_ready"] is False


def test_c6_rejects_derived_metric_with_missing_input_hash(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    row={
        "data_class":"derived_metric","observation_date":"2026-12-23",
        "formula_id":"limit_up_count","formula_version":"1.0",
        "input_dataset_ids":["a_share_daily_bars"],
        "input_snapshot_path":"missing.json","input_snapshot_sha256":"0"*64,
        "computed_at":"2026-12-24T01:00:00+00:00",
        "available_at":"2026-12-24T01:00:00+00:00",
        "known_at":"2026-12-24T01:00:00+00:00",
    }
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is False


def test_c6_accepts_market_observation_with_payload_lineage_not_official_publish_time(tmp_path):
    import hashlib
    src,bse,market=setup_inputs(tmp_path,[])
    payload=b'{"trade_date":"20261223","source":"exchange market data"}'
    (market/"observation.json").write_bytes(payload)
    row={
        "data_class":"market_observation","trade_date":"20261223",
        "source":"SSE daily market data",
        "source_payload_path":"observation.json",
        "source_payload_sha256":hashlib.sha256(payload).hexdigest(),
        "captured_at":"2026-12-24T01:00:00+00:00",
        "available_at":"2026-12-24T01:00:00+00:00",
        "known_at":"2026-12-24T01:00:00+00:00",
    }
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is True
    assert report["records_with_verified_market_observation_lineage"] == 1
    assert report["records_with_verified_official_source_public_at"] == 0
    assert report["strict_pit_ready"] is False


def test_strict_pit_accepts_market_observation_only_after_available_time(tmp_path):
    import hashlib
    src,bse,market=setup_inputs(tmp_path,[])
    payload=b'{"trade_date":"20261223","source":"market feed"}'
    (market/"observation.json").write_bytes(payload)
    row={
        "data_class":"market_observation","trade_date":"20261223",
        "source":"market feed","source_payload_path":"observation.json",
        "source_payload_sha256":hashlib.sha256(payload).hexdigest(),
        "captured_at":"2026-12-24T01:00:00+00:00",
        "available_at":"2026-12-24T01:00:00+00:00",
        "known_at":"2026-12-24T01:00:00+00:00",
        "pit_decision_at":"2026-12-24T02:00:00+00:00",
    }
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is True
    assert report["strict_pit_ready"] is True


def test_strict_pit_rejects_market_observation_available_after_decision(tmp_path):
    import hashlib
    src,bse,market=setup_inputs(tmp_path,[])
    payload=b'{"trade_date":"20261223","source":"market feed"}'
    (market/"observation.json").write_bytes(payload)
    row={
        "data_class":"market_observation","trade_date":"20261223",
        "source":"market feed","source_payload_path":"observation.json",
        "source_payload_sha256":hashlib.sha256(payload).hexdigest(),
        "captured_at":"2026-12-24T03:00:00+00:00",
        "available_at":"2026-12-24T03:00:00+00:00",
        "known_at":"2026-12-24T03:00:00+00:00",
        "pit_decision_at":"2026-12-24T02:00:00+00:00",
    }
    (market/"normalized.jsonl").write_text(json.dumps(row)+"\n")
    report=audit(src,bse,market)
    assert report["C6"]["pass"] is True
    assert report["strict_pit_ready"] is False

def test_c2_accepts_verified_bounded_issuer_lifecycle_without_daily_bar_reconciliation(tmp_path):
    src,bse,market=setup_inputs(tmp_path,[])
    known="2026-12-25T00:00:00+00:00"
    rows=[{
        "code":"920000","row_status":"current","ipoDate":"2020-12-23","ipoDate_verified":True,
        "outDate":None,"outDate_verified":False,"source_url":"https://www.bse.cn/nqxxController/nqxxCnzq.do",
        "source_payload_sha256":"a"*64,"known_at":known
    }]
    (bse/"bse_historical_identity.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    (bse/"bse_historical_identity_manifest.json").write_text(json.dumps({
        "source_authenticity_verified":True,"coverage_complete":True,"combined_unique_codes":1,
        "current_roster_unique_codes":1,"delisted_lifecycle_rows_with_verified_ipo_and_out_dates":0,
        "current_roster_pages_fetched":18,"current_roster_pages_expected":18,
        "current_lifecycle_complete":True,"delisted_lifecycle_complete":True,
        "official_delisting_search_pagination_complete":True,"delisted_search_pagination_complete":True,
        "cninfo_delisted_search_evidence_complete":True,"cninfo_delisted_page_payload_hashes_valid":True,
        "cninfo_delisted_enrichment_output_hash_valid":True,"cninfo_delisted_query_pagination_valid":True,
        "lifecycle_coverage_complete":True,"range_discovery_complete":True,"range_lifecycle_complete":True
    }))
    (bse.parent/"bse-probe-command-status.tsv").write_text(
        "124\tOPTIONAL_RECONCILIATION_PROBE_TIMEOUT\n",encoding="utf-8")
    report=audit(src,bse,market)
    assert report["C2"]["pass"] is True
    assert report["per_session_reconciliation_present"] is False



def test_c2_rejects_historical_issuer_with_ipo_date_after_delisting(tmp_path):
    src, bse, market = setup_inputs(tmp_path, [])
    known = "2026-12-25T00:00:00+00:00"
    rows = [
        {
            "code": "920000", "row_status": "current",
            "ipoDate": "2020-01-01", "ipoDate_verified": True,
            "outDate": None, "outDate_verified": False,
            "source_url": "https://www.bse.cn/nqxxController/nqxxCnzq.do",
            "source_payload_sha256": "a" * 64, "known_at": known,
        },
        {
            "code": "920778", "row_status": "delisted",
            "ipoDate": "2025-01-01", "ipoDate_verified": True,
            "outDate": "2024-12-31", "outDate_verified": True,
            "source_url": "https://static.cninfo.com.cn/finalpage/delist.pdf",
            "source_payload_sha256": "b" * 64, "known_at": known,
        },
    ]
    (bse / "bse_historical_identity.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    (bse / "bse_historical_identity_manifest.json").write_text(json.dumps({
        "source_authenticity_verified": True,
        "coverage_complete": True,
        "combined_unique_codes": 2,
        "current_roster_pages_fetched": 18,
        "current_roster_pages_expected": 18,
    }))
    report = audit(src, bse, market)
    assert report["historical_bse_lifecycle_rows_with_verified_ipo_out_dates"] == 1
    assert report["historical_bse_roster_official_and_timestamped"] is False
    assert report["C2"]["pass"] is False


def test_c2_rejects_unknown_lifecycle_status_even_when_dates_are_present(tmp_path):
    src, bse, market = setup_inputs(tmp_path, [])
    known = "2026-12-25T00:00:00+00:00"
    row = {
        "code": "920001", "row_status": "delisted_candidate",
        "ipoDate": "2021-11-15", "ipoDate_verified": True,
        "outDate": None, "outDate_verified": False,
        "source_url": "https://www.bse.cn/nqxxController/nqxxCnzq.do",
        "source_payload_sha256": "a" * 64, "known_at": known,
    }
    (bse / "bse_historical_identity.jsonl").write_text(json.dumps(row) + "\\n")
    (bse / "bse_historical_identity_manifest.json").write_text(json.dumps({
        "source_authenticity_verified": True, "coverage_complete": True,
        "combined_unique_codes": 1, "current_roster_unique_codes": 0,
        "delisted_lifecycle_rows_with_verified_ipo_and_out_dates": 0,
        "current_roster_pages_fetched": 18, "current_roster_pages_expected": 18,
        "current_lifecycle_complete": True, "delisted_lifecycle_complete": True,
        "official_delisting_search_pagination_complete": True,
        "delisted_search_pagination_complete": True,
        "cninfo_delisted_search_evidence_complete": True,
        "cninfo_delisted_page_payload_hashes_valid": True,
        "cninfo_delisted_enrichment_output_hash_valid": True,
        "cninfo_delisted_query_pagination_valid": True,
        "lifecycle_coverage_complete": True, "range_discovery_complete": True,
        "range_lifecycle_complete": True,
    }))
    report = audit(src, bse, market)
    assert report["historical_bse_rows_with_invalid_lifecycle_status_or_dates"] == 1
    assert report["C2"]["pass"] is False


def test_c2_rejects_aggregate_coverage_flag_when_component_gate_is_false(tmp_path):
    src, bse, market = setup_inputs(tmp_path, [])
    known = "2026-12-25T00:00:00+00:00"
    row = {
        "code": "920001", "row_status": "current",
        "ipoDate": "2021-11-15", "ipoDate_verified": True,
        "outDate": None, "outDate_verified": False,
        "source_url": "https://www.bse.cn/nqxxController/nqxxCnzq.do",
        "source_payload_sha256": "a" * 64, "known_at": known,
    }
    (bse / "bse_historical_identity.jsonl").write_text(json.dumps(row) + "\\n")
    (bse / "bse_historical_identity_manifest.json").write_text(json.dumps({
        "source_authenticity_verified": True, "coverage_complete": True,
        "combined_unique_codes": 1, "current_roster_unique_codes": 1,
        "delisted_lifecycle_rows_with_verified_ipo_and_out_dates": 0,
        "current_roster_pages_fetched": 18, "current_roster_pages_expected": 18,
        "current_lifecycle_complete": True, "delisted_lifecycle_complete": True,
        "official_delisting_search_pagination_complete": True,
        "delisted_search_pagination_complete": True,
        "cninfo_delisted_search_evidence_complete": True,
        "cninfo_delisted_page_payload_hashes_valid": True,
        "cninfo_delisted_enrichment_output_hash_valid": True,
        "cninfo_delisted_query_pagination_valid": True,
        "lifecycle_coverage_complete": True, "range_discovery_complete": True,
        "range_lifecycle_complete": False,
    }))
    report = audit(src, bse, market)
    assert report["historical_bse_current_rows_with_verified_ipoDate"] == 1
    assert report["historical_bse_rows_with_verified_lifecycle_dates"] == 1
    assert report["C2"]["pass"] is False
