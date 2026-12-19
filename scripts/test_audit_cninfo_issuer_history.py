#!/usr/bin/env python3
"""Offline regression tests for issuer-level CNINFO pagination integrity."""
import unittest
from audit_cninfo_issuer_history import pagination_plan, normalize_record


class CNINFOIssuerHistoryTests(unittest.TestCase):
    def test_total_count_overrides_underreported_server_pages(self):
        plan = pagination_plan(total=95, reported_pages=2, page_size=30, max_pages=100)
        self.assertEqual(plan["expected_pages_from_total"], 4)
        self.assertEqual(plan["planned_pages"], 4)
        self.assertFalse(plan["cap_reached"])

    def test_safety_cap_is_explicit_truncation(self):
        plan = pagination_plan(total=3050, reported_pages=80, page_size=30, max_pages=20)
        self.assertEqual(plan["planned_pages"], 20)
        self.assertTrue(plan["cap_reached"])

    def test_zero_total_has_zero_expected_pages(self):
        plan = pagination_plan(total=0, reported_pages=0, page_size=30, max_pages=100)
        self.assertEqual(plan["planned_pages"], 0)

    def test_record_preserves_timestamp_and_pdf_date_mismatch(self):
        item = normalize_record({
            "announcementId": "abc", "announcementTitle": "测试公告",
            "announcementTime": 1388419200000,
            "adjunctUrl": "finalpage/2014-01-02/123456.PDF",
        })
        self.assertEqual(item["announcementId"], "abc")
        self.assertEqual(item["published_date"], "2013-12-30")
        self.assertFalse(item["pdf_date_matches_timestamp"])

    def test_missing_announcement_id_is_not_silently_promoted(self):
        item = normalize_record({"announcementTitle": "缺少ID", "announcementTime": None})
        self.assertIsNone(item["announcementId"])
        self.assertEqual(item["time_quality"], "MISSING")


if __name__ == "__main__":
    unittest.main()
