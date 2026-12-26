from scripts.enrich_bse_delisted_candidate_dates import extract_out_date, extract_ipo_date

def test_extracts_explicit_effective_delisting_date():
    result=extract_out_date("公司股票将于2026年7月29日被北京证券交易所终止上市并摘牌。")
    assert result["outDate"] == "2026-07-29"
    assert result["outDate_verified"] is True
    assert "2026年7月29日" in result["outDate_evidence"][0]["evidence"]

def test_does_not_substitute_publication_date_for_effective_date():
    result=extract_out_date("2026年7月29日公告：公司股票存在可能终止上市的风险。")
    assert result["outDate"] is None
    assert result["outDate_verified"] is False

def test_conflicting_explicit_dates_fail_closed():
    result=extract_out_date("终止上市日期：2026年7月29日；摘牌日期：2026年7月30日。")
    assert result["outDate"] is None
    assert result["outDate_verified"] is False
    assert result["outDate_status"] == "conflicting_dates"

def test_extracts_bse_first_listing_date_from_official_ipo_wording():
    result=extract_ipo_date("本公司股票将于2021年11月15日在北京证券交易所上市交易。")
    assert result["ipoDate"] == "2021-11-15"
    assert result["ipoDate_verified"] is True

def test_does_not_treat_ipo_announcement_date_as_first_listing_date():
    result=extract_ipo_date("本公告于2021年11月15日发布，敬请关注。")
    assert result["ipoDate"] is None
    assert result["ipoDate_verified"] is False

def test_extracts_ipo_date_from_sponsor_summary_wording():
    result=extract_ipo_date("发行人于2021年11月15日在北京证券交易所上市。")
    assert result["ipoDate"] == "2021-11-15"
    assert result["ipoDate_verified"] is True

def test_extracts_bse_listing_time_from_sponsor_work_summary():
    result=extract_ipo_date("本次证券上市时间 2021 年 11 月 15 日平移至北京证券交易所上市。")
    assert result["ipoDate"] == "2021-11-15"
    assert result["ipoDate_verified"] is True

def test_risk_warning_is_not_downloaded_or_promoted_to_delisted_lifecycle(tmp_path):
    import json
    from pathlib import Path
    from scripts.enrich_bse_delisted_candidate_dates import enrich
    source=tmp_path/"candidates.jsonl"
    row={"code":"920023","announcement_title":"关于公司股票可能被实施重大违法强制退市的风险提示公告",
         "document_url":"https://static.cninfo.com.cn/risk.pdf"}
    source.write_text(json.dumps(row,ensure_ascii=False)+"\n",encoding="utf-8")
    def no_download(_url):
        raise AssertionError("risk warning PDF must not be downloaded for lifecycle enrichment")
    report=enrich(source,tmp_path/"out",downloader=no_download)
    enriched=json.loads((tmp_path/"out"/"bse_delisted_candidates_enriched.jsonl").read_text().splitlines()[0])
    assert report["errors"]==[]
    assert enriched["outDate_verified"] is False
    assert enriched["outDate_status"]=="risk_warning_or_nonfinal_notice"


def test_extracts_effective_dates_from_bse_transfer_out_notices():
    cases = [
        ("同意公司于 2022 年 4 月 26 日在北交所终止上市。", "2022-04-26"),
        ("同意公司于2022年7月18日在北交所终止上市。", "2022-07-18"),
        ("同意公司于2022年7月25日起在北交所终止上市。", "2022-07-25"),
    ]
    for text, expected in cases:
        result = extract_out_date(text)
        assert result["outDate"] == expected, result
        assert result["outDate_verified"] is True

def test_bse_transfer_out_parser_does_not_confuse_notice_receipt_date_with_effective_date():
    text = (
        "公司于2022年7月13日收到北京证券交易所下发的同意函，"
        "同意公司于2022年7月18日在北交所终止上市。"
    )
    result = extract_out_date(text)
    assert result["outDate"] == "2022-07-18"
    assert result["outDate_verified"] is True


def test_extracts_bse_dates_when_pdf_line_wrap_splits_termination_phrase():
    text = (
        "同意公司于2022年7月25日起在北交所终止\n"
        "上市。"
    )
    result = extract_out_date(text)
    assert result["outDate"] == "2022-07-25"
    assert result["outDate_verified"] is True


def test_extracts_bse_conversion_date_from_same_year_transition_notice():
    text = (
        "公司于2021年8月31日召开临时股东大会，"
        "同年11月15日北京证券交易所设立，公司身份转换为北交所上市公司。"
    )
    result = extract_ipo_date(text)
    assert result["ipoDate"] == "2021-11-15"
    assert result["ipoDate_verified"] is True
    assert result["ipoDate_status"] == "verified_bse_exchange_conversion_date"



def test_enrich_uses_explicit_bse_conversion_date_from_delisting_pdf(tmp_path, monkeypatch):
    import json
    import scripts.enrich_bse_delisted_candidate_dates as module

    source = tmp_path / "candidates.jsonl"
    source.write_text(json.dumps({
        "code": "833994",
        "announcement_title": "关于公司股票在北京证券交易所终止上市的公告",
        "document_url": "https://static.cninfo.com.cn/finalpage/2022-07-22/1214121811.PDF",
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    pdf_text = (
        "公司于2021年8月31日召开临时股东大会，"
        "同年11月15日北京证券交易所设立，公司身份转换为北交所上市公司。"
        "同意公司于2022年7月25日起在北交所终止\n上市。"
    )
    monkeypatch.setattr(module, "_read_pdf", lambda _raw: (pdf_text, 1))
    report = module.enrich(source, tmp_path / "out", downloader=lambda _url: b"%PDF-test")
    row = json.loads((tmp_path / "out" / "bse_delisted_candidates_enriched.jsonl").read_text().splitlines()[0])
    assert report["errors"] == []
    assert row["ipoDate"] == "2021-11-15"
    assert row["ipoDate_verified"] is True
    assert row["outDate"] == "2022-07-25"
    assert row["outDate_verified"] is True
    assert row["ipo_date_evidence_kind"] == "bse_transition_date_in_official_delisting_notice"



def test_does_not_use_received_delisting_consent_date_as_ipo_date():
    text = (
        "公司于2022年4月25日收到北京证券交易所下发的同意函，"
        "同意公司于2022年4月26日在北交所终止上市。"
    )
    result = extract_ipo_date(text)
    assert result["ipoDate"] is None
    assert result["ipoDate_verified"] is False


def test_delisting_enrichment_keeps_ipo_unknown_without_bse_conversion_evidence(tmp_path, monkeypatch):
    import json
    import scripts.enrich_bse_delisted_candidate_dates as module

    source = tmp_path / "candidates.jsonl"
    source.write_text(json.dumps({
        "code": "832317",
        "announcement_title": "关于公司股票在北京证券交易所终止上市的公告",
        "document_url": "https://static.cninfo.com.cn/finalpage/2022-04-25/1213098305.PDF",
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    pdf_text = (
        "公司于2022年4月25日收到北京证券交易所下发的同意函，"
        "同意公司于2022年4月26日在北交所终止上市。"
    )
    monkeypatch.setattr(module, "_read_pdf", lambda _raw: (pdf_text, 1))
    module.enrich(source, tmp_path / "out", downloader=lambda _url: b"%PDF-test")
    row = json.loads((tmp_path / "out" / "bse_delisted_candidates_enriched.jsonl").read_text().splitlines()[0])
    assert row["outDate"] == "2022-04-26"
    assert row["outDate_verified"] is True
    assert row["ipoDate"] is None
    assert row["ipoDate_verified"] is False



def test_does_not_read_termination_date_label_as_ipo_date():
    result = extract_ipo_date("终止上市日期：2022年4月26日；摘牌日期：2022年4月26日。")
    assert result["ipoDate"] is None
    assert result["ipoDate_verified"] is False
