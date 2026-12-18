import unittest

from scripts.scan_mainwave_history import summarize_timeline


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


if __name__ == "__main__":
    unittest.main()
