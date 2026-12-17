import csv
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from scripts.export_cninfo_pit_calendar import export_calendar


class TestExportCNINFOPITCalendar(unittest.TestCase):
    def test_exports_full_daily_rows_and_discloses_shared_proxy(self):
        def fake_query(start, end):
            return {"status": "AVAILABLE", "coverage_complete": True,
                    "trading_sessions": ["2024-04-03", "2024-04-08", "2024-04-09"]}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "calendar.csv"
            summary = export_calendar("2024-04-03", "2024-04-09", out,
                                      "https://example.invalid/baostock-docs", fake_query)
            self.assertFalse(summary["exchange_specific_official_calendar"])
            self.assertEqual(summary["rows_written"], 14)
            with out.open(newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 14)
            self.assertEqual(rows[0]["is_trading_day"], "1")
            self.assertEqual(rows[6]["is_trading_day"], "0")
            self.assertIn("NOT exchange-specific", rows[0]["source"])

    def test_incomplete_vendor_calendar_is_rejected(self):
        def fake_query(start, end):
            return {"status": "PARTIAL", "coverage_complete": False, "trading_sessions": []}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "unavailable or incomplete"):
                export_calendar("2024-04-03", "2024-04-09", Path(tmp) / "calendar.csv",
                                "https://example.invalid/docs", fake_query)

    def test_source_url_is_required_and_end_must_follow_start(self):
        with self.assertRaisesRegex(ValueError, "source_url"):
            export_calendar("2024-04-03", "2024-04-09", "/tmp/no.csv", "", lambda *_: {})
        with self.assertRaisesRegex(ValueError, "end_date precedes"):
            export_calendar("2024-04-09", "2024-04-03", "/tmp/no.csv",
                            "https://example.invalid/docs", lambda *_: {})


if __name__ == "__main__":
    unittest.main()
