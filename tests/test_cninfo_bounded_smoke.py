from scripts.cninfo_bounded_smoke import CANDIDATE_TERMS, is_candidate_title


def test_candidate_terms_require_event_relevant_title():
    assert "停牌" in CANDIDATE_TERMS
    assert "复牌" in CANDIDATE_TERMS
    assert is_candidate_title("关于公司股票停牌的公告")
    assert is_candidate_title("关于股票复牌的提示性公告")
    assert not is_candidate_title("投资者关系活动记录表")


def test_no_unrelated_announcement_substitution():
    # The live smoke fails closed when no event-relevant title is found.
    assert not is_candidate_title("2026年12月24日投资者关系活动记录表")
