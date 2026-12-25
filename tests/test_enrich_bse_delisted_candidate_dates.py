from scripts.enrich_bse_delisted_candidate_dates import extract_out_date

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
