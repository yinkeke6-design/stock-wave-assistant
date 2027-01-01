import datetime as dt
import gzip
import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_pit_linkage import build, normalized_events, parse_publication


class PitLinkageTests(unittest.TestCase):
    def test_date_only_publication_stays_date_only_and_system_known_at_is_capture(self):
        snapshot = {
            "snapshot_id": "snap-1",
            "captured_at_utc": "2026-12-10T07:00:00+00:00",
            "sources": {"policy": {"payload": {"items": [{
                "title": "新能源产业政策", "date": "2026-12-10",
                "url": "https://www.gov.cn/policy", "tags": ["新能源"],
            }]}}},
        }
        events, _ = normalized_events(snapshot, "one.json.gz")
        event = events[0]
        self.assertEqual(event["time_precision"], "DATE_ONLY")
        self.assertEqual(event["data_status"], "PARTIAL")
        self.assertEqual(event["known_at"], snapshot["captured_at_utc"])
        self.assertEqual(event["entities"][0]["entity_type"], "INDUSTRY")
        self.assertIn("not a verified company exposure", event["entities"][0]["entity_role"])

    def test_unknown_or_future_publication_is_not_treated_as_known_history(self):
        for published_at in ("", "2026-12-11T09:00:00+08:00"):
            snapshot = {
                "snapshot_id": "snap-2",
                "captured_at_utc": "2026-12-10T07:00:00+00:00",
                "sources": {"announcements": {"payload": {"items": [{
                    "title": "合同公告", "publishedAt": published_at, "code": "600001",
                    "url": "https://data.eastmoney.com/notices/detail/600001/1.html",
                    "sourceId": "eastmoney_announcement",
                }]}}},
            }
            events, _ = normalized_events(snapshot, "two.json.gz")
            self.assertEqual(events[0]["data_status"], "TIME_UNCERTAIN")
            self.assertEqual(events[0]["known_at"], snapshot["captured_at_utc"])
            if not published_at:
                self.assertIsNone(events[0]["first_public_at"])

    def test_timezone_aware_publication_and_date_only_parse_without_guessing_intraday_time(self):
        self.assertEqual(parse_publication("2026-12-10")[1], "DATE_ONLY")
        self.assertEqual(parse_publication("2026-12-10T09:30:00+08:00")[1], "SECOND")
        self.assertEqual(parse_publication("2026-12-10 09:30")[1], "UNKNOWN")

    def test_build_reads_archives_and_reports_uncovered_domains_and_registry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_dir = Path(temp_dir)
            registry_path = archive_dir / "registry.json"
            registry_path.write_text(json.dumps({
                "six_dimension_coverage": {"fundamentals": {"status": "NOT_COVERED"}}
            }), encoding="utf-8")
            path = archive_dir / "market-news-1.json.gz"
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                json.dump({
                    "snapshot_id": "snap-3",
                    "captured_at_utc": dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc).isoformat(),
                    "sources": {"announcements": {"payload": {"items": [{
                        "title": "订单公告", "publishedAt": "2026-12-09T10:00:00+08:00",
                        "code": "600001", "url": "https://data.eastmoney.com/notices/1",
                        "sourceId": "cninfo_irm",
                    }]}}},
                }, handle)
            result = build(archive_dir, registry_path)
        self.assertEqual(result["coverage"]["event_observations"], 1)
        self.assertEqual(result["coverage"]["company_codes_explicitly_linked"], 1)
        self.assertEqual(result["coverage"]["financial_pit_data"], "NOT_COVERED")
        self.assertEqual(result["six_dimension_coverage"]["fundamentals"]["status"], "NOT_COVERED")
        self.assertEqual(result["events"][0]["data_status"], "AVAILABLE")

    def test_news_adapter_timestamps_remain_uncertain_and_keywords_only_suggest_industry(self):
        snapshot = {
            "snapshot_id": "snap-4",
            "captured_at_utc": "2026-12-10T07:00:00+00:00",
            "sources": {"news": {"payload": {"items": [{
                "title": "人工智能芯片产业扩产", "publishedAt": "2026-12-10T09:30:00+08:00",
                "sourceId": "eastmoney", "url": "https://finance.eastmoney.com/a/202612101234567890.html",
            }]}}},
        }
        events, _ = normalized_events(snapshot, "news.json.gz")
        event = events[0]
        self.assertEqual(event["data_status"], "TIME_UNCERTAIN")
        self.assertEqual(event["known_at"], snapshot["captured_at_utc"])
        self.assertTrue(any(entity["entity_id"] == "人工智能" and entity["confidence_band"] == "LOW"
                            for entity in event["entities"]))

    def test_build_fails_when_archive_input_is_missing_or_empty(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            empty = Path(temp_dir)
            with self.assertRaises(RuntimeError):
                build(empty)
            with self.assertRaises(FileNotFoundError):
                build(empty / "missing")


if __name__ == "__main__":
    unittest.main()
