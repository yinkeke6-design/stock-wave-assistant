import unittest
from scripts.sample_cninfo_catalyst_pdfs import (
    title_match, era_bucket, select_stratified, extract_fields, time_quality,
    pagination_plan, category_coverage_gate, clean_title, semantic_stage_candidate
)

class TestCNINFOPDFSample(unittest.TestCase):
    def test_title_categories_are_conservative(self):
        self.assertTrue(title_match("BID_WIN", "关于项目中标的公告"))
        self.assertFalse(title_match("BID_WIN", "关于召开项目说明会的通知"))
        self.assertTrue(title_match("EARNINGS_FORECAST", "2025年度业绩预告"))
        self.assertFalse(title_match("EARNINGS_FORECAST", "业绩说明会预告"))
        self.assertFalse(title_match("ORDER_CONTRACT", "北京市某律师事务所关于公司签署重大合同之法律意见书"))
        self.assertTrue(title_match("ORDER_CONTRACT", "关于签署重大合同的公告"))

    def test_html_title_normalization(self):
        self.assertEqual(clean_title("关于<em>重大合同</em>的公告"), "关于重大合同的公告")
        self.assertTrue(title_match("ORDER_CONTRACT", "关于签订<em>重大合同</em>的公告"))

    def test_era_buckets(self):
        self.assertEqual(era_bucket(2012), "2012-2016")
        self.assertEqual(era_bucket(2018), "2018-2020")
        self.assertEqual(era_bucket(2026), "2022-2026")

    def test_stratified_sample_cap(self):
        rows = [{"kind":"BID_WIN","era":"2018-2020","exchange":"sse",
                 "announcement_id":str(i),"pdf_path":f"{i}.pdf"} for i in range(5)]
        chosen, counts = select_stratified(rows)
        self.assertEqual(counts["BID_WIN/2018-2020/sse"], 5)
        self.assertEqual(len(chosen), 2)

    def test_forecast_reference_to_future_report_is_not_formal_report(self):
        text = ("2012年半年度业绩预告。公司预计本期净利润同比下降。"
                "具体财务数据将在公司2012年半年度报告中详细披露。")
        result = semantic_stage_candidate(text, "EARNINGS_FORECAST")
        self.assertEqual(result["label"], "FIRST_FORECAST")

    def test_formal_report_title_is_formal_report(self):
        text = ("2024年年度报告\n公司董事会及全体董事保证本报告内容真实、准确、完整。"
                "本报告期公司实现营业收入。")
        result = semantic_stage_candidate(text, "EARNINGS_FORECAST")
        self.assertEqual(result["label"], "FORMAL_REPORT")

    def test_forecast_revision_title_precedes_forecast_reference(self):
        text = ("2019年度业绩预告更正公告\n公司对前次业绩预告进行修正。"
                "具体财务数据以年度报告为准。")
        result = semantic_stage_candidate(text, "EARNINGS_FORECAST")
        self.assertEqual(result["label"], "FORECAST_REVISION")

    def test_fields_keep_page_evidence(self):
        fields = extract_fields(["公告称，公司收到中标通知书，项目金额为人民币1亿元。"], "BID_WIN")
        self.assertEqual(fields["bid_stage"]["status"], "FOUND")
        self.assertEqual(fields["bid_stage"]["evidence"][0]["page"], 1)
        self.assertIn("中标通知书", fields["bid_stage"]["evidence"][0]["evidence"])

    def test_contract_performance_term_synonyms(self):
        order = extract_fields(["合同履行期为项目验收后两年，交货时间另行约定。"], "ORDER_CONTRACT")
        bid = extract_fields(["项目供货期为合同签订后六个月。"], "BID_WIN")
        self.assertEqual(order["performance_term"]["status"], "FOUND")
        self.assertEqual(bid["performance_term"]["status"], "FOUND")

    def test_bid_stage_distinguishes_prequalification_and_formal_notice(self):
        pre = semantic_stage_candidate("公司被确定为本项目中标第一候选人，尚未收到中标通知书。", "BID_WIN")
        formal = semantic_stage_candidate("公司于近日收到招标人发来的《中标通知书》。", "BID_WIN")
        self.assertEqual(pre["label"], "PREQUALIFIED_CANDIDATE")
        self.assertEqual(formal["label"], "FORMAL_AWARD_NOTICE")
        self.assertEqual(formal["confidence"], "LOW_RULE_BASED_NOT_GOLD")

    def test_award_notice_mention_without_receipt_is_not_formal_award(self):
        text = ("该项目目前处于预中标公示阶段，公司能否获得此次招标的"
                "《中标通知书》尚存在不确定性。")
        result = semantic_stage_candidate(text, "BID_WIN")
        self.assertEqual(result["label"], "PREQUALIFIED_CANDIDATE")

    def test_order_contract_distinguishes_framework_from_signed_contract(self):
        framework = semantic_stage_candidate("本次为框架招标，具体金额以实际签署合同为准。", "ORDER_CONTRACT")
        signed = semantic_stage_candidate("公司与客户签署了重大合同，合同金额为人民币1亿元。", "ORDER_CONTRACT")
        self.assertEqual(framework["label"], "FRAMEWORK_ONLY")
        self.assertEqual(signed["label"], "MATERIAL_CONTRACT_SIGNED")

    def test_negated_contract_signing_is_not_labeled_as_executed(self):
        not_signed = semantic_stage_candidate("项目已中标，但截至公告日尚未签署正式合同。", "BID_WIN")
        not_yet = semantic_stage_candidate("截至公告日，公司尚未与客户签订合同。", "ORDER_CONTRACT")
        signed = semantic_stage_candidate("公司已与客户签订正式合同。", "ORDER_CONTRACT")
        self.assertEqual(not_signed["label"], "UNCERTAIN")
        self.assertEqual(not_yet["label"], "UNCERTAIN")
        self.assertEqual(signed["label"], "MATERIAL_CONTRACT_SIGNED")

    def test_formal_award_notice_precedes_unsigned_contract_mention(self):
        result = semantic_stage_candidate(
            "公司已收到《中标通知书》，但项目尚未签订正式合同。", "BID_WIN")
        self.assertEqual(result["label"], "FORMAL_AWARD_NOTICE")

    def test_contract_amount_alone_does_not_prove_signed_contract(self):
        result = semantic_stage_candidate("项目合同金额约为人民币2亿元。", "ORDER_CONTRACT")
        self.assertEqual(result["label"], "UNCERTAIN")

    def test_future_contract_plan_is_not_misclassified_as_signed(self):
        text = ("截至本公告日，该项目尚未签署正式合同。"
                "本公司将根据实际情况履行后续组建项目公司及签署项目合同等信息披露义务。")
        bid = semantic_stage_candidate(text, "BID_WIN")
        order = semantic_stage_candidate(text, "ORDER_CONTRACT")
        reverse_negation = semantic_stage_candidate("合同截至公告日尚未签署。", "ORDER_CONTRACT")
        self.assertEqual(bid["label"], "UNCERTAIN")
        self.assertEqual(order["label"], "UNCERTAIN")
        self.assertEqual(reverse_negation["label"], "UNCERTAIN")

    def test_boilerplate_termination_right_is_not_actual_termination(self):
        boilerplate = semantic_stage_candidate(
            "如乙方违约，甲方有权解除合同并要求赔偿。", "ORDER_CONTRACT")
        actual = semantic_stage_candidate(
            "公司决定终止合同，并已向交易对方发出终止通知。", "ORDER_CONTRACT")
        self.assertEqual(boilerplate["label"], "UNCERTAIN")
        self.assertEqual(actual["label"], "CONTRACT_CHANGE_OR_TERMINATION")


    def test_later_signed_contract_outranks_earlier_bid_mention(self):
        bid = semantic_stage_candidate(
            "公司已收到中标通知书，并已与客户签署正式合同。", "BID_WIN")
        order = semantic_stage_candidate(
            "公司中标后已与客户签订正式合同，合同金额明确。", "ORDER_CONTRACT")
        self.assertEqual(bid["label"], "CONTRACT_SIGNED_AFTER_AWARD")
        self.assertEqual(order["label"], "MATERIAL_CONTRACT_SIGNED")

    def test_bid_mention_without_signed_contract_remains_bid_related(self):
        result = semantic_stage_candidate(
            "公司已收到中标通知书，项目合同尚待后续签署。", "ORDER_CONTRACT")
        self.assertEqual(result["label"], "BID_RELATED_NOT_CONTRACT")

    def test_earnings_revision_precedes_first_forecast(self):
        result = semantic_stage_candidate("关于2025年度业绩预告修正公告。", "EARNINGS_FORECAST")
        self.assertEqual(result["label"], "FORECAST_REVISION")

    def test_earnings_forecast_extracts_separate_profit_basis_and_reason(self):
        page = (
            "预计归属于上市公司股东的净利润为1,000万元至1,200万元；"
            "扣除非经常性损益后的净利润为800万元至900万元。"
            "同比增长20%至30%。业绩变动主要原因是产品价格上涨。"
            "本次预计数据未经注册会计师审计。"
        )
        fields = extract_fields([page], "EARNINGS_FORECAST")
        for name in ("forecast_net_profit", "forecast_deducted_profit",
                     "forecast_yoy_context", "forecast_reason", "forecast_audit_status"):
            with self.subTest(field=name):
                self.assertEqual(fields[name]["status"], "FOUND")
                self.assertEqual(fields[name]["evidence"][0]["page"], 1)
        self.assertIn("1,000万元", fields["forecast_net_profit"]["evidence"][0]["evidence"])
        self.assertIn("800万元", fields["forecast_deducted_profit"]["evidence"][0]["evidence"])

    def test_earnings_forecast_extracts_table_yoy_and_pre_audit_variants(self):
        page = (
            "一、预计的业绩情况\\n"
            "归属于上市公司股东的净利润 盈利：4,300万元—5,200万元\\n"
            "比上年同期下降：63.09%至55.37%。\\n"
            "扣除非经常性损益后的净利润 盈利：3,800万元—4,500万元。\\n"
            "本次业绩预告未经注册会计师预审计。\\n"
            "三、业绩变动原因说明\\n"
            "产品售价下降，原材料成本上涨，导致毛利率下降。\\n"
            "四、其他说明事项\\n"
            "最终数据以正式报告为准。"
        )
        fields = extract_fields([page], "EARNINGS_FORECAST")
        self.assertIn("4,300万元", fields["forecast_net_profit"]["evidence"][0]["evidence"])
        self.assertIn("3,800万元", fields["forecast_deducted_profit"]["evidence"][0]["evidence"])
        self.assertIn("比上年同期下降", fields["forecast_yoy_context"]["evidence"][0]["evidence"])
        self.assertIn("未经注册会计师预审计", fields["forecast_audit_status"]["evidence"][0]["evidence"])
        reason = fields["forecast_reason"]["evidence"][0]["evidence"]
        self.assertIn("产品售价下降", reason)
        self.assertNotIn("四、其他说明事项", reason)

    def test_earnings_forecast_does_not_invent_missing_profit_basis(self):
        fields = extract_fields(["公司预计业绩同比增长，但未披露扣非净利润。"], "EARNINGS_FORECAST")
        self.assertEqual(fields["forecast_net_profit"]["status"], "NOT_FOUND_IN_EXTRACTED_TEXT")
        self.assertEqual(fields["forecast_deducted_profit"]["status"], "NOT_FOUND_IN_EXTRACTED_TEXT")

    def test_time_precision_not_inferred(self):
        iso, quality = time_quality(1483200000000)
        self.assertEqual(quality, "DATE_ONLY")
        self.assertTrue(iso.startswith("2017-01-01"))

    def test_pagination_uses_count_when_server_underreports_pages(self):
        total, server, expected, planned, uncapped = pagination_plan(
            {"totalAnnouncement":832,"totalpages":27})
        self.assertEqual((total,server,expected,planned,uncapped),(832,27,28,28,True))

    def test_pagination_cap_is_explicit(self):
        total, server, expected, planned, uncapped = pagination_plan(
            {"totalAnnouncement":1200,"totalpages":20}, max_pages=32)
        self.assertEqual(expected,40)
        self.assertEqual(planned,32)
        self.assertFalse(uncapped)

    def test_zero_category_blocks_sampling(self):
        candidates=[{"kind":"BID_WIN"}]
        audits=[{"kind":"BID_WIN","total_hits":1,"pagination_complete":True}]
        gate=category_coverage_gate(candidates,audits)
        self.assertEqual(gate["BID_WIN"]["status"],"PASS")
        self.assertEqual(gate["ORDER_CONTRACT"]["status"],"BLOCKED")
        self.assertEqual(gate["EARNINGS_FORECAST"]["status"],"BLOCKED")

    def test_incomplete_nonempty_query_blocks_category(self):
        candidates=[{"kind":"ORDER_CONTRACT"}]
        audits=[{"kind":"ORDER_CONTRACT","total_hits":60,"pagination_complete":False}]
        gate=category_coverage_gate(candidates,audits)
        self.assertEqual(gate["ORDER_CONTRACT"]["status"],"BLOCKED")

if __name__ == "__main__":
    unittest.main()

