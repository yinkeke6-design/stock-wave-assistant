import sys
import types
import unittest
from unittest.mock import patch

from scripts.mainwave.baostock_financial_pit import query_baostock_pit_supplement

class FakeResult:
    error_code = "0"
    error_msg = ""
    def __init__(self, rows):
        self.fields = list(rows[0]) if rows else ["code", "pubDate", "statDate"]
        self.rows = rows
        self.index = 0
    def next(self):
        self.index += 1
        return self.index <= len(self.rows)
    def get_row_data(self):
        return list(self.rows[self.index - 1].values())

class BaoStockPITSupplementTests(unittest.TestCase):
    def test_only_published_rows_are_selected_and_metrics_are_mapped(self):
        rows_by_method = {
            "query_profit_data": [{"code":"sz.002594","pubDate":"2012-04-26","statDate":"2012-03-31","roeAvg":"0.001279","gpMargin":"0.174024"}],
            "query_growth_data": [{"code":"sz.002594","pubDate":"2012-04-26","statDate":"2012-03-31","YOYPNI":"-0.898628"}],
            "query_operation_data": [{"code":"sz.002594","pubDate":"2012-04-26","statDate":"2012-03-31","INVTurnRatio":"1.403858","NRTurnRatio":"2.321965","AssetTurnRatio":"0.177897"}],
            "query_balance_data": [{"code":"sz.002594","pubDate":"2012-04-26","statDate":"2012-03-31","liabilityToAsset":"0.637297","currentRatio":"0.625781","quickRatio":"0.415301","cashRatio":"0.139285"}],
            "query_cash_flow_data": [{"code":"sz.002594","pubDate":"2012-04-26","statDate":"2012-03-31","CFOToOR":"0.269386"}],
        }
        fake = types.SimpleNamespace(login=lambda: types.SimpleNamespace(error_code="0"), logout=lambda: None)
        for method, rows in rows_by_method.items():
            setattr(fake, method, lambda _rows=rows, **kwargs: FakeResult(_rows))
        with patch.dict(sys.modules, {"baostock": fake}):
            got = query_baostock_pit_supplement("sz.002594", "2012-07-09")
        self.assertEqual(got["status"], "PARTIAL")
        self.assertEqual(got["table_count"], 5)
        self.assertAlmostEqual(got["mapped_metrics"]["gross_margin_pct"], 17.4024, places=3)
        self.assertAlmostEqual(got["mapped_metrics"]["parent_net_profit_yoy_pct"], -89.8628, places=3)
        self.assertAlmostEqual(got["mapped_metrics"]["debt_to_asset_pct"], 63.7297, places=3)
        self.assertAlmostEqual(got["mapped_metrics"]["ocf_to_revenue"], 0.269386, places=6)
        self.assertTrue(any("not complete raw" in x for x in got["limitations"]))

if __name__ == "__main__":
    unittest.main()
