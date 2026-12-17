import csv
import tempfile
import unittest
from pathlib import Path

from scripts.build_cninfo_pit_event_queue import build_queue, exchange_for_code, load_calendar


class TestCNINFOPITEventQueue(unittest.TestCase):
    def _write_calendar(self, path, days=("2024-04-03", "2024-04-04", "2024-04-05", "2024-04-06", "2024-04-07", "2024-04-08", "2024-04-09")):
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["exchange", "calendar_date", "is_trading_day", "source", "source_url"])
            w.writeheader()
            for exchange in ("SSE", "SZSE"):
                for day in days:
                    flag = "1" if day in {"2024-04-03", "2024-04-08", "2024-04-09"} else "0"
                    w.writerow({"exchange": exchange, "calendar_date": day, "is_trading_day": flag,
                                "source": "test fixture", "source_url": "https://example.invalid/calendar"})

    def test_exchange_mapping_and_unknown_market_fail_closed(self):
        self.assertEqual(exchange_for_code("600000"), "SSE")
        self.assertEqual(exchange_for_code("300001"), "SZSE")
        with self.assertRaises(ValueError):
            exchange_for_code("830001")

    def test_batch_maps_using_complete_calendar_and_preserves_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            annotations, calendar, output = root / "annotations.csv", root / "calendar.csv", root / "out.csv"
            with annotations.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["code", "published_shanghai", "time_quality", "title"])
                w.writeheader()
                w.writerow({"code": "600000", "published_shanghai": "2024-04-04T00:00:00+08:00",
                            "time_quality": "DATE_ONLY", "title": "holiday"})
                w.writerow({"code": "300001", "published_shanghai": "2024-04-08T10:00:00+08:00",
                            "time_quality": "CLOCK_TIME_UNVERIFIED", "title": "unverified"})
                w.writerow({"code": "830001", "published_shanghai": "2024-04-08",
                            "time_quality": "DATE_ONLY", "title": "unsupported"})
            self._write_calendar(calendar)
            summary = build_queue(annotations, calendar, output)
            self.assertEqual((summary["mapped"], summary["blocked"]), (2, 1))
            with output.open(newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["earliest_eligible_session"], "2024-04-08")
            self.assertEqual(rows[0]["pit_calendar_source"], "test fixture")
            self.assertEqual(rows[0]["pit_calendar_source_url"], "https://example.invalid/calendar")
            self.assertEqual(rows[1]["earliest_eligible_session"], "2024-04-09")
            self.assertEqual(rows[2]["pit_mapping_status"], "BLOCKED")
            self.assertFalse(summary["same_day_eligibility"])

    def test_calendar_gap_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calendar.csv"
            self._write_calendar(path, days=("2024-04-03", "2024-04-05", "2024-04-08"))
            with self.assertRaisesRegex(ValueError, "incomplete SSE calendar"):
                load_calendar(path)

    def test_duplicate_date_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calendar.csv"
            self._write_calendar(path)
            with path.open("a", newline="", encoding="utf-8") as f:
                f.write("SSE,2024-04-08,1,test fixture,https://example.invalid/calendar\n")
            with self.assertRaisesRegex(ValueError, "duplicate calendar date"):
                load_calendar(path)

    def test_calendar_requires_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calendar.csv"
            path.write_text("exchange,calendar_date,is_trading_day,source,source_url\nSSE,2024-04-08,1,,\nSZSE,2024-04-08,1,x,y\n")
            with self.assertRaisesRegex(ValueError, "provenance"):
                load_calendar(path)

    def test_calendar_rejects_non_absolute_source_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calendar.csv"
            path.write_text("exchange,calendar_date,is_trading_day,source,source_url\\nSSE,2024-04-08,1,x,https://\\nSZSE,2024-04-08,1,x,https://\\n")
            with self.assertRaisesRegex(ValueError, "absolute HTTP(S)"):
                load_calendar(path)


if __name__ == "__main__":
    unittest.main()
