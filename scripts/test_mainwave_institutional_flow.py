#!/usr/bin/env python3
"""Focused point-in-time tests for institutional holdings and LHB pagination."""
from __future__ import annotations

import json
import unittest
from datetime import date
from unittest.mock import patch

from mainwave.institutional_flow import classify_lhb_reason, filter_freeholders_pit, filter_lhb_pit, query_institutional_and_capital_flow
from mainwave.trading_calendar import normalize_trade_calendar_rows, summarize_lhb_trading_session_windows


class InstitutionalFlowPITTests(unittest.TestCase):
    def test_quarterly_institutional_holding_changes_are_compared_only_after_disclosure(self):
        rows = [
            {"END_DATE": "2024-09-30", "NOTICE_DATE": "2024-10-01", "HOLDER_TYPE": "基金",
             "HOLDER_NAME": "基金A", "HOLD_RATIO": 4.0},
            {"END_DATE": "2024-09-30", "NOTICE_DATE": "2024-10-01", "HOLDER_TYPE": "保险",
             "HOLDER_NAME": "保险B", "HOLD_RATIO": 2.0},
            {"END_DATE": "2024-06-30", "NOTICE_DATE": "2024-08-20", "HOLDER_TYPE": "基金",
             "HOLDER_NAME": "基金A", "HOLD_RATIO": 2.5},
            {"END_DATE": "2024-06-30", "NOTICE_DATE": "2024-08-20", "HOLDER_TYPE": "社保基金",
             "HOLDER_NAME": "社保C", "HOLD_RATIO": 1.0},
        ]
        got = filter_freeholders_pit(rows, date(2024, 10, 2))
        self.assertEqual(got["institutional_hold_ratio_change_pct_points"], 2.5)
        self.assertEqual(got["newly_appeared_top10_institutional_holders"], ["保险B"])
        self.assertEqual(got["no_longer_top10_institutional_holders"], ["社保C"])
        self.assertEqual(got["increased_institutional_holders"][0]["name"], "基金A")
        self.assertEqual(got["increased_institutional_holders"][0]["hold_ratio_change_pct_points"], 1.5)



    def test_lhb_reason_text_is_classified_without_claiming_official_reason_code(self):
        got = classify_lhb_reason("日价格涨幅偏离值达到7%", "换手率达到20%")
        self.assertEqual(got["status"], "CLASSIFIED_FROM_PROVIDER_TEXT")
        self.assertIn("PRICE_INCREASE_DEVIATION", got["categories"])
        self.assertIn("TURNOVER_RATE_ABNORMAL", got["categories"])
        unknown = classify_lhb_reason("其他原因文本")
        self.assertEqual(unknown["status"], "UNCLASSIFIED_PROVIDER_TEXT")
        missing = classify_lhb_reason(None, None)
        self.assertEqual(missing["status"], "REASON_TEXT_MISSING")

    def test_lhb_records_and_distinct_trade_dates_are_not_called_events(self):
        rows = [
            {"TRADE_DATE": "2026-06-01", "EXPLAIN": "日价格涨幅偏离值达到7%"},
            {"TRADE_DATE": "2026-06-01", "EXPLAIN": "日换手率达到20%"},
        ]
        got = filter_lhb_pit(rows, date(2026, 6, 10))
        self.assertEqual(got["raw_provider_record_count_le_asof"], 2)
        self.assertEqual(got["distinct_lhb_trade_dates_le_asof"], 1)
        self.assertIsNone(got["independent_listing_event_count"])
        self.assertEqual(got["reason_category_raw_record_counts_last_180_calendar_days"]["PRICE_INCREASE_DEVIATION"], 1)
        self.assertEqual(got["reason_category_raw_record_counts_last_180_calendar_days"]["TURNOVER_RATE_ABNORMAL"], 1)

    def test_lhb_does_not_invent_daily_net_flow_from_multiple_rows_same_day(self):
        rows = [
            {"TRADE_DATE": "2026-06-01", "BILLBOARD_NET_AMT": 12.0},
            {"TRADE_DATE": "2026-06-01", "BILLBOARD_NET_AMT": -4.0},
            {"TRADE_DATE": "2026-06-02", "BILLBOARD_NET_AMT": 8.0},
        ]
        got = filter_lhb_pit(rows, date(2026, 6, 10))
        self.assertEqual(got["raw_provider_record_count_last_180_calendar_days"], 3)
        self.assertEqual(got["distinct_lhb_trade_dates_last_180_calendar_days"], 2)
        self.assertIsNone(got["independent_listing_event_count"])
        self.assertIsNone(got["positive_net_buy_days_last_180_calendar_days"])
        self.assertIsNone(got["daily_net_buy_amount_last_180_calendar_days"])
        self.assertEqual(got["daily_net_flow_aggregation_status"], "UNVERIFIED_ROW_GRAIN_NO_AGGREGATION")
        self.assertEqual(got["lookback_window_type"], "CALENDAR_DAYS_DIAGNOSTIC_ONLY")

    def test_lhb_t_day_is_quarantined_and_available_on_t_plus_1(self):
        rows = [
            {"TRADE_DATE": "2026-06-01", "BILLBOARD_NET_AMT": 12.0},
            {"TRADE_DATE": "2026-06-02", "BILLBOARD_NET_AMT": 30.0},
        ]

        # On T itself, after-close LHB publication is not assumed to be
        # available to an as-of-T decision.
        on_t = filter_lhb_pit(rows, date(2026, 6, 1))
        self.assertEqual(on_t["raw_provider_record_count_last_180_calendar_days"], 0)
        self.assertEqual(on_t["same_day_trade_date_blocked"], 1)
        self.assertEqual(on_t["future_trade_date_blocked"], 1)

        # On T+1, T's after-close publication is usable, while T+1 data
        # remains quarantined until its own next session.
        on_t_plus_1 = filter_lhb_pit(rows, date(2026, 6, 2))
        self.assertEqual(on_t_plus_1["raw_provider_record_count_last_180_calendar_days"], 1)
        self.assertEqual(on_t_plus_1["latest_trade_date"], "2026-06-01")
        self.assertEqual(on_t_plus_1["same_day_trade_date_blocked"], 1)


    def test_complete_zero_lhb_result_is_not_provider_unavailable(self):
        responses = [
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": []}}), {"status": 200}),
        ]
        calendar = {"calendar_window_status": "AVAILABLE", "status": "AVAILABLE",
                    "coverage_complete": True, "sessions_before_asof": []}
        with patch("mainwave.institutional_flow.http_request_cached", side_effect=responses), patch(
            "mainwave.institutional_flow.load_trade_calendar_window", return_value=calendar
        ):
            result = query_institutional_and_capital_flow("sh.600000", "2026-06-30")
        lhb = result["dragon_tiger_list_pit"]
        self.assertEqual(lhb["status"], "NO_RECORDS_OBSERVED")
        self.assertEqual(lhb["data_availability"], "COMPLETE_QUERY_ZERO_RECORDS")
        self.assertTrue(lhb["pagination_complete_for_180_trading_session_window"])
        self.assertTrue(lhb["no_lhb_record_is_not_negative_capital_evidence"])

    def test_verified_pit_holdings_are_available_despite_missing_optional_flow_feeds(self):
        responses = [
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": []}}), {"status": 200}),
        ]
        calendar = {"calendar_window_status": "AVAILABLE", "status": "AVAILABLE",
                    "coverage_complete": True, "sessions_before_asof": []}
        top10 = {"status": "AVAILABLE", "institutional_count": 0,
                 "institutional_hold_ratio_pct": 0.0}
        concentration = {"status": "AVAILABLE", "holder_total_num": 1000}
        with patch("mainwave.institutional_flow.http_request_cached", side_effect=responses), patch(
            "mainwave.institutional_flow.load_trade_calendar_window", return_value=calendar
        ), patch("mainwave.institutional_flow.filter_freeholders_pit", return_value=top10), patch(
            "mainwave.institutional_flow.filter_holdernum_pit", return_value=concentration
        ):
            result = query_institutional_and_capital_flow("sh.600000", "2026-06-30")
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["core_pit_evidence_status"], "AVAILABLE")
        self.assertIn("PIT_TOP10_FREEHOLDERS", result["core_pit_evidence_basis"])
        self.assertIn("PIT_SHAREHOLDER_CONCENTRATION", result["core_pit_evidence_basis"])
        self.assertEqual(result["lhb_query_completeness"], "COMPLETE")
        self.assertEqual(result["coverage_status"], "PARTIAL_OPTIONAL_FEEDS_UNAVAILABLE")
        self.assertIn("Level-2", result["coverage_note"])

    def test_lhb_fetches_multiple_pages_and_stops_after_180d_window(self):
        old_page = [{"TRADE_DATE": "2025-12-31", "BILLBOARD_NET_AMT": 5}]
        current_page = [
            {"TRADE_DATE": "2026-02-10", "BILLBOARD_NET_AMT": 100,
             "EXPLAIN": "机构专用", "BILLBOARD_BUY_AMT": 200, "BILLBOARD_SELL_AMT": 100}
            for _ in range(200)
        ]
        responses = [
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": current_page, "pages": 2}}), {"status": 200}),
            (json.dumps({"result": {"data": old_page, "pages": 2}}), {"status": 200}),
        ]
        with patch("mainwave.institutional_flow.http_request_cached", side_effect=responses) as mocked, patch(
            "mainwave.institutional_flow.load_trade_calendar_window",
            return_value={"calendar_window_status": "NOT_AVAILABLE", "status": "NOT_AVAILABLE"},
        ):
            result = query_institutional_and_capital_flow("sh.600000", "2026-06-30")
        lhb = result["dragon_tiger_list_pit"]
        self.assertEqual(lhb["pages_fetched"], 2)
        self.assertTrue(lhb["pagination_complete_for_180_calendar_day_window"])
        self.assertEqual(mocked.call_count, 4)
        self.assertIn("pageNumber=1", mocked.call_args_list[2].args[0])
        self.assertIn("pageNumber=2", mocked.call_args_list[3].args[0])
        self.assertEqual(lhb["lookback_window_type"], "CALENDAR_DAYS_DIAGNOSTIC_ONLY")
        self.assertEqual(lhb["lookback_days"], 180)
        self.assertEqual(lhb["raw_provider_record_count_last_180_calendar_days"], 200)
        self.assertIsNone(lhb["positive_net_buy_days_last_180_calendar_days"])
        self.assertIsNone(lhb["daily_net_buy_amount_last_180_calendar_days"])
        self.assertEqual(lhb["daily_net_flow_aggregation_status"], "UNVERIFIED_ROW_GRAIN_NO_AGGREGATION")
        self.assertEqual(result["status"], "PARTIAL")

    def test_incomplete_lhb_page_cap_withholds_trading_session_counts(self):
        page_rows = [
            {"TRADE_DATE": "2026-02-10", "BILLBOARD_NET_AMT": 1}
            for _ in range(200)
        ]
        page_response = (json.dumps({"result": {"data": page_rows, "pages": 40}}), {"status": 200})
        responses = [
            (json.dumps({"result": {"data": []}}), {"status": 200}),
            (json.dumps({"result": {"data": []}}), {"status": 200}),
        ] + [page_response for _ in range(30)]
        sessions = [
            (date(2025, 1, 1) + __import__("datetime").timedelta(days=i)).isoformat()
            for i in range(180)
        ]
        calendar = {
            "calendar_window_status": "AVAILABLE",
            "status": "AVAILABLE",
            "coverage_complete": True,
            "sessions_before_asof": sessions,
        }
        with patch("mainwave.institutional_flow.http_request_cached", side_effect=responses), patch(
            "mainwave.institutional_flow.load_trade_calendar_window", return_value=calendar
        ):
            result = query_institutional_and_capital_flow("sh.600000", "2026-06-30")
        lhb = result["dragon_tiger_list_pit"]
        self.assertTrue(lhb["page_cap_reached"])
        self.assertFalse(lhb["pagination_complete_for_180_trading_session_window"])
        self.assertEqual(lhb["trading_session_windows"]["status"], "NOT_AVAILABLE")
        self.assertEqual(
            lhb["trading_session_windows"]["reason"],
            "LHB_PAGINATION_INCOMPLETE_FOR_180_TRADING_SESSIONS",
        )

    def test_trade_calendar_requires_complete_calendar_date_coverage(self):
        from datetime import timedelta
        start = date(2024, 1, 1)
        rows = []
        for offset in range(5):
            day = start + timedelta(days=offset)
            rows.append({"calendar_date": day.isoformat(), "is_trading_day": 1 if day.weekday() < 5 else 0})
        complete = normalize_trade_calendar_rows(rows, "2024-01-01", "2024-01-05")
        self.assertEqual(complete["status"], "AVAILABLE")
        self.assertEqual(complete["trading_session_count"], 5)
        missing = normalize_trade_calendar_rows(rows[:-1], "2024-01-01", "2024-01-05")
        self.assertEqual(missing["status"], "PARTIAL")
        self.assertFalse(missing["coverage_complete"])
        duplicate = normalize_trade_calendar_rows(rows + [rows[0]], "2024-01-01", "2024-01-05")
        self.assertEqual(duplicate["duplicate_dates"], 1)
        self.assertEqual(duplicate["status"], "PARTIAL")

    def test_trading_session_windows_preserve_raw_lhb_row_grain(self):
        sessions = [(date(2024, 1, 1) + __import__("datetime").timedelta(days=i)).isoformat() for i in range(180)]
        rows = [
            {"trade_date": sessions[-1]},
            {"trade_date": sessions[-1]},
            {"trade_date": sessions[-2]},
        ]
        got = summarize_lhb_trading_session_windows(rows, sessions)
        self.assertEqual(got["status"], "AVAILABLE")
        self.assertEqual(got["raw_record_count_last_20_trading_sessions"], 3)
        self.assertEqual(got["raw_record_count_last_60_trading_sessions"], 3)
        self.assertEqual(got["raw_record_count_last_120_trading_sessions"], 3)
        self.assertEqual(got["raw_record_count_last_180_trading_sessions"], 3)
        self.assertEqual(got["window_start_20_trading_sessions"], sessions[-20])
        self.assertEqual(got["window_start_60_trading_sessions"], sessions[-60])
        self.assertEqual(got["window_start_120_trading_sessions"], sessions[-120])
        self.assertTrue(got["same_day_excluded"])

    def test_trading_session_window_blocks_insufficient_calendar_history(self):
        sessions = ["2024-01-02", "2024-01-03"]
        got = summarize_lhb_trading_session_windows([], sessions)
        self.assertIsNone(got["raw_record_count_last_20_trading_sessions"])
        self.assertIsNone(got["raw_record_count_last_60_trading_sessions"])
        self.assertIsNone(got["raw_record_count_last_120_trading_sessions"])
        self.assertEqual(got["window_status_20_trading_sessions"], "INSUFFICIENT_CALENDAR_HISTORY")
        self.assertEqual(got["window_status_60_trading_sessions"], "INSUFFICIENT_CALENDAR_HISTORY")
        self.assertEqual(got["window_status_180_trading_sessions"], "INSUFFICIENT_CALENDAR_HISTORY")


if __name__ == "__main__":
    unittest.main(verbosity=2)
