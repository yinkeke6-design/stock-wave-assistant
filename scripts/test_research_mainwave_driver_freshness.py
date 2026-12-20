import unittest

from research_mainwave_driver_freshness import evaluate, freshness_for_row


class DriverFreshnessAuditTests(unittest.TestCase):
    def test_old_only_verified_events_are_stale(self):
        row = {
            "date": "2015-08-12",
            "early_repricing_observation": {
                "verified_pit_events": [
                    {"event_id": "old", "first_public_date": "2015-03-26"}
                ]
            },
        }
        result = freshness_for_row(row, 120)
        self.assertTrue(result["stale_only"])
        self.assertEqual(result["fresh_count"], 0)

    def test_no_event_is_not_mislabeled_stale(self):
        row = {"date": "2026-01-12", "early_repricing_observation": {"verified_pit_events": []}}
        result = freshness_for_row(row, 60)
        self.assertFalse(result["stale_only"])
        self.assertEqual(result["event_count"], 0)

    def test_future_event_does_not_count_as_fresh(self):
        row = {
            "date": "2020-01-01",
            "early_repricing_observation": {
                "verified_pit_events": [
                    {"event_id": "future", "first_public_date": "2020-01-02"}
                ]
            },
        }
        result = freshness_for_row(row, 60)
        self.assertFalse(result["stale_only"])
        self.assertEqual(result["fresh_count"], 0)


    def test_one_fresh_event_keeps_candidate_despite_other_old_events(self):
        row = {
            "date": "2020-06-01",
            "early_repricing_observation": {
                "verified_pit_events": [
                    {"event_id": "old", "first_public_date": "2020-01-01"},
                    {"event_id": "fresh", "first_public_date": "2020-05-15"},
                ]
            },
        }
        result = freshness_for_row(row, 60)
        self.assertFalse(result["stale_only"])
        self.assertEqual(result["fresh_count"], 1)

    def test_stale_only_candidate_demoted_but_no_event_candidate_retained(self):
        rows = [
            {"date": "2020-06-01", "close": 10,
             "unified_mainwave_observation": {"candidate": True},
             "early_repricing_observation": {"verified_pit_events": []}},
            {"date": "2020-06-02", "close": 11,
             "unified_mainwave_observation": {"candidate": True},
             "early_repricing_observation": {"verified_pit_events": [
                 {"event_id": "old", "first_public_date": "2019-01-01"}]}},
        ]
        result = evaluate(rows, 60)
        self.assertEqual(result["candidate_days_before"], 2)
        self.assertEqual(result["candidate_days_after"], 1)
        self.assertEqual(result["stale_only_candidate_days_demoted"], 1)


if __name__ == "__main__":
    unittest.main()
