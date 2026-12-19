import unittest

from mainwave.retrospective_episodes import audit_retrospective_candidate_timeline


class RetrospectiveCandidateTimelineTests(unittest.TestCase):
    def test_separates_watch_trigger_and_driver_with_anchor_cutoff(self):
        rows = [
            {"date": "2020-01-01", "stage": "NONE", "mainwave_path_status": "NOT_ESTABLISHED"},
            {"date": "2020-01-02", "stage": "WATCH", "mainwave_path_status": "BASE_WATCH"},
            {"date": "2020-01-03", "stage": "WATCH", "mainwave_path_status": "BASE_WATCH",
             "earnings_precursor_observation": {"status": "PRECURSOR_OBSERVED_UNCONFIRMED"}},
            {"date": "2020-01-04", "stage": "TRIGGER", "mainwave_path_status": "BASE_WATCH",
             "mainwave_driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
             "mainwave_qualified_types": [], "mainwave_current_driver_event_count": 1},
            {"date": "2020-01-05", "stage": "NONE", "mainwave_path_status": "BREAKOUT_CONFIRMED",
             "mainwave_qualified_types": ["TECHNICAL_BREAKTHROUGH"]},
            {"date": "2020-01-06", "stage": "TRIGGER", "mainwave_path_status": "BREAKOUT_CONFIRMED"},
        ]
        result = audit_retrospective_candidate_timeline(
            rows, [{"episode_id": 1, "anchor_date": "2020-01-05"}], lookback_sessions=4
        )[0]
        self.assertEqual(result["first_watch_date"], "2020-01-02")
        self.assertEqual(result["first_trigger_date"], "2020-01-04")
        self.assertEqual(result["first_verified_driver_observation_date"], "2020-01-04")
        self.assertEqual(result["first_earnings_precursor_observation_date"], "2020-01-03")
        self.assertEqual(result["first_watch_lead_sessions"], 3)
        self.assertEqual(result["first_trigger_lead_sessions"], 1)
        self.assertEqual(result["first_verified_driver_lead_sessions"], 1)
        self.assertEqual(result["observation_cutoff"], "ANCHOR_DATE_INCLUSIVE_NO_POST_ANCHOR_ROWS")
        self.assertNotIn("2020-01-06", str(result))

    def test_missing_observations_are_null_not_zero_lead(self):
        rows = [{"date": "2021-01-01", "stage": "NONE"}, {"date": "2021-01-02", "stage": "NONE"}]
        result = audit_retrospective_candidate_timeline(
            rows, [{"episode_id": 2, "anchor_date": "2021-01-02"}]
        )[0]
        self.assertIsNone(result["first_watch_date"])
        self.assertIsNone(result["first_trigger_date"])
        self.assertIsNone(result["first_verified_driver_observation_date"])


if __name__ == "__main__":
    unittest.main()
