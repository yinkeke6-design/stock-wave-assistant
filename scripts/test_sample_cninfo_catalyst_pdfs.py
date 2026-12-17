import unittest
from scripts.sample_cninfo_catalyst_pdfs import (
    title_match, era_bucket, select_stratified, extract_fields, time_quality,
    pagination_plan, category_coverage_gate, clean_title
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

    def test_fields_keep_page_evidence(self):
        fields = extract_fields(["公告称，公司收到中标通知书，项目金额为人民币1亿元。"], "BID_WIN")
        self.assertEqual(fields["bid_stage"]["status"], "FOUND")
        self.assertEqual(fields["bid_stage"]["evidence"][0]["page"], 1)
        self.assertIn("中标通知书", fields["bid_stage"]["evidence"][0]["evidence"])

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

