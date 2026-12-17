import unittest
from scripts.sample_cninfo_catalyst_pdfs import (
    title_match, era_bucket, select_stratified, extract_fields, time_quality
)

class TestCNINFOPDFSample(unittest.TestCase):
    def test_title_categories_are_conservative(self):
        self.assertTrue(title_match("BID_WIN", "关于项目中标的公告"))
        self.assertFalse(title_match("BID_WIN", "关于召开中标项目说明会的通知"))
        self.assertTrue(title_match("EARNINGS_FORECAST", "2025年度业绩预告"))
        self.assertFalse(title_match("EARNINGS_FORECAST", "业绩说明会预告"))

    def test_era_buckets(self):
        self.assertEqual(era_bucket(2012), "2012-2016")
        self.assertEqual(era_bucket(2018), "2018-2020")
        self.assertEqual(era_bucket(2026), "2022-2026")

    def test_stratified_sample_cap(self):
        rows = []
        for i in range(5):
            rows.append({"kind":"BID_WIN","era":"2018-2020","exchange":"sse",
                         "announcement_id":str(i),"pdf_path":f"{i}.pdf"})
        chosen, counts = select_stratified(rows)
        self.assertEqual(counts["BID_WIN/2018-2020/sse"], 5)
        self.assertEqual(len(chosen), 2)

    def test_fields_keep_page_evidence(self):
        fields = extract_fields(["公告称，公司收到中标通知书，项目金额为人民币1亿元。"], "BID_WIN")
        self.assertEqual(fields["bid_stage"]["status"], "FOUND")
        self.assertEqual(fields["bid_stage"]["evidence"][0]["page"], 1)
        self.assertIn("中标通知书", fields["bid_stage"]["evidence"][0]["evidence"])

    def test_time_precision_not_inferred(self):
        iso, quality = time_quality(1483228800000)
        self.assertEqual(quality, "DATE_ONLY")
        self.assertTrue(iso.startswith("2017-01-01"))

if __name__ == "__main__":
    unittest.main()
