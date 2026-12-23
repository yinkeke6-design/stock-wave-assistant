from pathlib import Path
import io
import pytest
from scripts.collect_policy_news_original_source_archive import (
    collect, parse_feed, validate_url
)

RSS = b"""<?xml version='1.0'?><rss><channel><item><title>Policy A</title><link>https://www.gov.cn/a</link><pubDate>Tue, 22 Dec 2026 08:00:00 GMT</pubDate></item></channel></rss>"""


def test_official_domain_allowlist():
    validate_url("https://www.gov.cn/rss.xml")
    with pytest.raises(ValueError):
        validate_url("https://example.com/rss.xml")
    with pytest.raises(ValueError):
        validate_url("http://www.gov.cn/rss.xml")


def test_parse_preserves_source_publication_time():
    rows = parse_feed(RSS)
    assert rows[0]["title"] == "Policy A"
    assert rows[0]["source_published_at"] == "Tue, 22 Dec 2026 08:00:00 GMT"


def test_collect_archives_raw_and_parsed(tmp_path):
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    def opener(request, timeout):
        assert request.full_url == "https://www.gov.cn/rss.xml"
        return Response(RSS)
    result = collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=opener)
    assert result["counts"]["feeds_acquired"] == 1
    assert result["counts"]["items"] == 1
    assert (tmp_path / result["sources"][0]["raw_file"]).read_bytes() == RSS
    assert result["strict_pit_ready"] is False
