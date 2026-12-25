from scripts.strict_pit_filter import strict_pit_eligible, strict_pit_filter

def test_unknown_publication_time_is_excluded_even_with_known_and_captured_at():
    row = {"source_public_at": "UNKNOWN", "known_at": "2026-12-25T10:00:00Z",
           "captured_at": "2026-12-25T10:00:00Z", "trade_date": "20261224"}
    assert strict_pit_eligible(row) is False
    assert strict_pit_filter([row]) == []

def test_trade_date_known_at_and_captured_at_never_substitute_for_publication_time():
    row = {"trade_date": "20261224", "known_at": "2026-12-25T10:00:00Z",
           "captured_at": "2026-12-25T10:00:00Z", "source_public_at": None}
    assert strict_pit_eligible(row) is False

def test_verified_official_timestamp_requires_document_field_hash_and_official_host():
    ts = "2026-12-24T16:00:00+00:00"
    row = {"source_public_at": ts, "source_public_at_verified": True,
           "source_publication_evidence": {"published_at": ts, "document_id": "doc-1",
             "source_field": "publishTime", "source_payload_sha256": "a" * 64,
             "source_payload_hash_verified": True, "publisher": "sse",
             "url": "https://www.sse.com.cn/data"}}
    assert strict_pit_eligible(row) is True

def test_verified_flag_without_hash_verification_is_rejected():
    ts = "2026-12-24T16:00:00+00:00"
    row = {"source_public_at": ts, "source_public_at_verified": True,
           "source_publication_evidence": {"published_at": ts, "document_id": "doc-1",
             "source_field": "publishTime", "source_payload_sha256": "a" * 64,
             "publisher": "sse", "url": "https://www.sse.com.cn/data"}}
    assert strict_pit_eligible(row) is False

\ndef test_known_at_timestamp_cannot_be_promoted_to_source_public_at():
    ts = "2026-12-25T10:00:00+00:00"
    row = {"source_public_at": ts, "source_public_at_verified": True,
           "known_at": ts, "captured_at": ts, "trade_date": "20261225",
           "source_publication_evidence": {}}
    assert strict_pit_eligible(row) is False
