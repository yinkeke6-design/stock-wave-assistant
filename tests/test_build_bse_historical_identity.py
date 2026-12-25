import csv,json
from scripts.build_bse_historical_identity import build

def test_bse_identity_master_keeps_current_and_verified_delisted_rows_separate(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920000,安徽凤凰,20201223\n920001,纬达光电,20221227\n",encoding="utf-8")
    current_manifest=tmp_path/"current-manifest.json"
    current_manifest.write_text(json.dumps({"pages_fetched":18,"pages_expected":18,"page_payloads":[{"page":i} for i in range(18)]}),encoding="utf-8")
    delisted=tmp_path/"delisted.jsonl"
    delisted.write_text(json.dumps({
        "code":"920680","name":"广道退","ipoDate":"2021-11-15","ipoDate_verified":True,
        "outDate":"2026-01-05","outDate_verified":True,
        "source_public_at":"2025-12-30T16:00:00+00:00","source_public_at_verified":True,
        "document_url":"https://static.cninfo.com.cn/finalpage/delist.pdf",
        "source_pdf_sha256":"a"*64,"source_pdf_pages":3,"ipoDate_evidence":[{"source_ipo_pdf_sha256":"b"*64}]
    },ensure_ascii=False)+"\n",encoding="utf-8")
    delisted_manifest=tmp_path/"delisted-manifest.json"
    delisted_manifest.write_text(json.dumps({"pagination_complete":True}),encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out)
    rows=[json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text(encoding="utf-8").splitlines()]
    assert report["combined_unique_codes"]==3
    assert report["delisted_lifecycle_rows_with_verified_ipo_and_out_dates"]==1
    assert report["current_roster_pages_fetched"]==18
    assert report["current_roster_pages_expected"]==18
    assert report["delisted_search_pagination_complete"] is True
    assert report["current_rows_missing_verified_bse_ipoDate"]==2
    assert report["coverage_complete"] is False
    assert next(x for x in rows if x["code"]=="920000")["ipoDate"] is None


def test_bse_identity_master_retains_920xxx_kline_only_candidates_without_promoting_first_bar_to_ipo(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920000,安徽凤凰,20201223\n",encoding="utf-8")
    current_manifest=tmp_path/"current-manifest.json"
    current_manifest.write_text(json.dumps({"pages_fetched":18,"pages_expected":18}),encoding="utf-8")
    delisted=tmp_path/"delisted.jsonl"
    delisted.write_text("",encoding="utf-8")
    delisted_manifest=tmp_path/"delisted-manifest.json"
    delisted_manifest.write_text(json.dumps({"pagination_complete":True}),encoding="utf-8")
    candidates=tmp_path/"candidates.jsonl"
    candidates.write_text(json.dumps({"code":"920305","first_bar_date":"2021-08-26",
                                      "last_bar_date":"2026-07-29","source_payload_sha256":"a"*64})+"\n",
                         encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete":False}),encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest)
    rows=[json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text().splitlines()]
    candidate=next(x for x in rows if x["code"]=="920305")
    assert report["historical_kline_candidate_rows"]==1
    assert report["historical_kline_range_scan_complete"] is False
    assert candidate["row_status"]=="historical_kline_candidate"
    assert candidate["first_observed_bar_date"]=="2021-08-26"
    assert candidate["ipoDate"] is None
    assert candidate["ipoDate_verified"] is False
    assert candidate["source_public_at"] is None


def test_bse_identity_master_attaches_verified_cninfo_ipo_pdf_to_range_candidate(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920000,安徽凤凰,20201223\n",encoding="utf-8")
    current_manifest=tmp_path/"current-manifest.json"
    current_manifest.write_text(json.dumps({"pages_fetched":18,"pages_expected":18}),encoding="utf-8")
    delisted=tmp_path/"delisted.jsonl";delisted.write_text("",encoding="utf-8")
    delisted_manifest=tmp_path/"delisted-manifest.json"
    delisted_manifest.write_text(json.dumps({"pagination_complete":True}),encoding="utf-8")
    candidates=tmp_path/"candidates.jsonl"
    candidates.write_text(json.dumps({"code":"920305","first_bar_date":"2021-08-26",
                                      "last_bar_date":"2026-07-29","source_payload_sha256":"a"*64})+"\n",
                         encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    ipo=tmp_path/"ipo.jsonl"
    ipo.write_text(json.dumps({"code":"920305","name":"历史候选","ipoDate":"2021-08-26",
        "ipoDate_verified":True,"source_public_at":"2021-08-20T02:00:00+00:00",
        "source_public_at_verified":True,"source_publication_evidence":{"document_id":"IPO305"},
        "source_pdf_sha256":"c"*64,"document_url":"https://static.cninfo.com.cn/IPO305.pdf"})+"\n",
        encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
        range_candidates_jsonl=candidates,range_manifest_path=range_manifest,range_ipo_jsonl=ipo)
    row=next(json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text().splitlines()
             if json.loads(x)["code"]=="920305")
    assert report["historical_kline_candidates_with_verified_ipoDate"]==1
    assert row["ipoDate"]=="2021-08-26"
    assert row["first_observed_bar_date"]=="2021-08-26"
    assert row["source_public_at_verified"] is True
