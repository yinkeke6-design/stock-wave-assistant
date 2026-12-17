import unittest
from pathlib import Path
from scripts.discover_main_wave_events import deduplicate, summarize


class MainWaveDiscoveryTests(unittest.TestCase):
    def test_deduplicate_keeps_first_event_per_cooldown(self):
        rows = [
            {"code": "A", "rn": 10},
            {"code": "A", "rn": 80},
            {"code": "A", "rn": 131},
            {"code": "B", "rn": 12},
        ]
        got = deduplicate(rows, cooldown=120)
        self.assertEqual([(x["code"], x["rn"]) for x in got],
                         [("A", 10), ("A", 131), ("B", 12)])

    def test_st_filter_does_not_remove_forward_history_rows(self):
        source = Path(__file__).with_name('discover_main_wave_events.py').read_text(encoding='utf-8')
        bars_sql = source.split('CREATE TEMP TABLE bars AS', 1)[1].split('CREATE TEMP TABLE indexed AS', 1)[0]
        candidate_sql = source.split('CREATE TEMP TABLE candidates AS', 1)[1].split('rows = con.execute', 1)[0]
        self.assertNotIn("NOT IN ('1','TRUE','T','Y','YES')", bars_sql)
        self.assertIn("coalesce(st,'') NOT IN ('1','TRUE','T','Y','YES')", candidate_sql)


    def test_incomplete_forward_windows_are_retained_not_filtered(self):
        source = Path(__file__).with_name('discover_main_wave_events.py').read_text(encoding='utf-8')
        candidate_sql = source.split('CREATE TEMP TABLE candidates AS', 1)[1].split('rows = con.execute', 1)[0]
        select_sql = source.split('rows = con.execute', 1)[1].split('fetchall()', 1)[0]
        self.assertNotIn("future_n60=60", candidate_sql)
        self.assertIn("future_n60, future_n120, future_n180, future_n250", select_sql)
        self.assertIn("CASE WHEN future_n60=60", select_sql)
        self.assertIn("CASE WHEN future_n120=120", select_sql)
        self.assertIn("CASE WHEN future_n180=180", select_sql)
        self.assertIn("CASE WHEN future_n250=250", select_sql)

    def test_summary_counts_unique_stocks_and_thresholds(self):
        rows = [
            {"code": "A", "signal_date": "2018-01-01", "future_return_60d": 55,
             "future_return_120d": 90, "future_return_180d": 110, "future_return_250d": 160},
            {"code": "B", "signal_date": "2021-03-01", "future_return_60d": 10,
             "future_return_120d": 40, "future_return_180d": 70, "future_return_250d": 90},
        ]
        got = summarize(rows)
        self.assertEqual(got["events"], 2)
        self.assertEqual(got["unique_stocks"], 2)
        self.assertEqual(got["by_horizon_target"]["120d_80pct"]["events"], 1)
        self.assertEqual(got["by_year"], {"2018": 1, "2021": 1})


if __name__ == "__main__":
    unittest.main()
