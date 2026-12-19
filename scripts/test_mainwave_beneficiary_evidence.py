#!/usr/bin/env python3
"""Regression tests: issuer announcement titles alone are not beneficiary proof.

The historical PIT recheck now inspects several dated periodic reports, not just one.
"""
# Kept in the dedicated evidence-gate CI path.
from __future__ import annotations

import unittest

from mainwave.beneficiary_evidence import _classify_beneficiary_evidence, _find_financial_metric_contexts, _find_order_context_hits, _periodic_report_rank, _select_cninfo_fulltext_candidates, _select_best_pdf_text, _clean_pdf_text, _count_cjk_chars, _extract_report_period


class BeneficiaryEvidenceClassificationTests(unittest.TestCase):
    def test_financial_statement_reports_rank_ahead_of_prospectus_summaries(self):
        self.assertLess(_periodic_report_rank("2012年第一季度报告全文"), _periodic_report_rank("公开发行2011年公司债券募集说明书摘要"))
        self.assertLess(_periodic_report_rank("2023年年度报告"), _periodic_report_rank("招股说明书"))

    def test_fulltext_selection_inspects_multiple_pit_periodic_reports(self):
        candidates = [
            {"title": "关于为先进封装子公司提供担保的公告", "url": "keyword.pdf", "is_periodic": False},
            {"title": "2014年第一季度报告", "url": "q1.pdf", "is_periodic": True},
            {"title": "2013年年度报告", "url": "annual.pdf", "is_periodic": True},
            {"title": "2013年年度报告摘要", "url": "annual-summary.pdf", "is_periodic": True},
            {"title": "2013年第三季度报告", "url": "q3.pdf", "is_periodic": True},
            {"title": "公开发行公司债券募集说明书", "url": "prospectus.pdf", "is_periodic": True},
        ]
        selected = _select_cninfo_fulltext_candidates(candidates, max_fulltext_pdfs=4)
        self.assertEqual([x["url"] for x in selected],
                         ["keyword.pdf", "q1.pdf", "annual.pdf", "q3.pdf"])
        self.assertEqual(len(_select_cninfo_fulltext_candidates(candidates, max_fulltext_pdfs=2)), 2)
        # Default PIT review should not silently stop after four filings when more are available.
        self.assertEqual(len(_select_cninfo_fulltext_candidates(candidates)), len(candidates))

    def test_pdf_extractor_prefers_text_with_more_financial_labels(self):
        ghostscript_text = "封装测试半导体" * 40
        poppler_text = (
            "营业收入 营业成本 归属于上市公司股东的净利润 "
            "加权平均净资产收益率 经营活动产生的现金流量净额 " + "封装测试" * 20
        )
        mupdf_text = (
            "营业收入 营业成本 归属于上市公司股东的净利润 "
            "加权平均净资产收益率 经营活动产生的现金流量净额 "
            "存货 应收账款 流动资产合计 流动负债合计 " + "封装测试" * 30
        )
        backend, selected = _select_best_pdf_text([
            ("ghostscript_txtwrite", ghostscript_text),
            ("pdftotext_layout", poppler_text),
            ("mupdf_text", mupdf_text),
        ])
        self.assertEqual(backend, "mupdf_text")
        self.assertIn("加权平均净资产收益率", selected)
        self.assertIn("流动资产合计", selected)

    def test_pdf_text_quality_normalizes_split_labels_and_counts_cjk(self):
        backend, selected = _select_best_pdf_text([
            ("ascii_noise", "A" * 5000),
            ("cjk_filing", "營業 收入 " + "财务报表数据" * 80),
        ])
        self.assertEqual(backend, "cjk_filing")
        self.assertIn("營業", selected)

    def test_pdf_cleanup_counts_real_chinese_and_extracts_report_period(self):
        raw = "Page 1\n2014 年第一季度报告\n营业收入 100.00\n" + "长电科技半导体封装测试" * 20
        cleaned = _clean_pdf_text(raw)
        self.assertNotIn("Page 1", cleaned)
        self.assertGreaterEqual(_count_cjk_chars(cleaned), 80)
        self.assertEqual(_extract_report_period(cleaned), "2014 年第一季度")

    def test_pdf_cleanup_does_not_count_ascii_digits_as_chinese(self):
        self.assertEqual(_count_cjk_chars("2014 123456 \\u4e00"), 0)

    def test_financial_metric_context_picker_prefers_balance_sheet_table_over_narrative(self):
        text = (
            "公司持续加强存货管理，存货周转效率有所改善。"
            "合并资产负债表 单位：元 本报告期末 上年度末 存货 100.00 80.00 "
            "其他流动资产 5.00 流动资产合计 300.00 250.00 "
            "母公司资产负债表"
        )
        item = next(x for x in _find_financial_metric_contexts(text) if x["label"] == "存货")
        self.assertEqual(item["unit_hint"], "元")
        self.assertGreaterEqual(item["context_score"], 3)
        self.assertIn("100.00", item["numeric_tokens_after_label"])
        self.assertTrue(item["has_parent_company_columns"])

    def test_financial_unit_verification_rejects_parent_company_and_accepts_consolidated_cashflow(self):
        parent_text = (
            "母公司现金流量表 单位：万元 项目 本期金额 上期金额 "
            "经营活动产生的现金流量净额 100.00 80.00"
        )
        parent = next(
            x for x in _find_financial_metric_contexts(parent_text)
            if x["label"] == "经营活动产生的现金流量净额"
        )
        self.assertEqual(parent["section_hint"], "母公司现金流量表")
        self.assertFalse(parent["unit_hint_verified"])

        consolidated_text = (
            "合并现金流量表 单位：万元 项目 本期金额 上期金额 "
            "经营活动产生的现金流量净额 100.00 80.00"
        )
        consolidated = next(
            x for x in _find_financial_metric_contexts(consolidated_text)
            if x["label"] == "经营活动产生的现金流量净额"
        )
        self.assertEqual(consolidated["section_hint"], "合并现金流量表")
        self.assertFalse(consolidated["unit_hint_verified"])
        self.assertEqual(
            consolidated["unit_hint_verification_status"],
            "UNVERIFIED_FLAT_TEXT_NO_TABLE_BOUNDARY",
        )
        self.assertFalse(consolidated["numeric_column_mapping_verified"])

    def test_financial_metric_contexts_keep_original_text_around_statement_labels(self):
        text = "主要会计数据：营业收入 12,345万元；归属于上市公司股东的净利润 1,234万元；经营活动产生的现金流量净额 456万元。"
        contexts = {x["label"]: x["context"] for x in _find_financial_metric_contexts(text)}
        self.assertIn("12,345万元", contexts["营业收入"])
        self.assertIn("1,234万元", contexts["归属于上市公司股东的净利润"])
        self.assertIn("456万元", contexts["经营活动产生的现金流量净额"])

    def test_chinese_financial_labels_after_chinese_text_are_not_dropped(self):
        text = (
            "主要会计数据年初至报告期末归属于上市公司股东的净利润 "
            "1,362,745.35 1,136,961.76 19.86% "
            "加权平均净资产收益率 0.06 0.05 "
            "经营活动产生的现金流量净额 42,401,828.02 93,777,263.95 -54.78% "
            "合并利润表 单位：元 营业总收入 1,309,474,827.49 1,123,725,073.41 "
            "其中：营业收入 1,309,474,827.49 1,123,725,073.41 "
            "合并资产负债表 流动负债合计 3,938,396,833.98 3,937,702,525.18 "
            "负债合计 5,429,257,029.14 4,942,630,188.58"
        )
        contexts = {x["label"]: x for x in _find_financial_metric_contexts(text)}
        self.assertIn("1,362,745.35", contexts["归属于上市公司股东的净利润"]["numeric_tokens_after_label"])
        self.assertIn("0.06", contexts["加权平均净资产收益率"]["numeric_tokens_after_label"])
        self.assertIn("42,401,828.02", contexts["经营活动产生的现金流量净额"]["numeric_tokens_after_label"])
        self.assertEqual(contexts["营业收入"]["numeric_tokens_after_label"][:2],
                         ["1,309,474,827.49", "1,123,725,073.41"])
        self.assertEqual(contexts["负债合计"]["numeric_tokens_after_label"][:2],
                         ["5,429,257,029.14", "4,942,630,188.58"])

    def test_financial_contexts_respect_exact_labels_units_and_consolidated_columns(self):
        text = (
            "营业收入约11,734百万元人民币。"
            "合并资产负债表 单位：千元 项目 期末余额 年初余额 合并 母公司 合并 母公司 "
            "存货 7,212,189 436,054 6,595,797 424,586 "
            "流动负债合计 34,265,400 11,631,451 "
            "负债合计 50,000,000 48,000,000 "
            "归属于上市公司股东的净利 润 27,040 266,741 -89.86%"
        )
        contexts = _find_financial_metric_contexts(text)
        by_label = {x["label"]: x for x in contexts}
        self.assertIsNone(by_label["营业收入"]["unit_hint"])
        self.assertEqual(by_label["归属于上市公司股东的净利润"]["numeric_tokens_after_label"][:2],
                         ["27,040", "266,741"])
        self.assertTrue(by_label["存货"]["has_parent_company_columns"])
        self.assertEqual(by_label["存货"]["numeric_tokens_after_label"][:4],
                         ["7,212,189", "436,054", "6,595,797", "424,586"])
        self.assertEqual(by_label["负债合计"]["numeric_tokens_after_label"][:2],
                         ["50,000,000", "48,000,000"])

    def test_keyword_announcement_title_and_periodic_report_do_not_prove_direct_business(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_order_activity_match=False,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=False,
            has_filing_kw_match=True,
            has_fulltext_body_match=False,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("PRODUCT_TECH_RELATED", "C_PARTIAL"))

    def test_dated_report_body_keyword_match_can_support_direct_business(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_order_activity_match=False,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=True,
            has_filing_kw_match=False,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("DIRECT_BUSINESS", "B_AUTHORITATIVE"))

    def test_project_amount_is_not_misclassified_as_customer_order(self):
        project_only = _find_order_context_hits(
            "芯片封装项目金额18010万元，项目已完工。",
            ["芯片", "封装"],
        )
        self.assertEqual(project_only, [])
        disclosed_order = _find_order_context_hits(
            "Bumping产销量大幅增加主要系报告期内订单增加，产能利用率提高所致。",
            ["Bumping", "芯片"],
        )
        self.assertEqual(len(disclosed_order), 1)
        self.assertIn("订单增加", disclosed_order[0]["order_term_hits"])
        self.assertEqual(disclosed_order[0]["evidence_type"], "ORDER_ACTIVITY_TREND")

    def test_order_requires_verified_order_context(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=True,
            has_order_activity_match=False,
            has_periodic_report_pit=False,
            has_periodic_report_body_match=False,
            has_filing_kw_match=True,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("DISCLOSED_ORDER", "B_AUTHORITATIVE"))


    def test_order_activity_trend_is_not_mislabeled_as_a_customer_contract(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_order_activity_match=True,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=False,
            has_filing_kw_match=False,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("ORDER_ACTIVITY_DISCLOSED", "B_BUSINESS_ACTIVITY"))

    def test_nonperiodic_filing_body_match_is_not_upgraded_by_unrelated_periodic_report(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_order_activity_match=False,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=False,
            has_filing_kw_match=True,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("PRODUCT_TECH_RELATED", "C_PARTIAL"))



    def test_selects_material_financing_and_project_notices_without_policy_keyword(self):
        candidates = [
            {"title": "关于公司非公开发行A股股票预案的公告",
             "url": "placement.pdf", "is_periodic": False,
             "is_material_event": True, "published_date": "2013-11-28"},
            {"title": "关于为先进封装子公司提供担保的公告",
             "url": "guarantee.pdf", "is_periodic": False,
             "is_material_event": False, "published_date": "2013-10-30"},
            {"title": "2013年第三季度报告", "url": "q3.pdf", "is_periodic": True},
            {"title": "2013年半年度报告", "url": "h1.pdf", "is_periodic": True},
        ]
        selected = _select_cninfo_fulltext_candidates(candidates, max_fulltext_pdfs=3)
        self.assertEqual([x["url"] for x in selected],
                         ["placement.pdf", "guarantee.pdf", "q3.pdf"])
        self.assertEqual(selected[0]["url"], "placement.pdf")


if __name__ == "__main__":
    unittest.main(verbosity=2)
