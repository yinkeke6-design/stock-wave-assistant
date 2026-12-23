import importlib.util
import unittest
from unittest.mock import patch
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


    def test_forced_fallback_universe_is_current_listed_and_source_labelled(self):
        frame = pd.DataFrame([
            {"code": "600000", "名称": "浦发银行"},
            {"code": "000001", "名称": "平安银行"},
            {"code": "430047", "名称": "诺思兰德"},
        ])
        with patch.dict(MODULE.os.environ, {"LONGXING_UNIVERSE_SOURCE": "akshare_current"}), \
             unittest.mock.patch.object(MODULE.ak, "stock_info_a_code_name", return_value=frame):
            universe = MODULE.get_universe()
        self.assertEqual([x["code"] for x in universe], ["bj.430047", "sh.600000", "sz.000001"])
        self.assertTrue(all(x["_universe_scope"] == "current_listed_only" for x in universe))
        self.assertTrue(all(x["_universe_source"] == "AkShare stock_info_a_code_name" for x in universe))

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

    def test_collects_all_three_statements_with_current_api_signature(self):
        calls = []
        def fake_fetch(*, symbol, indicator):
            calls.append((symbol, indicator))
            return pd.DataFrame([{"报告日": "2024-12-31", "公告日期": "2025-03-20", "项目值": 1}])
        rows, nonempty, empty, errors = MODULE.collect_security_statements(fake_fetch, "sh.600000")
        self.assertEqual(calls, [("sh600000", x) for x in MODULE.STATEMENT_TYPES])
        self.assertEqual(set(nonempty), set(MODULE.STATEMENT_TYPES))
        self.assertEqual(empty, [])
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 3)

    def test_empty_statement_is_partial_not_success(self):
        def fake_fetch(*, symbol, indicator):
            if indicator == "现金流量表":
                return pd.DataFrame()
            return pd.DataFrame([{"报告日": "2024-12-31"}])
        rows, nonempty, empty, errors = MODULE.collect_security_statements(fake_fetch, "sz.000001", retries=1)
        self.assertEqual(len(nonempty), 2)
        self.assertEqual(empty, ["现金流量表"])
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 2)

    def test_transient_statement_error_is_retried(self):
        attempts = {}
        def fake_fetch(*, symbol, indicator):
            attempts[indicator] = attempts.get(indicator, 0) + 1
            if indicator == "资产负债表" and attempts[indicator] == 1:
                raise RuntimeError("temporary 502")
            return pd.DataFrame([{"报告日": "2024-12-31"}])
        rows, nonempty, empty, errors = MODULE.collect_security_statements(
            fake_fetch, "sh.600000", retries=3, sleep=lambda _: None
        )
        self.assertEqual(len(nonempty), 3)
        self.assertEqual(errors, [])
        self.assertEqual(attempts["资产负债表"], 2)
        self.assertEqual(len(rows), 3)

    def test_statement_request_error_is_not_silently_counted_as_success(self):
        def fake_fetch(*, symbol, indicator):
            if indicator == "利润表":
                raise RuntimeError("source unavailable")
            return pd.DataFrame([{"报告日": "2024-12-31"}])
        rows, nonempty, empty, errors = MODULE.collect_security_statements(fake_fetch, "sz.000001")
        self.assertEqual(len(nonempty), 2)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["statement_type"], "利润表")


    def test_eastmoney_raw_json_fallback_after_akshare_failure(self):
        import json
        from io import BytesIO
        payload = {"data": {"total": 2, "diff": [
            {"f12": "600000", "f14": "浦发银行"},
            {"f12": "000001", "f14": "平安银行"},
        ]}}
        def broken_ak():
            raise ConnectionError("AkShare endpoint reset")
        with patch.dict(MODULE.os.environ, {"LONGXING_UNIVERSE_SOURCE": "akshare_current"}), \
             patch.object(MODULE.ak, "stock_info_a_code_name", side_effect=broken_ak), \
             patch.object(MODULE.time, "sleep", return_value=None), \
             patch.object(MODULE.urllib.request, "urlopen",
                          side_effect=lambda request, timeout=35: BytesIO(json.dumps(payload).encode("utf-8"))):
            universe = MODULE.get_universe()
        self.assertEqual([x["code"] for x in universe], ["sh.600000", "sz.000001"])
        self.assertTrue(all("Eastmoney" in x["_universe_source"] for x in universe))
        self.assertTrue(all(x["_universe_scope"] == "current_listed_only" for x in universe))

    def test_eastmoney_fallback_rejects_truncated_universe(self):
        import json
        from io import BytesIO
        payload = {"data": {"total": 3, "diff": [{"f12": "600000", "f14": "浦发银行"}]}}
        with self.assertRaisesRegex(RuntimeError, "truncated"):
            MODULE.eastmoney_current_universe(
                opener=lambda request, timeout=35: BytesIO(json.dumps(payload).encode("utf-8"))
            )

    def test_eastmoney_fallback_rejects_empty_universe(self):
        import json
        from io import BytesIO
        payload = {"data": {"total": 0, "diff": []}}
        with self.assertRaisesRegex(RuntimeError, "no data.diff"):
            MODULE.eastmoney_current_universe(
                opener=lambda request, timeout=35: BytesIO(json.dumps(payload).encode("utf-8"))
            )

if __name__ == "__main__":
    unittest.main()
