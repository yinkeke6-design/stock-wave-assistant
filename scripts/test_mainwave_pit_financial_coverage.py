"""Regression tests for truthful PIT financial-dimension coverage."""
import unittest
from datetime import date

from mainwave.pit_financials import assess_financial_dimension_coverage, filter_pit_financial_rows, _align_tables_to_common_report_date, apply_cninfo_pdf_cross_verification, _filing_balance_pair
from mainwave.beneficiary_evidence import _find_financial_metric_contexts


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

    def _cross_verification_fixture(self):
        report_date = "2014-06-30"
        notice_date = "2014-08-28"
        contexts = [
            {"label": "营业收入", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["2,944,813,381.67", "2,487,262,293.35"]},
            {"label": "营业成本", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["2,335,947,043.75"]},
            {"label": "归属于上市公司股东的净利润", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["49,161,000.46", "20,373,518.08"]},
            {"label": "经营活动产生的现金流量净额", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["200,524,834.90"]},
            {"label": "资产总额", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["8,356,455,420.25", "7,582,526,631.92"]},
            {"label": "负债合计", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["5,657,064,091.52"]},
            {"label": "流动资产合计", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["3,385,000,634.39"]},
            {"label": "流动负债合计", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["4,530,721,177.63"]},
            {"label": "存货", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["716,818,858.83", "628,375,387.93"]},
            {"label": "应收账款", "unit_hint": "元", "context_score": 5, "numeric_tokens_after_label": ["683,296,737.01", "570,889,796.12"]},
            {"label": "加权平均净资产收益率", "unit_hint": None, "context_score": 5, "numeric_tokens_after_label": ["2.00", "0.84"]},
        ]
        # This fixture explicitly simulates a layout-aware parser that has
        # verified the unit scope and table-cell column mapping. Production
        # flattened-text extraction must leave both flags false.
        for item in contexts:
            item["unit_hint_verified"] = item.get("unit_hint") is not None
            item["numeric_column_mapping_verified"] = True
        table_values = {
            "profit": {"gpMargin": "0.206759", "roeAvg": "0.020058"},
            "growth": {"YOYPNI": "1.412985"},
            "operation": {"INVTurnRatio": "3.473026", "NRTurnRatio": "4.695974", "AssetTurnRatio": "0.369511"},
            "balance": {"currentRatio": "0.747122", "liabilityToAsset": "0.676969"},
            "cash_flow": {"CFOToOR": "0.068094"},
        }
        supplement_tables = {
            name: {"status": "AVAILABLE", "report_date": report_date, "notice_date": notice_date, "values": table_values[name]}
            for name in ("profit", "growth", "operation", "balance", "cash_flow")
        }
        financials = {
            "status": "PARTIAL",
            "metrics": {name: {} for name in ("profitability", "growth", "operation", "balance_sheet", "cash_flow")},
            "tables_meta": {name: {"status": "PIT_UNVERIFIED"} for name in ("main_indicators", "income", "balance", "cash_flow")},
            "baostock_pit_supplement": {
                "status": "PARTIAL", "table_count": 5, "strict_pit_eligible": False,
                "version_fidelity": "UNVERIFIED", "tables": supplement_tables,
                "mapped_metrics": {
                    "roe_weighted_pct": 2.0058, "gross_margin_pct": 20.6759,
                    "parent_net_profit_yoy_pct": 141.2985, "inventory_turnover": 3.473026,
                    "ar_turnover": 4.695974, "total_asset_turnover": 0.369511,
                    "current_ratio": 0.747122, "debt_to_asset_pct": 67.6969,
                    "ocf_to_revenue": 0.068094,
                },
            },
        }
        beneficiary = {"evidence_records": [{
            "text_extraction_status": "EXTRACTED_TEXT",
            "published_date": notice_date,
            "extracted_report_period": "2014年半年度",
            "title": "2014年半年度报告",
            "url": "https://www.cninfo.com.cn/original-filing.pdf",
            "financial_metric_contexts": contexts,
        }]}
        return financials, beneficiary


    def test_pdf_parser_handles_wrapped_profit_label_and_unit_before_section_heading(self):
        filing_text = (
            "单位：元 币种：人民币 （一）主要会计数据 "
            "营业收入 2,944,813,381.67 2,487,262,293.35 18.40 "
            "归属于上市公司股东的净利 49,161,000.46 20,373,518.08 141.30 润 "
            "经营活动产生的现金流量净额 200,524,834.90 210,246,167.38 -4.62 "
            "主要财务指标 加权平均净资产收益率（%）2.00 0.84"
        )
        contexts = _find_financial_metric_contexts(filing_text)
        profit = next(x for x in contexts if x["label"] == "归属于上市公司股东的净利")
        cash = next(x for x in contexts if x["label"] == "经营活动产生的现金流量净额")
        self.assertEqual(profit["numeric_tokens_after_label"][:2], ["49,161,000.46", "20,373,518.08"])
        self.assertEqual(profit["unit_hint"], "元")
        self.assertEqual(cash["numeric_tokens_after_label"][:2], ["200,524,834.90", "210,246,167.38"])
        self.assertEqual(cash["unit_hint"], "元")

    def test_balance_sheet_pair_uses_consolidated_columns_when_parent_columns_are_present(self):
        values = ["100", "80", "70", "60"]
        combined = [{"label": "存货", "unit_hint": "元", "unit_hint_verified": True,
                     "numeric_column_mapping_verified": True, "context_score": 5,
                     "numeric_tokens_after_label": values, "has_parent_company_columns": True}]
        standalone = [{"label": "存货", "unit_hint": "元", "unit_hint_verified": True,
                       "numeric_column_mapping_verified": True, "context_score": 5,
                       "numeric_tokens_after_label": values, "has_parent_company_columns": False}]
        self.assertEqual(_filing_balance_pair(combined, ("存货",)), [100.0, 70.0])
        self.assertEqual(_filing_balance_pair(standalone, ("存货",)), [100.0, 80.0])

    def test_flattened_pdf_values_cannot_upgrade_baostock_cross_verification(self):
        financials, beneficiary = self._cross_verification_fixture()
        for item in beneficiary["evidence_records"][0]["financial_metric_contexts"]:
            item["unit_hint_verified"] = False
            item["numeric_column_mapping_verified"] = False
        result = apply_cninfo_pdf_cross_verification(financials, beneficiary, "2014-09-24")
        self.assertEqual(result["status"], "PARTIAL")
        self.assertFalse(result["baostock_pit_supplement"]["strict_pit_eligible"])
        audit = result["cninfo_original_filing_cross_verification"]
        self.assertFalse(audit["all_five_dimensions_verified"])
        self.assertTrue(all(check["pdf_recalculated_value"] is None for check in audit["checks"]))

    def test_original_cninfo_pdf_cross_checks_all_five_baostock_dimensions(self):
        financials, beneficiary = self._cross_verification_fixture()
        result = apply_cninfo_pdf_cross_verification(financials, beneficiary, "2014-09-24")
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertTrue(result["five_dimensions_complete"])
        self.assertEqual(len(result["available_dimensions"]), 5)
        self.assertTrue(result["baostock_pit_supplement"]["strict_pit_eligible"])
        self.assertEqual(result["baostock_pit_supplement"]["version_fidelity"], "CNINFO_ORIGINAL_FILING_CROSS_VERIFIED")
        self.assertEqual(result["tables_meta"]["income"]["status"], "PIT_UNVERIFIED")
        self.assertTrue(result["cninfo_original_filing_cross_verification"]["all_five_dimensions_verified"])


    def test_profit_growth_with_negative_prior_year_uses_absolute_base(self):
        financials, beneficiary = self._cross_verification_fixture()
        contexts = beneficiary["evidence_records"][0]["financial_metric_contexts"]
        parent_profit = next(x for x in contexts if x["label"] == "归属于上市公司股东的净利润")
        parent_profit["numeric_tokens_after_label"] = ["52,885,484.51", "-1,715,219,377.12"]
        financials["baostock_pit_supplement"]["tables"]["growth"]["values"]["YOYPNI"] = "1.030833"
        result = apply_cninfo_pdf_cross_verification(financials, beneficiary, "2014-09-24")
        audit = result["cninfo_original_filing_cross_verification"]
        check = next(x for x in audit["checks"] if x["metric"] == "parent_net_profit_yoy_pct")
        self.assertAlmostEqual(check["pdf_recalculated_value"], 103.0833, places=3)
        self.assertTrue(check["matched"])

    def test_original_filing_mismatch_keeps_baostock_values_quarantined(self):
        financials, beneficiary = self._cross_verification_fixture()
        financials["baostock_pit_supplement"]["tables"]["operation"]["values"]["INVTurnRatio"] = "1.0"
        result = apply_cninfo_pdf_cross_verification(financials, beneficiary, "2014-09-24")
        self.assertEqual(result["status"], "PARTIAL")
        self.assertFalse(result["baostock_pit_supplement"]["strict_pit_eligible"])
        self.assertFalse(result["cninfo_original_filing_cross_verification"]["all_five_dimensions_verified"])
        self.assertNotIn("inventory_turnover", result["metrics"]["operation"])

    def test_future_or_wrong_period_pdf_cannot_verify_historical_ratios(self):
        financials, beneficiary = self._cross_verification_fixture()
        beneficiary["evidence_records"][0]["published_date"] = "2014-10-01"
        result = apply_cninfo_pdf_cross_verification(financials, beneficiary, "2014-09-24")
        self.assertFalse(result["baostock_pit_supplement"]["strict_pit_eligible"])
        self.assertIn("no extracted original CNINFO", result["cninfo_original_filing_cross_verification"]["reason"])

    def test_unverified_five_table_count_alone_does_not_upgrade_financial_coverage(self):
        metrics = {
            "profitability": {"roe_weighted_pct": 12.0},
            "growth": {"parent_net_profit_yoy_pct": 8.0},
            "operation": {"inventory_turnover": 2.0},
            "balance_sheet": {"current_ratio": 1.5},
            "cash_flow": {"ocf_to_revenue": 0.2},
        }
        result = assess_financial_dimension_coverage(
            metrics, available_table_count=0, supplement_tables=5
        )
        self.assertEqual(result["status"], "PARTIAL")
        self.assertFalse(result["five_dimensions_complete"])
        verified = assess_financial_dimension_coverage(
            metrics, available_table_count=0, supplement_tables=5, strict_supplement_tables=5
        )
        self.assertEqual(verified["status"], "AVAILABLE")
        self.assertTrue(verified["five_dimensions_complete"])

    def test_baostock_supplement_does_not_upgrade_incomplete_dimensions(self):
        metrics = {
            "profitability": {"roe_weighted_pct": 12.0},
            "growth": {"parent_net_profit_yoy_pct": 8.0},
            "operation": {},
            "balance_sheet": {"current_ratio": 1.5},
            "cash_flow": {"ocf_to_revenue": 9.0},
        }
        result = assess_financial_dimension_coverage(metrics, available_table_count=2, supplement_tables=5)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["missing_dimensions"], ["operation"])
        self.assertFalse(result["five_dimensions_complete"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
