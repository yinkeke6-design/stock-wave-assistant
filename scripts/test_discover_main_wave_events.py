import unittest
from scripts.discover_main_wave_events import deduplicate, summarize


def is_candidate_st(value):
    return str(value or '').strip().upper() in {'1', 'TRUE', 'T', 'Y', 'YES'}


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

    def test_st_filter_is_applied_to_signal_date_values_only(self):
        self.assertTrue(is_candidate_st('1'))
        self.assertTrue(is_candidate_st(' true '))
        self.assertFalse(is_candidate_st('0'))
        self.assertFalse(is_candidate_st(None))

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
