import unittest
from unittest.mock import patch
from scripts.mainwave.fetch_cninfo_fulltext import fetch_pdf, extract_pdf, collect

class FullTextFetchTests(unittest.TestCase):
    def test_rejects_non_cninfo_hosts_before_network(self):
        with self.assertRaisesRegex(ValueError,"URL_NOT_ALLOWLISTED"):
            fetch_pdf("https://example.com/a.pdf")

    def test_rejects_non_pdf_response(self):
        class Response:
            content=b"not a pdf"
            def raise_for_status(self): pass
        with patch("scripts.mainwave.fetch_cninfo_fulltext.requests.get",return_value=Response()):
            with self.assertRaisesRegex(ValueError,"RESPONSE_NOT_PDF"):
                fetch_pdf("https://static.cninfo.com.cn/finalpage/2017-03-02/1203122414.PDF")

    def test_collect_records_failure_without_inventing_text(self):
        with patch("scripts.mainwave.fetch_cninfo_fulltext.fetch_pdf",side_effect=OSError("offline")):
            result=collect([{"id":"x","date":"2020-01-01","url":"https://static.cninfo.com.cn/a.PDF","priority":"test"}],0)
        self.assertEqual(result["summary"]["failed"],1)
        self.assertEqual(result["documents"][0]["status"],"FETCH_OR_PARSE_FAILED")
        self.assertNotIn("text",result["documents"][0])

    def test_extract_pdf_preserves_page_numbers(self):
        import fitz
        doc=fitz.open()
        page=doc.new_page()
        page.insert_text((72,72),"Evidence on page one")
        data=doc.tobytes()
        parsed=extract_pdf(data)
        self.assertEqual(parsed["page_count"],1)
        self.assertEqual(parsed["pages"][0]["page"],1)
        self.assertIn("Evidence on page one",parsed["text"])

if __name__=="__main__": unittest.main()
