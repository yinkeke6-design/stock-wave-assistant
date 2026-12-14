import unittest
from scripts.join_main_wave_financial_pit import latest_asof,enrich

class FinancialLinkageTests(unittest.TestCase):
    def test_uses_latest_report_published_before_event(self):
        rows=[
          {"pubDate":"2025-04-20","statDate":"2025-03-31","values":{"YOYNI":"0.1"}},
          {"pubDate":"2025-08-20","statDate":"2025-06-30","values":{"YOYNI":"0.2"}},
          {"pubDate":"2025-10-25","statDate":"2025-09-30","values":{"YOYNI":"0.3"}},
        ]
        chosen=latest_asof(rows,"2025-09-01")
        self.assertEqual(chosen["statDate"],"2025-06-30")
        self.assertEqual(chosen["pubDate"],"2025-08-20")

    def test_same_day_publication_is_allowed_but_future_is_not(self):
        rows=[
          {"pubDate":"2026-12-01","statDate":"2026-09-30","values":{"YOYNI":"0.2"}},
          {"pubDate":"2026-12-03","statDate":"2026-09-30","values":{"YOYNI":"0.4"}},
        ]
        self.assertEqual(latest_asof(rows,"2026-12-02")["pubDate"],"2026-12-01")

    def test_company_edge_receives_per_table_pit_records(self):
        linkage={"summary":{"events":1},"edges":[{"event_date":"2026-12-02","linked_code":"sh.600000"}]}
        fin={"sh.600000":{
          "profit":[{"pubDate":"2026-10-30","statDate":"2026-09-30","values":{"epsTTM":"1"}}],
          "growth":[{"pubDate":"2026-10-30","statDate":"2026-09-30","values":{"YOYNI":"0.2"}}]}}
        edges,coverage,ages=enrich(linkage,fin)
        pit=edges[0]["financial_pit"]
        self.assertEqual(pit["table_count"],2)
        self.assertFalse(pit["all_five_tables_available"])
        self.assertEqual(pit["tables"]["profit"]["pubDate"],"2026-10-30")
        self.assertEqual(coverage["growth"],1)

if __name__=="__main__": unittest.main()
