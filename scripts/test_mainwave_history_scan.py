import unittest

from scripts.scan_mainwave_history import compact_state, summarize_timeline


class MainWaveRollingScanTests(unittest.TestCase):
    def test_consecutive_same_state_is_one_episode(self):
        rows = [
            {"date": "2020-01-02", "stage": "WATCH", "status": "CONTINUATION_OBSERVATION",
             "stage_path": "CONTINUATION", "continuation_status": "OBSERVATION_CANDIDATE",
             "continuation_eligible": True, "trade_signal": "NONE"},
            {"date": "2020-01-03", "stage": "WATCH", "status": "CONTINUATION_OBSERVATION",
             "stage_path": "CONTINUATION", "continuation_status": "OBSERVATION_CANDIDATE",
             "continuation_eligible": True, "trade_signal": "NONE"},
        ]
        result = summarize_timeline(rows)
        self.assertEqual(result["state_episode_count"], 1)
        self.assertEqual(result["state_episodes"][0]["sessions"], 2)
        self.assertEqual(result["continuation_observation_days"], 2)
        self.assertEqual(result["explicit_trade_signals"], 0)

    def test_stage_path_change_is_recorded_as_transition(self):
        rows = [
            {"date": "2020-01-02", "stage": "BASE", "status": "CLASSIFIED",
             "stage_path": "LONG_BASE", "continuation_status": "NOT_QUALIFIED",
             "continuation_eligible": False},
            {"date": "2020-01-03", "stage": "WATCH", "status": "CONTINUATION_OBSERVATION",
             "stage_path": "CONTINUATION", "continuation_status": "OBSERVATION_CANDIDATE",
             "continuation_eligible": True},
        ]
        result = summarize_timeline(rows)
        self.assertEqual(result["state_episode_count"], 2)
        self.assertEqual(len(result["state_transitions"]), 1)
        self.assertEqual(result["state_transitions"][0]["to"]["stage_path"], "CONTINUATION")
        self.assertEqual(result["first_seen_by_stage"]["BASE"], "2020-01-02")
        self.assertEqual(result["first_seen_by_stage"]["WATCH"], "2020-01-03")

    def test_unclassified_sessions_are_counted_not_hidden(self):
        rows = [
            {"date": "2020-01-02", "stage": None, "status": "BLOCKED_DATA_GAP",
             "stage_path": None, "continuation_status": "BLOCKED_DATA_GAP",
             "continuation_eligible": False},
        ]
        result = summarize_timeline(rows)
        self.assertEqual(result["stage_days"], {"NONE": 1})
        self.assertEqual(result["status_days"], {"BLOCKED_DATA_GAP": 1})
        self.assertEqual(result["explicit_trade_signals"], 0)

    def test_structural_exit_is_recorded_but_not_a_trade_signal(self):
        technical = {
            "asof_date": "2020-01-06",
            "status": "COMPUTED_REAL_OHLCV",
            "tradable_bars_le_asof": 300,
            "adj_close": 9.0,
            "ma20": 8.0,
            "ma60": 10.0,
            "ma120": 11.0,
            "stock_ret20_pct": -2.0,
            "stock_ret60_pct": -5.0,
            "base_120d_width_pct": 30.0,
            "base_250d_width_pct": 50.0,
            "base_6_to_24m_width_pct": 70.0,
            "ma_bullish_aligned": False,
        }
        state = compact_state(technical, {"stage": "BASE", "continuation_path": {}})
        self.assertTrue(state["structural_exit_observation"])
        self.assertFalse(state["structural_exit_is_trade_signal"])
        self.assertEqual(state["trade_signal"], "NONE")


if __name__ == "__main__":
    unittest.main()
