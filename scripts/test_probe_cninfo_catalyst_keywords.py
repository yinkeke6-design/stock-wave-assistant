#!/usr/bin/env python3
"""Offline regression tests for bounded CNINFO pagination semantics."""
import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).with_name("probe_cninfo_catalyst_keywords.py")
spec = importlib.util.spec_from_file_location("cninfo_probe", MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class PaginationTests(unittest.TestCase):
    def test_empty_result_is_one_page(self):
        total, planned, uncapped, server_pages = mod.pagination_plan({"totalAnnouncement": 0, "totalpages": 0})
        self.assertEqual((total, planned, uncapped, server_pages), (0, 1, True, 1))
        self.assertTrue(mod.pagination_complete(total, server_pages, 1, 0, uncapped))

    def test_single_page(self):
        total, planned, uncapped, pages = mod.pagination_plan({"totalAnnouncement": 12, "totalpages": 1})
        self.assertEqual((total, planned, uncapped, pages), (12, 1, True, 1))
        self.assertTrue(mod.pagination_complete(total, pages, 1, 12, uncapped))

    def test_multiple_pages(self):
        total, planned, uncapped, pages = mod.pagination_plan({"totalAnnouncement": 75, "totalpages": 3})
        self.assertEqual((total, planned, uncapped, pages), (75, 3, True, 3))
        self.assertTrue(mod.pagination_complete(total, pages, 3, 75, uncapped))

    def test_page_cap_marks_incomplete(self):
        total, planned, uncapped, pages = mod.pagination_plan({"totalAnnouncement": 832, "totalpages": 28}, max_pages=10)
        self.assertEqual((planned, uncapped, pages), (10, False, 28))
        self.assertFalse(mod.pagination_complete(total, pages, 10, 300, uncapped))

    def test_missing_rows_marks_incomplete(self):
        self.assertFalse(mod.pagination_complete(75, 3, 3, 74, True))

    def test_missing_page_marks_incomplete(self):
        self.assertFalse(mod.pagination_complete(75, 3, 2, 60, True))

    def test_server_underreports_pages_vs_total_rows(self):
        total, planned, uncapped, expected = mod.pagination_plan({"totalAnnouncement": 832, "totalpages": 27})
        self.assertEqual((total, planned, uncapped, expected), (832, 28, True, 28))
        self.assertTrue(mod.pagination_complete(total, expected, 28, 832, uncapped))

    def test_total_pages_fallback(self):
        total, planned, uncapped, pages = mod.pagination_plan({"totalRecordNum": 61}, max_pages=10)
        self.assertEqual(total, 61)
        self.assertEqual(pages, 3)
        self.assertTrue(uncapped)

if __name__ == "__main__":
    unittest.main(verbosity=2)
