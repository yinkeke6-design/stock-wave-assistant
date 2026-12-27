from scripts.extract_cninfo_event_candidates import extract_candidates


def test_extracts_date_only_when_near_explicit_event_language():
    text = "公司公告：经申请，公司股票将于2026年12月28日起停牌，预计事项完成后复牌。"
    rows = extract_candidates(text)
    assert any(x["event_date"] == "2026-12-28" and x["event_type"] == "suspension" for x in rows)
    assert all(x["event_date_verified"] is False for x in rows)


def test_does_not_turn_unrelated_report_date_into_event_date():
    text = "本公告发布日期为2026年12月28日。公司经营情况正常。"
    assert extract_candidates(text) == []


def test_handles_resumption_and_delisting_context():
    text = "公司股票于2026-12-29复牌。另公司股票将于2027/01/05终止上市。"
    rows = extract_candidates(text)
    assert ("2026-12-29", "resumption") in {(x["event_date"], x["event_type"]) for x in rows}
    assert ("2027-01-05", "delisting") in {(x["event_date"], x["event_type"]) for x in rows}



def test_nearest_event_phrase_prevents_neighboring_court_date_false_positive():
    text = (
        "公司股票将于2026年12月25日停牌一个交易日，并于2026年12月28日开市起复牌。"
        "法院于2026年12月21日裁定批准重整计划。"
    )
    rows = extract_candidates(text)
    pairs = {(x["event_date"], x["event_type"]) for x in rows}
    assert ("2026-12-25", "suspension") in pairs
    assert ("2026-12-28", "resumption") in pairs
    assert not any(day == "2026-12-21" for day, _ in pairs)


def test_rejects_impossible_calendar_dates():
    text = "公司股票将于2026年2月31日停牌。"
    assert extract_candidates(text) == []



def test_newline_is_a_sentence_boundary_for_event_matching():
    text = (
        "公司股票将于2026年12月25日停牌。"
        "\\n公司于2026年12月28日披露年度报告。"
    )
    rows = extract_candidates(text)
    assert {(x["event_date"], x["event_type"]) for x in rows} == {
        ("2026-12-25", "suspension")
    }


def test_evidence_quote_collapses_pdf_whitespace():
    text = "公司股票将于2026年12月25日\\n停牌，相关事项另行公告。"
    rows = extract_candidates(text)
    assert rows
    assert all("\\n" not in x["evidence_quote"] for x in rows)
    assert all("  " not in x["evidence_quote"] for x in rows)
