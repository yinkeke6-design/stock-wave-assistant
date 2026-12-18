import unittest

from scripts.scan_mainwave_history import detect_price_acceleration_episodes


class MainWaveAccelerationEpisodeTests(unittest.TestCase):
    def test_separates_distinct_60_session_acceleration_clusters(self):
        rows = []
        returns = [5, 32, 35, 28, 31, 8, 7] + [4] * 22 + [33, 38, 36, 10]
        for i, ret in enumerate(returns):
            rows.append({
                "date": f"2020-01-{i + 1:02d}",
                "ret60_pct": ret,
                "close": 10.0 + i,
            })
        episodes = detect_price_acceleration_episodes(rows, threshold_pct=30, max_gap_sessions=5)
        self.assertEqual(len(episodes), 2)
        self.assertEqual(episodes[0]["signal_start_date"], "2020-01-02")
        self.assertEqual(episodes[1]["signal_start_date"], "2020-01-30")
        self.assertIn("not an exact launch date", episodes[0]["definition"])

    def test_does_not_label_small_advance_as_acceleration(self):
        rows = [
            {"date": f"2020-02-{i + 1:02d}", "ret60_pct": 12.0, "close": 10.0 + i}
            for i in range(10)
        ]
        self.assertEqual(detect_price_acceleration_episodes(rows), [])

    def test_merges_short_gaps_without_merging_long_separate_runs(self):
        rows = [
            {"date": f"2020-03-{i + 1:02d}", "ret60_pct": ret, "close": 20.0 + i}
            for i, ret in enumerate([35, 0, 34, 0, 0, 0, 0, 0, 0, 36])
        ]
        episodes = detect_price_acceleration_episodes(rows, threshold_pct=30, max_gap_sessions=1)
        self.assertEqual(len(episodes), 2)


if __name__ == "__main__":
    unittest.main()
