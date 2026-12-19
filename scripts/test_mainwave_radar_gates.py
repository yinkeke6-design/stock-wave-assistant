#!/usr/bin/env python3
"""Regression tests: a technical pattern alone cannot confirm a main-wave signal."""
from __future__ import annotations

import unittest

from mainwave.radar_signal import generate_main_wave_signal


def base_inputs():
    return {
        "policy": {"status": "AVAILABLE"},
        "pit_industry": {"status": "AVAILABLE", "snapshot_date": "2024-06-28"},
        "industry_chain": {"status": "AVAILABLE", "chain_alignment": "DIRECT_CSRC_INDUSTRY_MATCH"},
        "beneficiary": {"beneficiary_status": "DIRECT_BUSINESS", "confidence_level": "A_VERIFIED"},
        "financials": {
            "status": "AVAILABLE",
            "metrics": {
                "profitability": {"notice_date": "2024-04-28", "deduct_parent_net_profit": 1200000.0},
                "growth": {
                    "revenue_yoy_pct": 18.0,
                    "parent_net_profit_yoy_pct": 22.0,
                    "deduct_net_profit_yoy_pct": 25.0,
                },
                "cash_flow": {"net_cash_operate": 5000000.0, "ocf_yoy_pct": 16.0},
            },
        },
        "institutional_flow": {
            "status": "PARTIAL",
            "top10_freeholders_pit": {
                "status": "AVAILABLE",
                "institutional_count": 3,
                "institutional_hold_ratio_pct": 12.5,
            },
            "shareholder_concentration_pit": {"status": "AVAILABLE", "holder_qoq_chg_pct": -7.0},
        },
        "technical": {
            "status": "COMPUTED_REAL_OHLCV",
            "ma_bullish_aligned": True,
            "day_volume_ratio_vs_20d": 1.35,
            "vcp": {"vcp_contracting": False},
            "false_breakdown_reclaim": False,
            "pos_in_250d_pct": 62,
            "market_breadth": {"market_regime": "RISK_ON", "b60_pct": 58},
        },
    }


class MainWaveRadarEvidenceGateTests(unittest.TestCase):
    def test_complete_pit_evidence_can_confirm(self):
        got = generate_main_wave_signal(**base_inputs())
        self.assertEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertTrue(all(got["confirmation_gates"].values()))
        self.assertIs(got["pit_only_verified"], True)

    def test_missing_core_financial_quality_fields_blocks_confirmation(self):
        args = base_inputs()
        args["financials"]["metrics"]["profitability"].pop("deduct_parent_net_profit")
        args["financials"]["metrics"]["growth"].pop("deduct_net_profit_yoy_pct")
        args["financials"]["metrics"]["cash_flow"] = {"net_cash_operate": None}
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["financial_quality_disclosed"])
        self.assertEqual(got["financial_quality_assessment"]["status"], "PARTIAL")
        self.assertIn("deduct_parent_net_profit", got["financial_quality_assessment"]["missing_fields"])

    def test_negative_deducted_profit_and_cashflow_are_visible_quality_flags(self):
        args = base_inputs()
        args["financials"]["metrics"]["profitability"]["deduct_parent_net_profit"] = -6048414.03
        args["financials"]["metrics"]["growth"]["deduct_net_profit_yoy_pct"] = -297.6
        args["financials"]["metrics"]["cash_flow"]["ocf_yoy_pct"] = -54.78
        got = generate_main_wave_signal(**args)
        flags = got["financial_quality_assessment"]["quality_flags"]
        self.assertIn("扣非归母净利润为负", flags)
        self.assertIn("扣非归母净利润同比恶化", flags)
        self.assertIn("经营活动现金流同比下降", flags)
        self.assertEqual(got["financial_quality_assessment"]["status"], "ADVERSE")
        self.assertFalse(got["financial_quality_assessment"]["confirmation_eligible"])
        self.assertFalse(got["confirmation_gates"]["financial_quality_non_adverse"])
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")

    def test_original_pit_filing_quality_fields_are_extracted_without_future_leakage(self):
        args = base_inputs()
        args["policy"]["asof_date"] = "2014-06-26"
        args["financials"]["metrics"]["profitability"] = {
            "notice_date": "2014-04-26",
            "deduct_parent_net_profit": None,
        }
        args["financials"]["metrics"]["growth"] = {
            "parent_net_profit_yoy_pct": 19.86,
            "revenue_yoy_pct": None,
            "deduct_net_profit_yoy_pct": None,
        }
        args["financials"]["metrics"]["cash_flow"] = {
            "net_cash_operate": None,
            "ocf_yoy_pct": None,
        }
        args["beneficiary"]["evidence_records"] = [{
            "text_extraction_status": "EXTRACTED_TEXT",
            "published_date": "2014-04-26",
            "title": "2014年第一季度报告",
            "url": "https://example.invalid/q1.pdf",
            "extracted_report_period": "2014年第一季度",
            "financial_metric_contexts": [
                {"label": "营业收入", "context_score": 10, "unit_hint": "元",
                 "numeric_column_mapping_verified": False,
                 "numeric_tokens_after_label": ["1,309,474,827.49", "1,123,725,073.41"]},
                {"label": "经营活动产生的现金流量净额", "context_score": 11, "unit_hint": "万元",
                 "unit_hint_verified": True, "numeric_column_mapping_verified": False,
                 "numeric_tokens_after_label": ["4,240.18", "9,377.73"]},
                {"label": "归属于上市公司股东的净利润", "context_score": 9,
                 "context": "归属于上市公司股东 的扣除非经常性损益 的净利润 -6,048,414.03 -1,520,948.22 不适用"},
            ],
        }]
        got = generate_main_wave_signal(**args)
        quality = got["financial_quality_assessment"]
        self.assertEqual(quality["not_applicable_fields"], ["deduct_net_profit_yoy_pct"])
        self.assertIn("revenue_yoy_pct", quality["missing_fields"])
        self.assertIn("ocf_yoy_pct", quality["missing_fields"])
        self.assertEqual(got["derived_financial_quality"]["revenue_yoy_pct_status"], "UNVERIFIED_COLUMN_MAPPING")
        self.assertEqual(got["derived_financial_quality"]["ocf_yoy_pct_status"], "UNVERIFIED_COLUMN_MAPPING")
        self.assertIsNone(got["derived_financial_quality"]["deduct_parent_net_profit"])
        self.assertAlmostEqual(got["derived_financial_quality"]["deduct_parent_net_profit_candidate"], -6048414.03, places=2)
        self.assertEqual(got["derived_financial_quality"]["deduct_parent_net_profit_status"], "UNVERIFIED_COLUMN_MAPPING")
        self.assertIsNone(got["derived_financial_quality"]["net_cash_operate"])
        self.assertAlmostEqual(got["derived_financial_quality"]["net_cash_operate_candidate"], 4240.18, places=2)
        self.assertEqual(got["derived_financial_quality"]["net_cash_operate_status"], "UNVERIFIED_COLUMN_MAPPING")
        self.assertIn("deduct_parent_net_profit", quality["missing_fields"])
        self.assertIn("net_cash_operate", quality["missing_fields"])
        self.assertFalse(got["confirmation_gates"]["financial_quality_disclosed"])
        self.assertFalse(got["confirmation_gates"]["financial_quality_non_adverse"])
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")

    def test_post_asof_filing_cannot_supply_financial_quality(self):
        args = base_inputs()
        args["policy"]["asof_date"] = "2014-06-26"
        args["financials"]["metrics"]["profitability"]["notice_date"] = "2014-08-28"
        args["financials"]["metrics"]["growth"]["revenue_yoy_pct"] = None
        args["beneficiary"]["evidence_records"] = [{
            "text_extraction_status": "EXTRACTED_TEXT",
            "published_date": "2014-08-28",
            "financial_metric_contexts": [
                {"label": "营业收入", "context_score": 10, "unit_hint": "元",
                 "numeric_tokens_after_label": ["999", "100"]},
            ],
        }]
        got = generate_main_wave_signal(**args)
        self.assertIn("revenue_yoy_pct", got["financial_quality_assessment"]["missing_fields"])

    def test_missing_institutional_pit_evidence_blocks_confirmation(self):
        args = base_inputs()
        args["institutional_flow"] = {
            "status": "NOT_AVAILABLE",
            "top10_freeholders_pit": {"status": "NOT_AVAILABLE"},
            "shareholder_concentration_pit": {"status": "NOT_AVAILABLE"},
        }
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["institutional_pit_evidence_available"])
        self.assertIs(got["pit_only_verified"], False)

    def test_verified_top10_table_without_institutional_holder_is_neutral_not_a_veto(self):
        args = base_inputs()
        args["institutional_flow"]["top10_freeholders_pit"] = {
            "status": "AVAILABLE",
            "institutional_count": 0,
            "institutional_hold_ratio_pct": 0.0,
        }
        got = generate_main_wave_signal(**args)
        self.assertEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertTrue(got["confirmation_gates"]["institutional_pit_evidence_available"])
        self.assertTrue(got["pit_only_verified"])
        self.assertIn("中性信息，不作为否决条件", " ".join(got["reasons"]))

    def test_zero_institutional_ratio_is_not_misrepresented_as_positive_evidence(self):
        args = base_inputs()
        args["institutional_flow"]["top10_freeholders_pit"] = {
            "status": "AVAILABLE",
            "institutional_count": 2,
            "institutional_hold_ratio_pct": 0.0,
        }
        got = generate_main_wave_signal(**args)
        self.assertTrue(got["confirmation_gates"]["institutional_pit_evidence_available"])
        self.assertIn("中性信息，不作为否决条件", " ".join(got["reasons"]))

    def test_shareholder_count_alone_is_not_institutional_holdings(self):
        args = base_inputs()
        args["institutional_flow"] = {
            "status": "PARTIAL",
            "top10_freeholders_pit": {"status": "NOT_AVAILABLE"},
            "shareholder_concentration_pit": {
                "status": "AVAILABLE",
                "holder_qoq_chg_pct": -8.0,
            },
        }
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["institutional_pit_evidence_available"])
        self.assertIs(got["pit_only_verified"], False)

    def test_quarterly_institutional_holding_increase_is_reported_as_disclosure_evidence(self):
        args = base_inputs()
        args["institutional_flow"]["top10_freeholders_pit"]["institutional_hold_ratio_change_pct_points"] = 1.25
        got = generate_main_wave_signal(**args)
        self.assertIn("十大流通股东内机构合计持股比例较上一期增加1.25个百分点", " ".join(got["reasons"]))

    def test_lhb_calendar_day_count_is_not_a_radar_signal(self):
        args = base_inputs()
        args["institutional_flow"]["dragon_tiger_list_pit"] = {
            "status": "AVAILABLE",
            "pagination_complete_for_180_calendar_day_window": True,
            "lookback_window_type": "CALENDAR_DAYS",
            "events_last_180_calendar_days": 3,
            "positive_net_buy_days_last_180_calendar_days": None,
            "daily_net_buy_amount_last_180_calendar_days": None,
            "daily_net_flow_aggregation_status": "UNVERIFIED_ROW_GRAIN_NO_AGGREGATION",
        }
        got = generate_main_wave_signal(**args)
        reasons = " ".join(got["reasons"])
        self.assertNotIn("龙虎榜原始记录", reasons)
        self.assertEqual(got["dragon_tiger_session_evidence"]["status"], "NOT_AVAILABLE")
        self.assertFalse(got["dragon_tiger_session_evidence"]["used_as_confirmation_gate"])
        args["institutional_flow"]["top10_freeholders_pit"] = {"status": "NOT_AVAILABLE"}
        got_without_top10 = generate_main_wave_signal(**args)
        self.assertNotEqual(got_without_top10["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got_without_top10["confirmation_gates"]["institutional_pit_evidence_available"])

    def test_verified_trading_session_lhb_windows_are_reported_only_with_complete_pagination(self):
        args = base_inputs()
        args["institutional_flow"]["dragon_tiger_list_pit"] = {
            "status": "AVAILABLE",
            "pagination_complete_for_180_calendar_day_window": True,
            "pagination_complete_for_180_trading_session_window": True,
            "lookback_window_type": "CALENDAR_DAYS",
            "events_last_180_calendar_days": 4,
            "trading_calendar_audit": {"status": "AVAILABLE", "coverage_complete": True},
            "trading_session_windows": {
                "status": "AVAILABLE",
                "raw_record_count_last_120_trading_sessions": 3,
                "raw_record_count_last_180_trading_sessions": 5,
                "window_status_120_trading_sessions": "AVAILABLE",
                "window_status_180_trading_sessions": "AVAILABLE",
                "window_start_120_trading_sessions": "2026-01-01",
                "window_start_180_trading_sessions": "2025-10-01",
            },
        }
        got = generate_main_wave_signal(**args)
        reasons = " ".join(got["reasons"])
        self.assertIn("最近120个交易日龙虎榜原始记录=3条", reasons)
        self.assertIn("最近180个交易日龙虎榜原始记录=5条", reasons)
        args["institutional_flow"]["dragon_tiger_list_pit"]["pagination_complete_for_180_trading_session_window"] = False
        got_partial = generate_main_wave_signal(**args)
        reasons_partial = " ".join(got_partial["reasons"])
        self.assertNotIn("最近120个交易日龙虎榜原始记录", reasons_partial)
        self.assertNotIn("最近180个交易日龙虎榜原始记录", reasons_partial)

    def test_incomplete_or_wrong_window_lhb_is_not_used_as_radar_evidence(self):
        for lhb in (
            {
                "status": "PARTIAL",
                "pagination_complete_for_180_calendar_day_window": False,
                "lookback_window_type": "CALENDAR_DAYS",
                "events_last_180_calendar_days": 5,
            },
            {
                "status": "AVAILABLE",
                "pagination_complete_for_180_calendar_day_window": True,
                "lookback_window_type": "TRADING_SESSIONS",
                "events_last_180_calendar_days": 5,
            },
        ):
            args = base_inputs()
            args["institutional_flow"]["dragon_tiger_list_pit"] = lhb
            got = generate_main_wave_signal(**args)
            self.assertFalse(any("龙虎榜原始事件记录" in reason for reason in got["reasons"]))


    def test_institutional_research_is_visible_but_never_a_confirmation_gate(self):
        args = base_inputs()
        research = {
            "status": "AVAILABLE",
            "pagination_complete": True,
            "trading_calendar_audit": {"coverage_complete": True},
            "trading_session_windows": {
                "status": "AVAILABLE",
                "last_20_sessions": {"distinct_activity_dates": 3, "distinct_institutions": 12, "provider_rows": 18},
                "last_60_sessions": {"distinct_activity_dates": 7, "distinct_institutions": 24, "provider_rows": 39},
                "last_120_sessions": {"distinct_activity_dates": 11, "distinct_institutions": 31, "provider_rows": 52},
            },
        }
        baseline = generate_main_wave_signal(**args)
        got = generate_main_wave_signal(**args, institutional_research=research)
        self.assertEqual(got["tier"], baseline["tier"])
        self.assertEqual(got["confirmation_gates"], baseline["confirmation_gates"])
        self.assertFalse(got["institutional_research_evidence"]["used_as_confirmation_gate"])
        reasons = " ".join(got["reasons"])
        self.assertIn("最近20个交易日机构调研：3个调研日期、12家不同机构", reasons)
        self.assertIn("最近120个交易日机构调研：11个调研日期、31家不同机构", reasons)

    def test_incomplete_institutional_research_is_not_exposed_as_density(self):
        args = base_inputs()
        research = {
            "status": "PARTIAL",
            "pagination_complete": False,
            "trading_calendar_audit": {"coverage_complete": True},
            "trading_session_windows": {"status": "NOT_AVAILABLE", "reason": "PROVIDER_PAGINATION_INCOMPLETE"},
        }
        baseline = generate_main_wave_signal(**args)
        got = generate_main_wave_signal(**args, institutional_research=research)
        self.assertEqual(got["tier"], baseline["tier"])
        self.assertEqual(got["confirmation_gates"], baseline["confirmation_gates"])
        self.assertNotIn("机构调研：", " ".join(got["reasons"]))
        self.assertFalse(got["institutional_research_evidence"]["used_as_confirmation_gate"])

    def test_missing_policy_blocks_confirmation(self):
        args = base_inputs()
        args["policy"] = {"status": "NOT_AVAILABLE"}
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["policy_pit_available"])
        self.assertIs(got["pit_only_verified"], False)

    def test_missing_historical_industry_blocks_confirmation(self):
        args = base_inputs()
        args["pit_industry"] = {"status": "NOT_AVAILABLE"}
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["industry_pit_available"])

    def test_partial_financial_statements_block_confirmation(self):
        args = base_inputs()
        args["financials"]["status"] = "PARTIAL"
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["financial_five_dimensions_available"])

    def test_c_partial_beneficiary_evidence_cannot_confirm(self):
        args = base_inputs()
        args["beneficiary"]["confidence_level"] = "C_PARTIAL"
        args["beneficiary"]["beneficiary_status"] = "PRODUCT_TECH_RELATED"
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["beneficiary_authoritative"])

    def test_missing_multiple_core_layers_still_only_observation(self):
        args = base_inputs()
        args["policy"] = {"status": "NOT_AVAILABLE"}
        args["pit_industry"] = {"status": "NOT_AVAILABLE"}
        args["financials"]["status"] = "PARTIAL"
        args["technical"]["vcp"]["vcp_contracting"] = True
        got = generate_main_wave_signal(**args)
        self.assertEqual(got["tier"], "OBSERVATION_POOL")


    def test_missing_policy_industry_chain_blocks_confirmation(self):
        args = base_inputs()
        args.pop("industry_chain")
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["policy_industry_chain_consistent"])

    def test_cross_sector_chain_requires_authoritative_beneficiary(self):
        args = base_inputs()
        args["industry_chain"] = {"status": "AVAILABLE", "chain_alignment": "CROSS_SECTOR_REQUIRES_ISSUER_EVIDENCE"}
        args["beneficiary"]["confidence_level"] = "C_PARTIAL"
        got = generate_main_wave_signal(**args)
        self.assertNotEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertFalse(got["confirmation_gates"]["policy_industry_chain_consistent"])

    def test_cross_sector_chain_passes_only_with_authoritative_beneficiary(self):
        args = base_inputs()
        args["industry_chain"] = {"status": "AVAILABLE", "chain_alignment": "CROSS_SECTOR_REQUIRES_ISSUER_EVIDENCE"}
        got = generate_main_wave_signal(**args)
        self.assertEqual(got["tier"], "MAIN_WAVE_CONFIRMATION")
        self.assertTrue(got["confirmation_gates"]["policy_industry_chain_consistent"])


    def test_original_filing_parser_handles_accounting_parentheses_and_all_supported_units(self):
        cases = [
            ("千元", ["(42.4)", "100.0"], -42400.0),
            ("亿元", ["0.25", "0.10"], 25000000.0),
            ("百万元", ["4.24", "9.37"], 4240000.0),
            ("万元", ["4240.18", "9377.73"], 42401800.0),
            ("元", ["42401800", "93777300"], 42401800.0),
        ]
        for unit, tokens, expected in cases:
            with self.subTest(unit=unit):
                args = base_inputs()
                args["policy"]["asof_date"] = "2014-06-26"
                args["financials"]["metrics"]["profitability"]["notice_date"] = "2014-04-26"
                args["financials"]["metrics"]["cash_flow"] = {
                    "net_cash_operate": None, "ocf_yoy_pct": None,
                }
                args["beneficiary"]["evidence_records"] = [{
                    "text_extraction_status": "EXTRACTED_TEXT",
                    "published_date": "2014-04-26",
                    "financial_metric_contexts": [{
                        "label": "经营活动产生的现金流量净额",
                        "context_score": 10,
                        "unit_hint": unit,
                        "unit_hint_verified": True,
                        "numeric_column_mapping_verified": False,
                        "numeric_tokens_after_label": tokens,
                    }],
                }]
                got = generate_main_wave_signal(**args)
                self.assertIsNone(got["derived_financial_quality"]["net_cash_operate"])
                self.assertAlmostEqual(
                    got["derived_financial_quality"]["net_cash_operate_candidate"],
                    float(tokens[0].replace(",", "").replace("(", "-").replace(")", "")),
                    places=2,
                )
                self.assertEqual(
                    got["derived_financial_quality"]["net_cash_operate_status"],
                    "UNVERIFIED_COLUMN_MAPPING",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
