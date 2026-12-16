#!/usr/bin/env python3
"""PIT and row-grain tests for institutional research records."""
from __future__ import annotations

import json
import unittest
from datetime import date
from unittest.mock import patch

from mainwave.institutional_research import normalize_institutional_research_rows, query_institutional_research, summarize_institutional_research_sessions


class InstitutionalResearchPITTests(unittest.TestCase):
    def test_future_or_missing_publication_date_is_never_backfilled(self):
        rows = [
            {"RECEIVE_DATE": "2024-05-10", "NOTICE_DATE": "2024-05-13", "ORG_NAME": "基金甲"},
            {"RECEIVE_DATE": "2024-05-08", "NOTICE_DATE": "2024-05-15", "ORG_NAME": "保险乙"},
            {"RECEIVE_DATE": "2024-05-07", "ORG_NAME": "券商丙"},
        ]
        got = normalize_institutional_research_rows(rows, date(2024, 5, 14))
        self.assertEqual(got["pit_rows_accepted"], 1)
        self.assertEqual(got["future_notice_blocked"], 1)
        self.assertEqual(got["missing_notice_blocked"], 1)
        self.assertEqual(got["records"][0]["activity_date"], "2024-05-10")
        self.assertEqual(got["records"][0]["publish_date"], "2024-05-13")

    def test_many_institutions_are_not_misreported_as_many_activity_dates(self):
        rows = [
            {"RECEIVE_DATE": "2024-05-10", "NOTICE_DATE": "2024-05-13",
             "ORG_NAME": name, "CONTENT": "订单和产能情况"}
            for name in ("基金甲", "保险乙", "券商丙")
        ]
        got = normalize_institutional_research_rows(rows, date(2024, 5, 14))
        self.assertEqual(got["raw_rows_scanned"], 3)
        self.assertEqual(got["distinct_institution_count"], 3)
        self.assertEqual(got["distinct_activity_date_count"], 1)
        self.assertEqual(got["activity_grouping_confidence"], "PROVISIONAL_PROVIDER_ROW_GRAIN_NOT_YET_VERIFIED")

    def test_empty_but_complete_provider_response_is_zero_not_unavailable(self):
        body = json.dumps({"result": {"data": [], "pages": 0}})
        calendar = {"calendar_window_status": "AVAILABLE", "sessions_before_asof": [f"2024-04-{d:02d}" for d in range(1, 31)]}
        with patch("mainwave.institutional_research.http_request_cached", return_value=(body, {"status": 200})), patch(
            "mainwave.institutional_research.load_trade_calendar_window", return_value=calendar
        ):
            got = query_institutional_research("sh.600000", "2024-05-14")
        self.assertEqual(got["status"], "AVAILABLE")
        self.assertEqual(got["pit_rows_accepted"], 0)
        self.assertTrue(got["pagination_complete"])


    def test_trading_session_density_uses_unique_activity_dates_and_institutions(self):
        sessions = [f"2024-01-{d:02d}" for d in range(1, 22)]
        records = [
            {"activity_date": "2024-01-20", "institution_name": "基金甲"},
            {"activity_date": "2024-01-20", "institution_name": "保险乙"},
            {"activity_date": "2024-01-19", "institution_name": "基金甲"},
        ]
        got = summarize_institutional_research_sessions(records, sessions)
        self.assertEqual(got["status"], "AVAILABLE")
        self.assertEqual(got["last_20_sessions"]["distinct_activity_dates"], 2)
        self.assertEqual(got["last_20_sessions"]["distinct_institutions"], 2)
        self.assertEqual(got["last_20_sessions"]["provider_rows"], 3)
        self.assertIsNone(got["last_60_sessions"])

    def test_incomplete_page_cap_never_reports_complete_counts(self):
        rows = [{"NOTICE_DATE": "2024-05-13", "RECEIVE_DATE": "2024-05-10", "ORG_NAME": f"机构{i}"} for i in range(100)]
        body = json.dumps({"result": {"data": rows, "pages": 50}})
        calendar = {"calendar_window_status": "AVAILABLE", "sessions_before_asof": [f"2024-04-{d:02d}" for d in range(1, 31)]}
        with patch("mainwave.institutional_research.http_request_cached", return_value=(body, {"status": 200})), patch(
            "mainwave.institutional_research.load_trade_calendar_window", return_value=calendar
        ):
            got = query_institutional_research("600000", "2024-05-14", max_pages=2)
        self.assertEqual(got["status"], "PARTIAL")
        self.assertFalse(got["pagination_complete"])
        self.assertTrue(got["page_cap_reached"])
        self.assertEqual(got["trading_session_windows"]["status"], "NOT_AVAILABLE")
        self.assertEqual(got["trading_session_windows"]["reason"], "PROVIDER_PAGINATION_INCOMPLETE")

    def test_incomplete_exchange_calendar_withholds_density(self):
        body = json.dumps({"result": {"data": [
            {"NOTICE_DATE": "2024-05-13", "RECEIVE_DATE": "2024-05-10", "ORG_NAME": "基金甲"}
        ], "pages": 1}})
        calendar = {"calendar_window_status": "PARTIAL", "error": "missing_dates"}
        with patch("mainwave.institutional_research.http_request_cached", return_value=(body, {"status": 200})), patch(
            "mainwave.institutional_research.load_trade_calendar_window", return_value=calendar
        ):
            got = query_institutional_research("600000", "2024-05-14")
        self.assertEqual(got["status"], "AVAILABLE")
        self.assertEqual(got["trading_session_windows"]["status"], "NOT_AVAILABLE")
        self.assertEqual(got["trading_session_windows"]["reason"], "TRADING_CALENDAR_INCOMPLETE")


if __name__ == "__main__":
    unittest.main()
