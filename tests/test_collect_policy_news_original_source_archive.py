from pathlib import Path
import io
import pytest
from scripts.collect_policy_news_original_source_archive import (
    collect, parse_feed, parse_official_source, validate_url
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


def test_identical_feed_snapshot_is_idempotent_across_runs(tmp_path):
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    def opener(request, timeout):
        return Response(RSS)
    first = collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=opener)
    second = collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=opener)
    rows = (tmp_path / "policy_feed_items.jsonl").read_text(encoding="utf-8").splitlines()
    checkpoint = __import__("json").loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert first["counts"]["items"] == 1
    assert second["counts"]["unchanged"] == 1
    assert len(rows) == 1
    assert len(checkpoint["snapshots"]) == 1


def test_changed_feed_payload_is_archived_as_a_new_snapshot(tmp_path):
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    changed = RSS.replace(b"Policy A", b"Policy B")
    payloads = iter([RSS, changed])
    def opener(request, timeout):
        return Response(next(payloads))
    collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=opener)
    second = collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=opener)
    rows = [__import__("json").loads(x) for x in (tmp_path / "policy_feed_items.jsonl").read_text(encoding="utf-8").splitlines()]
    assert second["counts"]["feeds_acquired"] == 1
    assert len(rows) == 2
    assert {x["source_item"]["title"] for x in rows} == {"Policy A", "Policy B"}


def test_failed_feed_is_not_checkpointed_and_can_retry(tmp_path):
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    def fail(request, timeout):
        raise OSError("temporary feed outage")
    failed = collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=fail)
    checkpoint = __import__("json").loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert failed["counts"]["failed"] == 1
    assert checkpoint["snapshots"] == []
    def succeed(request, timeout):
        return Response(RSS)
    recovered = collect(["https://www.gov.cn/rss.xml"], tmp_path, opener=succeed)
    assert recovered["counts"]["feeds_acquired"] == 1
    assert recovered["counts"]["failed"] == 0


def test_parse_official_html_index_preserves_official_links_and_source_time():
    html = b"""<!doctype html><html><body>
    <a href="/zhengce/2026-12/29/content_7000001.htm">
      <span>2026-12-29</span> State Council policy notice
    </a>
    <a href="https://example.com/not-official">Ignore external link</a>
    </body></html>"""
    rows = parse_official_source(html, "https://www.gov.cn/zhengce/zuixin/")
    assert len(rows) == 1
    assert rows[0]["link"] == "https://www.gov.cn/zhengce/2026-12/29/content_7000001.htm"
    assert "State Council policy notice" in rows[0]["title"]


def test_collect_archives_official_html_as_html(tmp_path):
    html = b"""<!doctype html><html><body>
    <a href="/notice/1.htm">Policy notice</a>
    </body></html>"""
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    def opener(request, timeout):
        return Response(html)
    result = collect(["https://www.gov.cn/zhengce/zuixin/"], tmp_path, opener=opener)
    assert result["counts"]["feeds_acquired"] == 1
    assert result["counts"]["items"] == 1
    raw_file = tmp_path / result["sources"][0]["raw_file"]
    assert raw_file.suffix == ".html"
    assert raw_file.read_bytes() == html


def test_parse_official_policy_json_index_preserves_publication_time():
    payload = b"""[
      {"TITLE":"Official policy notice","URL":"/zhengce/2026-12/29/content_7000002.htm","DOCRELPUBTIME":"2026-12-29 09:30:00","DOCID":"7000002"}
    ]"""
    rows = parse_official_source(payload, "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json")
    assert len(rows) == 1
    assert rows[0]["title"] == "Official policy notice"
    assert rows[0]["link"] == "https://www.gov.cn/zhengce/2026-12/29/content_7000002.htm"
    assert rows[0]["guid"] == "7000002"
    assert rows[0]["source_published_at"] == "2026-12-29 09:30:00"


def test_collect_archives_original_notice_page_with_checkpoint(tmp_path):
    index_url = "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"
    index = b"""[{"TITLE":"Policy notice","URL":"/zhengce/2026-12/content_7000003.htm","DOCRELPUBTIME":"2026-12-29"}]"""
    article = b"<!doctype html><html><body><h1>Policy notice original text</h1></body></html>"
    payloads = iter([index, article])
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    def opener(request, timeout):
        return Response(next(payloads))
    result = collect([index_url], tmp_path, opener=opener, archive_articles=True, max_articles=1)
    checkpoint = __import__("json").loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert result["counts"]["article_pages_archived"] == 1
    assert len(checkpoint["articles"]) == 1
    article_record = checkpoint["articles"][0]
    archived = tmp_path / article_record["raw_file"]
    assert archived.read_bytes() == article
    index_rows = (tmp_path / "policy_original_articles.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(index_rows) == 1
    assert __import__("json").loads(index_rows[0])["status"] == "acquired"


def test_checkpoint_pause_hook_runs_after_snapshot_commit(monkeypatch, tmp_path):
    import scripts.collect_policy_news_original_source_archive as module

    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))

    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()

    result = collect(
        ["https://www.gov.cn/rss.xml"], tmp_path,
        opener=lambda request, timeout: Response(RSS),
    )
    checkpoint = __import__("json").loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert result["counts"]["feeds_acquired"] == 1
    assert checkpoint["snapshots"]
    assert pauses
