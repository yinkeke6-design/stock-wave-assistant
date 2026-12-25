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
