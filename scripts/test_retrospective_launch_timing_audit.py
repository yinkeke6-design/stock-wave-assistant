import unittest

from scripts.mainwave.retrospective_episodes import audit_retrospective_candidate_timeline


class UnifiedLaunchTimingAuditTests(unittest.TestCase):
    def test_reports_early_and_reacceleration_observations_without_post_anchor_rows(self):
        rows = [
            {
                "date": "2020-01-01", "stage": "WATCH",
                "unified_mainwave_observation": {
                    "launch_timing_classification": "EARLY_LAUNCH_CANDIDATE",
                    "launch_point_candidate": True,
                    "causal_confirmation_status": "PARTIAL_PIT_CAUSAL_EVIDENCE",
                    "qualified_mainwave_types": [],
                    "driver_candidate_types": ["INDUSTRY_CYCLE"],
                    "risk_review_required": False,
                },
            },
            {
                "date": "2020-01-02", "stage": "TRIGGER",
                "unified_mainwave_observation": {
                    "launch_timing_classification": "LATE_STAGE_REACCELERATION_REVIEW",
                    "launch_point_candidate": True,
                    "causal_confirmation_status": "VERIFIED_CAUSAL_TYPE",
                    "qualified_mainwave_types": ["EARNINGS_ACCELERATION"],
                    "driver_candidate_types": ["EARNINGS_ACCELERATION"],
                    "risk_review_required": True,
                },
            },
            {
                "date": "2020-01-03", "stage": "TREND",
                "unified_mainwave_observation": {
                    "launch_timing_classification": "EARLY_LAUNCH_CANDIDATE",
                    "launch_point_candidate": True,
                },
            },
        ]
        audit = audit_retrospective_candidate_timeline(
            rows,
            [{"episode_id": 1, "anchor_date": "2020-01-02"}],
            lookback_sessions=10,
        )[0]
        self.assertEqual(audit["first_early_launch_candidate_date"], "2020-01-01")
        self.assertEqual(audit["first_reacceleration_review_date"], "2020-01-02")
        self.assertEqual(len(audit["unified_launch_timing_observations"]), 2)
        self.assertEqual(audit["observation_cutoff"], "ANCHOR_DATE_INCLUSIVE_NO_POST_ANCHOR_ROWS")


if __name__ == "__main__":
    unittest.main()
