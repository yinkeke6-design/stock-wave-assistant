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


def test_cninfo_fetch_retries_transient_504_then_succeeds(monkeypatch):
    import io
    from urllib.error import HTTPError
    import scripts.cninfo_bounded_smoke as smoke

    calls = {"count": 0}
    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return b"ok"

    def flaky_urlopen(request, timeout):
        calls["count"] += 1
        if calls["count"] == 1:
            raise HTTPError(request.full_url, 504, "Gateway Time-out", {}, io.BytesIO(b""))
        return Response()

    monkeypatch.setattr(smoke, "urlopen", flaky_urlopen)
    assert smoke.fetch("https://example.test/cninfo", retries=3, sleep_seconds=0) == b"ok"
    assert calls["count"] == 2


def test_cninfo_fetch_stops_after_bounded_transient_504_retries(monkeypatch):
    import io
    from urllib.error import HTTPError
    import pytest
    import scripts.cninfo_bounded_smoke as smoke

    calls = {"count": 0}
    def unavailable_urlopen(request, timeout):
        calls["count"] += 1
        raise HTTPError(request.full_url, 504, "Gateway Time-out", {}, io.BytesIO(b""))

    monkeypatch.setattr(smoke, "urlopen", unavailable_urlopen)
    with pytest.raises(HTTPError) as error:
        smoke.fetch("https://example.test/cninfo", retries=3, sleep_seconds=0)
    assert error.value.code == 504
    assert calls["count"] == 3
