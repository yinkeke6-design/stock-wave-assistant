import importlib.util
import unittest
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("collector", ROOT / "scripts/collect_financial_statements.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

class FinancialCollectorTests(unittest.TestCase):
    def test_shards_are_disjoint_and_cover_universe(self):
        universe = [{"code": f"sh.{i:06d}", "type": "1"} for i in range(101)]
        parts = [MODULE.shard(universe, i, 8) for i in range(8)]
        flattened = [x["code"] for part in parts for x in part]
        self.assertEqual(len(flattened), len(set(flattened)))
        self.assertEqual(set(flattened), {x["code"] for x in universe})

    def test_invalid_shard_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.shard([], 8, 8)

    def test_source_dates_not_promoted_to_pit(self):
        frame = pd.DataFrame([{"报告期": "2024-12-31", "公告日期": "2025-03-20", "营业收入": 100}])
        rows = MODULE.normalize_records(frame, "sh.600000", "2026-12-23T00:00:00+00:00", "资产负债表")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["report_period"], "2024-12-31")
        self.assertEqual(rows[0]["source_announcement_date"], "2025-03-20")
        self.assertEqual(rows[0]["statement_type"], "资产负债表")
        self.assertIsNone(rows[0]["first_public_at"])
        self.assertIsNone(rows[0]["known_at"])
        self.assertEqual(rows[0]["captured_at"], "2026-12-23T00:00:00+00:00")

if __name__ == "__main__":
    unittest.main()
