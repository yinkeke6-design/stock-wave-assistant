import unittest
from unittest.mock import Mock

from scripts.collect_delisted_financials_em import (
    code_of, report_period, stable_hash, classify_statement_result,
    build_coverage_rows, find_registry_duplicates, STATEMENTS
)
from scripts.collect_delist_registry import make_observation, fetch_eastmoney


class DelistedFinancialHelpersTest(unittest.TestCase):
    def test_code_normalization(self):
        self.assertEqual(code_of({"证券代码": "300023.0"}), "300023")
        self.assertEqual(code_of({"公司代码": 3}), "000003")
        self.assertIsNone(code_of({"其他": "abc"}))

    def test_report_period_preserves_source_value(self):
        self.assertEqual(report_period({"REPORT_DATE": "2009-12-31"}), "2009-12-31")
        self.assertIsNone(report_period({}))

    def test_statement_coverage_states_are_distinct(self):
        self.assertEqual(classify_statement_result(row_count=3), "success")
        self.assertEqual(classify_statement_result(row_count=0), "empty")
        self.assertEqual(classify_statement_result(error="timeout"), "failed")
        self.assertEqual(classify_statement_result(attempted=False), "not_attempted")

    def test_coverage_ledger_emits_missing_statements_as_not_attempted(self):
        registry = [{"market": "SZSE", "security_code": "000001", "security_name": "示例"}]
        rows = build_coverage_rows(registry, {"SZSE000001": {
            "balance_sheet": {"status": "success", "rows": 2}
        }})
        self.assertEqual(len(rows), len(STATEMENTS))
        statuses = {row["statement_type"]: row["status"] for row in rows}
        self.assertEqual(statuses["balance_sheet"], "success")
        self.assertEqual(statuses["income_statement"], "not_attempted")
        self.assertEqual(statuses["cash_flow_statement"], "not_attempted")

    def test_duplicate_market_security_keys_are_reported(self):
        registry = [
            {"market": "SSE", "security_code": "600001"},
            {"market": "SSE", "security_code": "600001"},
            {"market": "SZSE", "security_code": "600001"},
        ]
        self.assertEqual(
            find_registry_duplicates(registry),
            [{"market": "SSE", "security_code": "600001", "count": 2}],
        )

    def test_unique_market_security_keys_have_no_duplicates(self):
        registry = [
            {"market": "SSE", "security_code": "600001"},
            {"market": "SZSE", "security_code": "000001"},
        ]
        self.assertEqual(find_registry_duplicates(registry), [])

    def test_hash_is_stable(self):
        self.assertEqual(stable_hash({"b": 2, "a": 1}), stable_hash({"a": 1, "b": 2}))


class DelistRegistryHelpersTest(unittest.TestCase):
    def test_sse_date_semantics_are_not_final_delisting(self):
        row = make_observation(
            "sse", "600001", "邯郸钢铁", "SSE", "delisted_or_suspended_registry",
            {"公司代码": "600001", "暂停上市日期": "2009-12-31"},
            "2026-12-22T00:00:00Z", event_date="2009-12-31",
            event_date_semantics="suspension_date_not_confirmed_final_delisting",
        )
        self.assertEqual(row["event_date_semantics"], "suspension_date_not_confirmed_final_delisting")
        self.assertIsNone(row["issuer_id"])
        self.assertEqual(row["identity_resolution_status"], "unresolved_observation_only")

    def test_eastmoney_pagination_stops_on_empty_page(self):
        session = Mock()
        first = Mock(status_code=200)
        first.json.return_value = {"data": {"total": 2, "diff": [
            {"f12": "400001", "f14": "示例退市板"}
        ]}}
        second = Mock(status_code=200)
        second.json.return_value = {"data": {"total": 2, "diff": [
            {"f12": "400002", "f14": "示例退市板二"}
        ]}}
        third = Mock(status_code=200)
        third.json.return_value = {"data": {"total": 2, "diff": []}}
        session.get.side_effect = [first, second, third]
        rows, total, errors, complete = fetch_eastmoney(session, sleep=0, max_pages=5)
        self.assertEqual(len(rows), 2)
        self.assertEqual(total, 2)
        self.assertEqual(errors, [])
        self.assertTrue(complete)


    def test_eastmoney_early_empty_page_is_incomplete(self):
        session = Mock()
        first = Mock(status_code=200)
        first.json.return_value = {"data": {"total": 2, "diff": [
            {"f12": "400001", "f14": "示例退市板"}
        ]}}
        second = Mock(status_code=200)
        second.json.return_value = {"data": {"total": 2, "diff": []}}
        session.get.side_effect = [first, second]
        rows, total, errors, complete = fetch_eastmoney(session, sleep=0, max_pages=5)
        self.assertEqual(len(rows), 1)
        self.assertEqual(total, 2)
        self.assertFalse(complete)
        self.assertTrue(any("before reported total" in x["error"] for x in errors))

    def test_eastmoney_http_error_returns_partial_not_complete(self):
        session = Mock()
        bad = Mock(status_code=502, text="bad gateway")
        session.get.return_value = bad
        rows, total, errors, complete = fetch_eastmoney(session, sleep=0, max_pages=3)
        self.assertEqual(rows, [])
        self.assertFalse(complete)
        self.assertEqual(len(errors), 1)


if __name__ == "__main__":
    unittest.main()
