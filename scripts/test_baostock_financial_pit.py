import unittest
from scripts.probe_baostock_financial_pit import latest_published_statement

class FinancialPitTests(unittest.TestCase):
    def test_never_uses_unpublished_future_report(self):
        rows=[
            {"pubDate":"2025-04-20","statDate":"2025-03-31","eps":"0.2"},
            {"pubDate":"2025-08-18","statDate":"2025-06-30","eps":"0.4"},
            {"pubDate":"2025-10-25","statDate":"2025-09-30","eps":"0.6"},
        ]
        selected=latest_published_statement(rows,"2025-09-01")
        self.assertEqual(selected["statDate"],"2025-06-30")
        self.assertEqual(selected["pubDate"],"2025-08-18")

    def test_no_statement_before_first_publication(self):
        self.assertIsNone(latest_published_statement(
            [{"pubDate":"2025-04-20","statDate":"2025-03-31"}],"2025-04-19"))

    def test_restatement_uses_latest_version_known_at_event_date(self):
        rows=[
            {"pubDate":"2025-04-20","statDate":"2024-12-31","eps":"1.0"},
            {"pubDate":"2025-05-02","statDate":"2024-12-31","eps":"0.8"},
        ]
        selected=latest_published_statement(rows,"2025-04-30")
        self.assertEqual(selected["eps"],"1.0")

if __name__=="__main__": unittest.main()
