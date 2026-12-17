import unittest
from scripts.research_mainwave_drivers import FEATURES, ERAS

class DriverResearchTests(unittest.TestCase):
    def test_feature_set_covers_price_flow_and_market_context(self):
        self.assertIn("ret60_pct", FEATURES)
        self.assertIn("amount_ratio_5_20", FEATURES)
        self.assertIn("market_breadth60", FEATURES)
        self.assertIn("range_compression_20_120", FEATURES)

    def test_eras_cover_requested_history_without_overlap(self):
        years=[]
        for a,b,_ in ERAS:
            years.extend(range(a,b+1))
        self.assertEqual(len(years),len(set(years)))
        self.assertEqual(min(years),1991)
        self.assertEqual(max(years),2026)

if __name__=="__main__":unittest.main()
