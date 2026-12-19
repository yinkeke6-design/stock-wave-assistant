import unittest

from mainwave.retrospective_episodes import detect_price_verified_wave_candidates


class RetrospectiveEpisodeTests(unittest.TestCase):
    def test_finds_price_verified_advance_and_matches_prior_observation(self):
        rows = []
        prices = [100, 95, 90, 92, 100, 115, 130, 145]
        for i, price in enumerate(prices):
            rows.append({"date": f"2020-01-{i+1:02d}", "close": price,
                         "stage": "WATCH" if i == 1 else ("TRIGGER" if i == 2 else None)})
        waves = detect_price_verified_wave_candidates(
            rows, min_advance_pct=40, forward_sessions=10, pivot_radius=1,
            merge_gap_sessions=2
        )
        self.assertEqual(len(waves), 1)
        self.assertEqual(waves[0]["anchor_date"], "2020-01-03")
        self.assertEqual(waves[0]["earliest_pit_observation_date_within_60_sessions"], "2020-01-02")
        self.assertEqual(waves[0]["trigger_date_within_60_sessions"], "2020-01-03")

    def test_does_not_call_small_rebound_a_wave(self):
        rows = [{"date": f"2020-01-{i+1:02d}", "close": p, "stage": None}
                for i, p in enumerate([100, 95, 90, 92, 96, 98])]
        self.assertEqual(detect_price_verified_wave_candidates(
            rows, min_advance_pct=40, forward_sessions=10, pivot_radius=1
        ), [])

    def test_outcome_label_is_not_trade_signal(self):
        rows = [{"date": f"2020-01-{i+1:02d}", "close": p, "stage": "NONE"}
                for i, p in enumerate([100, 90, 95, 110, 130])]
        waves = detect_price_verified_wave_candidates(
            rows, min_advance_pct=40, forward_sessions=10, pivot_radius=1
        )
        self.assertTrue(waves)
        self.assertIsNone(waves[0]["earliest_pit_observation_date_within_60_sessions"])


if __name__ == "__main__":
    unittest.main()
