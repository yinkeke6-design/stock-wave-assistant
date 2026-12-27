import json
from scripts.link_cninfo_suspension_events import classify_title, link_evidence, normalize_code


def test_classifies_only_candidate_titles():
    assert "suspension_announcement_candidate" in classify_title("关于公司股票停牌的公告")
    assert "resumption_announcement_candidate" in classify_title("关于复牌暨风险提示的公告")
    assert classify_title("年度报告摘要") == []


def test_security_code_parser_rejects_arbitrary_digit_strings():
    assert normalize_code("600000") == "600000"
    assert normalize_code("600000.SH") == "600000"
    assert normalize_code("SZ000001") == "000001"
    assert normalize_code("1.234") is None
    assert normalize_code("公司600000公告") is None


def test_exact_code_is_issuer_context_not_event_match(tmp_path):
    ak = tmp_path / "ak.jsonl"
    ak.write_text(json.dumps({
        "query_date": "20260102", "event_date": "2026-01-05",
        "source_record": {"证券代码": "600000", "停牌原因": "重大事项"},
        "row_sha256": "abc", "query_dates": ["20260102"]
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    cn = tmp_path / "cn.json"
    cn.write_text(json.dumps({"coverage_complete": False, "records": [{
        "announcementId": "id-1", "secCode": "600000", "title": "关于公司股票停牌的公告",
        "publish_time_raw": "2026-01-02 10:00:00", "captured_at": "2026-01-03T00:00:00Z",
        "pdf_path": "pdf/a.pdf", "sha256": "pdfhash"
    }]}), encoding="utf-8")
    result = link_evidence(ak, cn, tmp_path / "out")
    row = json.loads((tmp_path / "out/cninfo_issuer_related_event_evidence.jsonl").read_text().splitlines()[0])
    assert result["issuer_context_only"] == 1
    assert row["link_status"] == "issuer_code_related_context_only_not_event_match"
    assert row["event_date"] == "UNKNOWN"
    assert row["akshare_candidate_event_dates"] == ["2026-01-05"]
    assert row["first_public_at"] is None and row["known_at"] is None
    assert row["publish_time_raw"] == "2026-01-02 10:00:00"
    assert row["pdf_sha256"] == "pdfhash"
    assert result["strict_pit_ready"] is False
    assert result["coverage_complete"] is False


def test_no_fuzzy_code_link_and_no_title_false_positive(tmp_path):
    ak = tmp_path / "ak.jsonl"
    ak.write_text(json.dumps({"source_record": {"证券代码": "600000"}}) + "\n", encoding="utf-8")
    cn = tmp_path / "cn.json"
    cn.write_text(json.dumps({"records": [
        {"announcementId": "x", "secCode": "600001", "title": "关于公司股票复牌的公告"},
        {"announcementId": "y", "secCode": "600000", "title": "年度报告摘要"}
    ]}), encoding="utf-8")
    result = link_evidence(ak, cn, tmp_path / "out")
    rows = [json.loads(x) for x in (tmp_path / "out/cninfo_issuer_related_event_evidence.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["link_status"] == "issuer_code_only_no_akshare_candidate"
    assert result["issuer_context_only"] == 0
