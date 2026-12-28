import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.collect_historical_suspension_resumption import collect, query_for


class SuspensionCollectorTests(unittest.TestCase):
    def test_query_is_date_scoped_and_uses_documented_endpoint_report(self):
        query = query_for(date(2024, 4, 26), 2)
        self.assertEqual(query["reportName"], "RPT_CUSTOM_SUSPEND_DATA_INTERFACE")
        self.assertEqual(query["pageNumber"], "2")
        self.assertIn("2024-04-26", query["filter"])

    def test_collect_paginates_and_writes_raw_normalized_and_checkpoint(self):
        calls = []
        def fake_fetch(query):
            calls.append(query["pageNumber"])
            if query["pageNumber"] == "1":
                return {"result": {"pages": 2, "data": [{
                    "SECURITY_CODE": "600000", "SECURITY_NAME_ABBR": "浦发银行",
                    "SUSPEND_START_DATE": "2024-04-26", "SUSPEND_END_DATE": "2024-04-26",
                    "SUSPEND_REASON": "重大事项", "DATETIME": "2024-04-26"
                }]}}
            return {"result": {"pages": 2, "data": [{
                "SECURITY_CODE": "000001", "SECURITY_NAME_ABBR": "平安银行",
                "SUSPEND_START_DATE": "2024-04-26", "SUSPEND_END_DATE": "2024-04-26",
                "SUSPEND_REASON": "重大事项", "DATETIME": "2024-04-26"
            }]}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = collect(date(2024, 4, 26), date(2024, 4, 26), root, fake_fetch, 0)
            self.assertEqual(calls, ["1", "2"])
            self.assertEqual(result["normalized_rows_added_this_run"], 2)
            self.assertTrue((root / "raw.jsonl").is_file())
            self.assertTrue((root / "normalized.jsonl").is_file())
            checkpoint = json.loads((root / "checkpoint.json").read_text())
            self.assertEqual(checkpoint["completed_dates"], ["2024-04-26"])
            rows = [json.loads(x) for x in (root / "normalized.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["source_public_at"], "UNKNOWN")
            self.assertEqual(rows[0]["known_at"], "UNKNOWN")

    def test_checkpoint_resume_skips_completed_dates(self):
        calls = []
        def fake_fetch(query):
            calls.append(query["filter"])
            return {"result": {"pages": 0, "data": []}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            collect(date(2024, 4, 26), date(2024, 4, 27), root, fake_fetch, 0)
            first_call_count = len(calls)
            result = collect(date(2024, 4, 26), date(2024, 4, 27), root, fake_fetch, 0)
            self.assertEqual(len(calls), first_call_count)
            self.assertTrue(result["resumed_from_checkpoint"])
            self.assertEqual(result["dates_acquired_this_run"], 0)

    def test_empty_day_is_recorded_as_acquired_not_missing(self):
        def fake_fetch(query):
            return {"result": {"pages": 0, "data": []}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            collect(date(2024, 4, 26), date(2024, 4, 26), root, fake_fetch, 0)
            task = json.loads((root / "tasks" / "2024-04-26.json").read_text())
            self.assertEqual(task["status"], "empty_response_acquired")
            self.assertEqual(task["pages_fetched"], 0)


if __name__ == "__main__":
    unittest.main()
