import json
from scripts.collect_historical_suspension_resumption import collect, enumerate_trading_dates, normalize_date


def test_normalize_date():
    assert normalize_date("2026-01-02") == "20260102"


def test_raw_normalized_manifest_and_unknown_pit(tmp_path):
    def provider(date):
        return [{"证券代码": "600000", "停牌时间": date, "停牌原因": "重大事项"}]
    result = collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)
    assert result["counts"]["successful_dates"] == 1
    assert result["source_public_at"] == "UNKNOWN"
    assert result["known_at"] == "UNKNOWN"
    assert (tmp_path / "raw_provider_rows.jsonl").exists()
    normalized = tmp_path / "normalized_candidates.jsonl"
    row = json.loads(normalized.read_text().splitlines()[0])
    assert row["event_date"] == "2026-01-02"
    assert row["event_date_basis"] == "停牌时间"
    assert row["observed_at"] == row["captured_at"]
    assert row["report_period"] is None
    assert result["raw_sha256"] and result["normalized_sha256"]


def test_normal_empty_payload_is_acquired_but_not_interpreted_as_zero_events(tmp_path):
    calls = []
    def empty(date):
        calls.append(date)
        return []
    first = collect(["20260102"], tmp_path, provider=empty)
    second = collect(["20260102"], tmp_path, provider=lambda **kw: (_ for _ in ()).throw(AssertionError("acquired empty response should checkpoint")))
    assert first["counts"]["empty_response_acquired"] == 1
    assert first["counts"]["empty_unverified"] == 0
    assert first["cumulative_counts"]["empty_response_acquired_dates"] == 1
    assert first["tasks"][0]["empty_semantics"].endswith("zero-event meaning is NOT verified")
    assert second["counts"]["skipped_completed"] == 1
    assert len(calls) == 1


def test_none_payload_remains_unverified_and_retries_next_run(tmp_path):
    calls = []
    def empty(date):
        calls.append(date)
        return None
    first = collect(["20260102"], tmp_path, provider=empty)
    second = collect(["20260102"], tmp_path, provider=empty)
    assert first["counts"]["empty_unverified"] == 1
    assert second["counts"]["empty_unverified"] == 1
    assert len(calls) == 2


def test_cross_run_resume_skips_successful_date_and_keeps_rows_idempotent(tmp_path):
    def provider(date):
        return [{"代码": "600000", "停牌时间": date}]
    first = collect(["20260102"], tmp_path, provider=provider)
    second = collect(["20260102"], tmp_path, provider=lambda **kw: (_ for _ in ()).throw(AssertionError("must skip")))
    assert second["counts"]["skipped_completed"] == 1
    assert second["cumulative_counts"]["successful_dates"] == 1
    assert second["cumulative_counts"]["raw_rows"] == 1
    assert second["cumulative_counts"]["normalized_rows"] == 1
    assert second["persisted_raw_rows"] == 1
    assert second["persisted_normalized_rows"] == 1
    assert len((tmp_path / "normalized_candidates.jsonl").read_text().splitlines()) == 1
    assert first["normalized_sha256"] == second["normalized_sha256"]


def test_failed_task_is_retryable(tmp_path):
    attempts = {"n": 0}
    def flaky(date):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise TimeoutError("simulated disconnect")
        return [{"证券代码": "600000"}]
    first = collect(["20260102"], tmp_path, provider=flaky, retries=1)
    second = collect(["20260102"], tmp_path, provider=flaky, retries=1)
    assert first["counts"]["failed"] == 1
    assert second["counts"]["successful_dates"] == 1


def test_partial_stop_then_resume_records_skips_and_is_idempotent(tmp_path):
    calls = []
    def provider(date):
        calls.append(date)
        return [{"证券代码": "600000", "停牌时间": date}]
    dates = ["20261223", "20230103"]
    first = collect(dates, tmp_path, provider=provider, max_tasks=1)
    assert first["processed_this_run"] == 1
    assert first["resumed"] is False
    assert len(calls) == 1

    second = collect(dates, tmp_path, provider=provider, resume=True)
    assert second["resumed"] is True
    assert second["skipped_completed_count"] == 1
    assert second["counts"]["skipped_completed"] == 1
    assert second["processed_this_run"] == 1
    assert len(calls) == 2
    assert len((tmp_path / "normalized_candidates.jsonl").read_text().splitlines()) == 2


def test_manifest_distinguishes_query_key_from_event_date(tmp_path):
    def provider(date):
        return [{"证券代码": "600000", "停牌时间": "2026-01-05"}]

    result = collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)
    assert result["query_semantics"].startswith("The Eastmoney DATETIME filter is a query key")
    assert result["query_event_date_relation"]["after_query"] == 1
    assert result["query_event_date_relation"]["same_as_query"] == 0


def test_event_date_is_never_inferred_from_query_date(tmp_path):
    def provider(date):
        return [{"证券代码": "600000", "停牌原因": "重大事项"}]
    collect(["20260102"], tmp_path, provider=provider)
    row = json.loads((tmp_path / "normalized_candidates.jsonl").read_text().splitlines()[0])
    assert row["query_date"] == "20260102"
    assert row["event_date"] == "UNKNOWN"
    assert row["event_date_basis"] is None


def test_deduplicates_identical_provider_rows_across_query_dates(tmp_path):
    def provider(date):
        return [{"代码": "600000", "停牌时间": "2026-01-02", "停牌原因": "重大事项"}]

    result = collect(["20260102", "20260103"], tmp_path, provider=provider)
    normalized = [
        json.loads(line)
        for line in (tmp_path / "normalized_candidates.jsonl").read_text().splitlines()
    ]
    raw = (tmp_path / "raw_provider_rows.jsonl").read_text().splitlines()

    assert len(raw) == 2
    assert len(normalized) == 1
    assert normalized[0]["query_dates"] == ["20260102", "20260103"]
    assert result["counts"]["duplicate_rows_suppressed"] == 1
    assert result["normalized_unique_row_count"] == 1
    assert result["persisted_normalized_rows"] == 1



def test_manifest_exposes_tiered_c2_c6_limitations_and_resume_state(tmp_path):
    def provider(date):
        return [{"证券代码": "600000", "停牌时间": date}]

    first = collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)
    assert first["acceptance_tier"] == "T2_CORPORATE_CONTEXT"
    assert first["coverage"]["complete"] is False
    assert first["coverage"]["limitations"]
    assert first["pagination"]["mode"] == "date_window"
    assert first["source"]["pagination_supported"] is True
    assert "provider_managed_page_loop" in first["source_endpoint_pagination"]
    assert first["pagination"]["resume_verified"] is False
    assert first["timestamp_limitations"]
    assert first["time_window"] == {"start": "20260102", "end": "20260102"}

    second = collect(["20260102"], tmp_path, provider=lambda **kw: (_ for _ in ()).throw(AssertionError("completed task should resume")), sleep_seconds=0)
    assert second["pagination"]["resumed"] is True
    assert second["pagination"]["resume_verified"] is True


def test_manifest_date_bounds_are_chronological_not_input_order(tmp_path):
    def provider(date):
        return [{"代码": "600000", "停牌时间": date}]
    result = collect(["20261223", "20100104", "20230103"], tmp_path, provider=provider)
    assert result["requested_start"] == "20100104"
    assert result["requested_end"] == "20261223"
    assert result["time_window"] == {"start": "20100104", "end": "20261223"}
    assert result["coverage_model"] == "provider_response_per_explicit_query_date"



def test_enumerates_every_provider_trading_date_in_closed_range():
    class Calendar:
        def to_dict(self, orient="records"):
            assert orient == "records"
            return [
                {"trade_date": "2019-12-31"},
                {"trade_date": "2020-01-02"},
                {"trade_date": "2020-01-03"},
                {"trade_date": "2020-01-06"},
                {"trade_date": "2020-01-07"},
            ]

    assert enumerate_trading_dates("20200102", "20200106", Calendar()) == [
        "20200102", "20200103", "20200106"
    ]


def test_calendar_enumerator_rejects_empty_or_reversed_range():
    class EmptyCalendar:
        def to_dict(self, orient="records"):
            return []

    import pytest
    with pytest.raises(ValueError, match="no dates"):
        enumerate_trading_dates("20200102", "20200106", EmptyCalendar())
    with pytest.raises(ValueError, match="start_date"):
        enumerate_trading_dates("20200106", "20200102", EmptyCalendar())



def test_empty_payloads_complete_requests_but_never_verify_event_coverage(tmp_path):
    from scripts.collect_historical_suspension_resumption import annotate_requested_range_coverage

    result = collect(
        ["20260102", "20260105"],
        tmp_path,
        provider=lambda date: [],
        sleep_seconds=0,
    )
    annotated = annotate_requested_range_coverage(
        result, ["20260102", "20260105"], "20260102", "20260105",
        "AkShare.calendar_trade_date_hist_sina",
    )

    assert annotated["coverage"]["request_execution_complete"] is True
    assert annotated["coverage"]["complete"] is False
    assert annotated["coverage"]["empty_response_acquired_dates"] == 2
    assert annotated["coverage"]["event_coverage_verified"] is False
    assert annotated["requested_range_requests_completed"] is True
    assert annotated["requested_range_coverage_verified"] is False
    assert annotated["full_history_coverage_verified"] is False
    assert any("zero events" in item for item in annotated["coverage"]["limitations"])


def test_partial_date_range_is_not_marked_request_complete(tmp_path):
    from scripts.collect_historical_suspension_resumption import annotate_requested_range_coverage

    dates = ["20260102", "20260105"]
    result = collect(
        dates, tmp_path,
        provider=lambda date: [{"证券代码": "600000", "停牌时间": date}],
        max_tasks=1,
        sleep_seconds=0,
    )
    annotated = annotate_requested_range_coverage(
        result, dates, "20260102", "20260105",
        "AkShare.calendar_trade_date_hist_sina",
    )

    assert annotated["coverage"]["request_execution_complete"] is False
    assert annotated["coverage"]["complete"] is False
    assert annotated["requested_range_requests_completed"] is False
    assert annotated["requested_range_coverage_verified"] is False
    assert annotated["coverage"]["event_coverage_verified"] is False


def test_raw_rows_are_idempotent_when_process_restarts_before_checkpoint(tmp_path):
    def provider(date):
        return [{"证券代码": "600000", "停牌时间": date, "停牌原因": "重大事项"}]

    collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)
    # Simulate termination after raw/normalized persistence but before the
    # checkpoint could be trusted: force the same date to be requested again.
    (tmp_path / "checkpoint.json").unlink()
    collect(["20260102"], tmp_path, provider=provider, sleep_seconds=0)

    raw_lines = (tmp_path / "raw_provider_rows.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 1
    assert json.loads(raw_lines[0])["query_date"] == "20260102"


def test_raw_jsonl_recovers_only_an_unterminated_torn_final_record(tmp_path):
    from scripts.collect_historical_suspension_resumption import load_raw_record_keys

    path = tmp_path / "raw_provider_rows.jsonl"
    valid = json.dumps({
        "query_date": "20260102",
        "source_record_sha256": "abc123",
    })
    path.write_text(valid + "\n" + '{"query_date":"20260105"', encoding="utf-8")

    assert load_raw_record_keys(path) == {("20260102", "abc123")}
    assert path.read_text(encoding="utf-8") == valid + "\n"


def test_range_coverage_counters_exclude_checkpoint_history_outside_range(tmp_path):
    from scripts.collect_historical_suspension_resumption import annotate_requested_range_coverage

    # A previous, unrelated date is an acquired empty response.
    collect(["20260102"], tmp_path, provider=lambda date: [], sleep_seconds=0)
    # The current range contains only a different date with a real candidate.
    result = collect(
        ["20260105"], tmp_path,
        provider=lambda date: [{"证券代码": "600000", "停牌时间": date}],
        sleep_seconds=0,
    )
    annotated = annotate_requested_range_coverage(
        result, ["20260105"], "20260105", "20260105", "test-calendar"
    )

    assert annotated["coverage"]["date_requests_completed"] == 1
    assert annotated["coverage"]["empty_response_acquired_dates"] == 0
    assert annotated["coverage"]["request_execution_complete"] is True
    assert annotated["coverage"]["event_coverage_verified"] is False


def test_raw_jsonl_terminates_complete_unterminated_record_before_future_append(tmp_path):
    from scripts.collect_historical_suspension_resumption import load_raw_record_keys

    path = tmp_path / "raw_provider_rows.jsonl"
    record = json.dumps({"query_date": "20260102", "source_record_sha256": "abc123"})
    path.write_text(record, encoding="utf-8")

    assert load_raw_record_keys(path) == {("20260102", "abc123")}
    assert path.read_text(encoding="utf-8") == record + "\n"



def test_calendar_empty_event_window_is_never_coverage_complete(tmp_path):
    from scripts.collect_historical_suspension_resumption import annotate_requested_range_coverage

    dates = ["20260102", "20260105"]
    result = collect(
        dates,
        tmp_path,
        provider=lambda date: [],
        sleep_seconds=0,
    )
    checked = annotate_requested_range_coverage(
        result, dates, "20260102", "20260105", "test-trading-calendar"
    )

    assert checked["coverage"]["calendar_dates_enumerated"] == 2
    assert checked["coverage"]["date_requests_completed"] == 2
    assert checked["coverage"]["request_execution_complete"] is True
    assert checked["requested_range_requests_completed"] is True
    assert checked["coverage"]["empty_response_acquired_dates"] == 2
    assert checked["coverage"]["complete"] is False
    assert checked["coverage"]["event_coverage_verified"] is False
    assert checked["requested_range_coverage_verified"] is False
    assert checked["full_history_coverage_verified"] is False


def test_calendar_mixed_event_and_empty_window_is_never_coverage_complete(tmp_path):
    from scripts.collect_historical_suspension_resumption import annotate_requested_range_coverage

    dates = ["20260102", "20260105"]
    def provider(date):
        if date == "20260102":
            return [{"证券代码": "600000", "停牌时间": date}]
        return []

    result = collect(dates, tmp_path, provider=provider, sleep_seconds=0)
    checked = annotate_requested_range_coverage(
        result, dates, "20260102", "20260105", "test-trading-calendar"
    )

    assert checked["coverage"]["calendar_dates_enumerated"] == 2
    assert checked["coverage"]["date_requests_completed"] == 2
    assert checked["coverage"]["request_execution_complete"] is True
    assert checked["coverage"]["empty_response_acquired_dates"] == 1
    assert checked["counts"]["successful_dates"] == 1
    assert checked["coverage"]["complete"] is False
    assert checked["coverage"]["event_coverage_verified"] is False
    assert checked["requested_range_coverage_verified"] is False
    assert checked["full_history_coverage_verified"] is False
