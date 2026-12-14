import csv
import gzip
import json
import tempfile
import unittest
from pathlib import Path

from scripts.unified_research_engine import UnifiedResearchGateway


class UnifiedGatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.industry = self.root / "industry.csv.gz"
        self.financial = self.root / "financial.csv.gz"
        self.daily = self.root / "daily.csv.gz"
        self.news = self.root / "news"
        self.news.mkdir()
        self.linkage = self.root / "linkage.json.gz"

        with gzip.open(self.industry, "wt", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["snapshot_date", "updateDate", "code",
                "code_name", "industry", "industryClassification"])
            w.writeheader()
            w.writerow({"snapshot_date":"2024-12-31","code":"sz.000001",
                "code_name":"平安银行","industry":"银行","industryClassification":"金融业"})
            w.writerow({"snapshot_date":"2025-06-30","code":"sz.000001",
                "code_name":"平安银行","industry":"银行业","industryClassification":"金融业"})

        with gzip.open(self.financial, "wt", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["table","code","pubDate","statDate","payload_json"])
            w.writeheader()
            w.writerow({"table":"profit","code":"sz.000001","pubDate":"2025-04-30",
                "statDate":"2025-03-31","payload_json":json.dumps({"roeAvg":"3"})})
            w.writerow({"table":"profit","code":"sz.000001","pubDate":"2025-08-30",
                "statDate":"2025-06-30","payload_json":json.dumps({"roeAvg":"99"})})

        with gzip.open(self.daily, "wt", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["date","code","open","high","low","close",
                "amount","turn","pctChg","tradestatus"])
            w.writeheader()
            w.writerow({"date":"2025-04-29","code":"sz.000001","open":"10","high":"11",
                "low":"9","close":"10","amount":"100","turn":"1","pctChg":"1","tradestatus":"1"})
            w.writerow({"date":"2025-05-06","code":"sz.000001","open":"20","high":"21",
                "low":"19","close":"20","amount":"200","turn":"2","pctChg":"2","tradestatus":"1"})

        archive = {"sources":{"policy":{"payload":{"items":[
            {"title":"历史政策事件","publishedAt":"2025-04-01","summary":"可见政策"},
            {"title":"未来政策事件","publishedAt":"2025-06-01","summary":"未来不可见"}
        ]}}}}
        with gzip.open(self.news / "snapshot.json.gz", "wt", encoding="utf-8") as f:
            json.dump(archive, f, ensure_ascii=False)

        linkage = {"edges":[
            {"event_id":"old","event_date":"2025-04-01","linked_code":"sz.000001",
             "link_method":"event_sector_to_pit_industry"},
            {"event_id":"future","event_date":"2025-06-01","linked_code":"sz.000001",
             "link_method":"issuer_code_exact"}
        ]}
        with gzip.open(self.linkage, "wt", encoding="utf-8") as f:
            json.dump(linkage, f)

        self.gateway = UnifiedResearchGateway(
            data_root=self.root, industry_glob=str(self.industry),
            financial_file=str(self.financial), daily_file=str(self.daily),
            news_dir=str(self.news), linkage_file=str(self.linkage))

    def tearDown(self):
        self.tmp.cleanup()

    def test_industry_uses_latest_snapshot_not_after_asof(self):
        got = self.gateway._industry("sz.000001", __import__("datetime").date(2025, 3, 1))
        self.assertEqual(got["snapshot_date"], "2024-12-31")

    def test_financial_publication_date_blocks_future_rows(self):
        got = self.gateway._financial("sz.000001", __import__("datetime").date(2025, 5, 1))
        self.assertEqual(got["table_count"], 1)
        self.assertEqual(got["tables"]["profit"]["values"]["roeAvg"], "3")
        self.assertEqual(got["tables"]["profit"]["pubDate"], "2025-04-30")

    def test_market_data_blocks_future_trading_rows(self):
        got = self.gateway._market("sz.000001", __import__("datetime").date(2025, 5, 1))
        self.assertEqual(got["latest_trade_date"], "2025-04-29")
        self.assertEqual(got["close"], 10.0)

    def test_policy_and_issuer_edges_are_time_filtered(self):
        got = self.gateway.get_point_in_time_view("2025-05-01", "000001")
        events = got["modules"]["policy_events"]["events"]
        edges = got["modules"]["issuer_linkage"]["edges"]
        self.assertEqual([x["title"] for x in events], ["历史政策事件"])
        self.assertEqual([x["event_id"] for x in edges], ["old"])
        self.assertEqual(got["modules"]["capital_flow"]["status"], "NOT_AVAILABLE")
        self.assertEqual(got["trade_signal"], "NONE_RESEARCH_DATA_ONLY")

    def test_missing_inputs_are_not_reported_as_passed(self):
        empty = UnifiedResearchGateway(data_root=self.root)
        got = empty.get_point_in_time_view("2025-05-01", "000001")
        self.assertEqual(got["overall_status"], "NOT_AVAILABLE")
        for key in ("industry_snapshot", "financial_pit", "market_state"):
            self.assertEqual(got["modules"][key]["status"], "NOT_AVAILABLE")


if __name__ == "__main__":
    unittest.main()
