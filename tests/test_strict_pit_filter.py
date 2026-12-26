from scripts.strict_pit_filter import strict_pit_eligible, strict_pit_filter


def test_unknown_publication_time_is_excluded_even_with_known_and_captured_at():
    row = {"data_class": "official_source_event", "source_public_at": "UNKNOWN",
           "known_at": "2026-12-25T10:00:00Z", "captured_at": "2026-12-25T10:00:00Z",
           "trade_date": "20261224", "pit_decision_at": "2026-12-26T10:00:00Z"}
    assert strict_pit_eligible(row) is False
    assert strict_pit_filter([row]) == []


def test_trade_date_known_at_and_captured_at_never_substitute_for_available_at():
    row = {"data_class": "market_observation", "trade_date": "20261224",
           "source": "official exchange endpoint", "source_payload_path": "raw.json",
           "source_payload_sha256": "a" * 64, "source_payload_hash_verified": True,
           "known_at": "2026-12-25T10:00:00Z", "captured_at": "2026-12-25T10:00:00Z",
           "pit_decision_at": "2026-12-26T10:00:00Z"}
    assert strict_pit_eligible(row) is False


def test_verified_official_timestamp_requires_document_field_hash_official_host_and_decision_time():
    ts = "2026-12-24T16:00:00+00:00"
    row = {"data_class": "official_source_event", "source_public_at": ts,
           "source_public_at_verified": True, "pit_decision_at": "2026-12-25T09:00:00+00:00",
           "source_publication_evidence": {"published_at": ts, "document_id": "doc-1",
             "source_field": "publishTime", "source_payload_sha256": "a" * 64,
             "source_payload_hash_verified": True, "publisher": "sse",
             "url": "https://www.sse.com.cn/data"}}
    assert strict_pit_eligible(row) is True


def test_official_event_published_after_decision_is_excluded():
    ts = "2026-12-25T16:00:00+00:00"
    row = {"data_class": "official_source_event", "source_public_at": ts,
           "source_public_at_verified": True, "pit_decision_at": "2026-12-25T09:00:00+00:00",
           "source_publication_evidence": {"published_at": ts, "document_id": "doc-1",
             "source_field": "publishTime", "source_payload_sha256": "a" * 64,
             "source_payload_hash_verified": True, "publisher": "sse",
             "url": "https://www.sse.com.cn/data"}}
    assert strict_pit_eligible(row) is False


def test_market_observation_uses_verified_lineage_and_available_at_not_official_publication_time():
    row = {"data_class": "market_observation", "trade_date": "20261224",
           "source": "SSE daily endpoint", "source_payload_path": "source-payloads/one.json",
           "source_payload_sha256": "a" * 64, "source_payload_hash_verified": True,
           "captured_at": "2026-12-24T08:00:00+00:00",
           "available_at": "2026-12-24T08:00:00+00:00",
           "known_at": "2026-12-24T08:00:00+00:00",
           "pit_decision_at": "2026-12-24T09:00:00+00:00",
           "source_public_at": None}
    assert strict_pit_eligible(row) is True


def test_market_observation_backfilled_after_decision_is_excluded():
    row = {"data_class": "market_observation", "trade_date": "20261224",
           "source": "SSE daily endpoint", "source_payload_path": "source-payloads/one.json",
           "source_payload_sha256": "a" * 64, "source_payload_hash_verified": True,
           "captured_at": "2026-12-25T08:00:00+00:00",
           "available_at": "2026-12-25T08:00:00+00:00",
           "known_at": "2026-12-25T08:00:00+00:00",
           "pit_decision_at": "2026-12-24T09:00:00+00:00"}
    assert strict_pit_eligible(row) is False


def test_derived_metric_requires_formula_input_snapshot_and_computation_availability():
    row = {"data_class": "derived_metric", "observation_date": "20261224",
           "formula_id": "market_breadth_v1", "formula_version": "1.0.0",
           "input_dataset_ids": ["daily_ohlcv", "limit_up_events"],
           "input_snapshot_path": "snapshots/20261224.json",
           "input_snapshot_sha256": "b" * 64, "input_snapshot_hash_verified": True,
           "computed_at": "2026-12-24T08:10:00+00:00",
           "available_at": "2026-12-24T08:10:00+00:00",
           "known_at": "2026-12-24T08:10:00+00:00",
           "pit_decision_at": "2026-12-24T09:00:00+00:00",
           "source_public_at": None}
    assert strict_pit_eligible(row) is True


def test_derived_metric_missing_input_hash_is_excluded():
    row = {"data_class": "derived_metric", "observation_date": "20261224",
           "formula_id": "market_breadth_v1", "formula_version": "1.0.0",
           "input_dataset_ids": ["daily_ohlcv"],
           "input_snapshot_path": "snapshots/20261224.json",
           "input_snapshot_sha256": "b" * 64,
           "computed_at": "2026-12-24T08:10:00+00:00",
           "available_at": "2026-12-24T08:10:00+00:00",
           "known_at": "2026-12-24T08:10:00+00:00",
           "pit_decision_at": "2026-12-24T09:00:00+00:00"}
    assert strict_pit_eligible(row) is False


def test_unknown_data_class_is_excluded():
    assert strict_pit_eligible({"pit_decision_at": "2026-12-25T00:00:00Z"}) is False


def test_known_at_timestamp_cannot_be_promoted_to_source_public_at():
    ts = "2026-12-25T10:00:00+00:00"
    row = {"data_class": "official_source_event", "source_public_at": ts,
           "source_public_at_verified": True, "known_at": ts, "captured_at": ts,
           "trade_date": "20261225", "pit_decision_at": "2026-12-26T00:00:00Z",
           "source_publication_evidence": {}}
    assert strict_pit_eligible(row) is False
