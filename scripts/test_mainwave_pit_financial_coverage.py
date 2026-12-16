"""Regression tests for truthful PIT financial-dimension coverage."""
import unittest
from datetime import date

from mainwave.pit_financials import assess_financial_dimension_coverage, filter_pit_financial_rows, _align_tables_to_common_report_date


class FinancialDimensionCoverageTests(unittest.TestCase):
    def test_four_tables_do_not_pass_when_a_dimension_has_no_values(self):
        metrics = {
            "profitability": {"parent_net_profit": 1.0},
            "growth": {"revenue_yoy_pct": 5.0},
            "operation": {"inventory_turnover": None},
            "balance_sheet": {"debt_to_asset_pct": 40.0},
            "cash_flow": {"net_cash_operate": 10.0},
        }
        result = assess_financial_dimension_coverage(metrics, available_table_count=4)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["available_dimensions"], ["profitability", "growth", "balance_sheet", "cash_flow"])
        self.assertEqual(result["missing_dimensions"], ["operation"])
        self.assertFalse(result["five_dimensions_complete"])

    def test_all_five_dimensions_and_four_tables_are_required_for_available(self):
        metrics = {
            "profitability": {"parent_net_profit": 0.0},
            "growth": {"revenue_yoy_pct": 0.0},
            "operation": {"inventory_turnover": 0.0},
            "balance_sheet": {"debt_to_asset_pct": 0.0},
            "cash_flow": {"net_cash_operate": 0.0},
        }
        result = assess_financial_dimension_coverage(metrics, available_table_count=4)
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(len(result["available_dimensions"]), 5)
        self.assertEqual(result["missing_dimensions"], [])
        self.assertTrue(result["five_dimensions_complete"])

    def test_tables_keep_all_point_in_time_rows_for_period_alignment(self):
        rows=[
            {"REPORT_DATE":"2024-09-30","NOTICE_DATE":"2024-10-28","UPDATE_DATE":"2024-10-28","VALUE":9},
            {"REPORT_DATE":"2024-06-30","NOTICE_DATE":"2024-08-20","UPDATE_DATE":"2024-08-20","VALUE":6},
        ]
        result=filter_pit_financial_rows(rows,date(2024,12,31))
        self.assertEqual(result["status"],"AVAILABLE")
        self.assertEqual(len(result["_pit_rows"]),2)

    def test_available_tables_are_aligned_to_latest_common_report_date(self):
        tables={
          "income":{"status":"AVAILABLE","_pit_rows":[{"report_date":"2024-09-30","notice_date":"2024-10-28","row":{"v":9}},{"report_date":"2024-06-30","notice_date":"2024-08-20","row":{"v":6}}]},
          "balance":{"status":"AVAILABLE","_pit_rows":[{"report_date":"2024-06-30","notice_date":"2024-08-25","row":{"v":60}}]},
        }
        aligned,status=_align_tables_to_common_report_date(tables)
        self.assertEqual(status["status"],"ALIGNED_COMMON_REPORT_PERIOD")
        self.assertEqual(status["common_report_date"],"2024-06-30")
        self.assertEqual(aligned["income"]["row"]["v"],6)
        self.assertEqual(aligned["balance"]["row"]["v"],60)

    def test_tables_without_common_report_period_are_quarantined(self):
        tables={
          "income":{"status":"AVAILABLE","_pit_rows":[{"report_date":"2024-09-30","notice_date":"2024-10-28","row":{"v":9}}]},
          "balance":{"status":"AVAILABLE","_pit_rows":[{"report_date":"2024-06-30","notice_date":"2024-08-25","row":{"v":60}}]},
        }
        aligned,status=_align_tables_to_common_report_date(tables)
        self.assertEqual(status["status"],"NO_COMMON_REPORT_PERIOD")
        self.assertEqual(aligned["income"]["status"],"PIT_UNVERIFIED")
        self.assertEqual(aligned["income"]["row"],{})

    def test_baostock_supplement_does_not_upgrade_incomplete_dimensions(self):
        metrics = {
            "profitability": {"roe_weighted_pct": 12.0},
            "growth": {"parent_net_profit_yoy_pct": 8.0},
            "operation": {},
            "balance_sheet": {"current_ratio": 1.5},
            "cash_flow": {"ocf_to_revenue": 9.0},
        }
        result = assess_financial_dimension_coverage(metrics, available_table_count=2, supplement_tables=3)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["missing_dimensions"], ["operation"])
        self.assertFalse(result["five_dimensions_complete"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
