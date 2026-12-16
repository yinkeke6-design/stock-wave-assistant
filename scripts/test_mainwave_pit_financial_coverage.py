"""Regression tests for truthful PIT financial-dimension coverage."""
import unittest

from mainwave.pit_financials import assess_financial_dimension_coverage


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
