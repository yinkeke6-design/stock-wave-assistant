import unittest

from mainwave.unified_mainwave import evaluate_unified_mainwave_observation


class UnifiedMainwaveObservationTests(unittest.TestCase):
    def test_strong_repricing_confluence_surfaces_unconfirmed_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2026-01-12",
            technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2026-01-12", "tier": "多类证据共振观察",
                "evidence_score": 5.75, "evidence_group_count": 7,
                "verified_pit_event_count": 0, "counter_evidence_count": 0,
            },
            mainwave_type_classification={
                "driver_candidates": [], "qualified_types": [],
            },
        )
        self.assertTrue(result["candidate"])
        self.assertEqual(result["status"], "MULTI_EVIDENCE_PRE_IGNITION_CANDIDATE")
        self.assertEqual(result["causal_confirmation_status"], "NO_VERIFIED_CAUSAL_DRIVER")
        self.assertEqual(result["technical_confirmation_status"], "WATCH_ONLY")
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_repricing_confluence_without_technical_observation_is_not_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2013-01-30", technical_stage="NONE",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 5.6,
                "evidence_group_count": 5, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertFalse(result["candidate"])
        self.assertEqual(
            result["status"], "REPRICING_CONFLUENCE_AWAITING_TECHNICAL_OBSERVATION"
        )

    def test_verified_type_requires_repricing_observation_too(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-01-10", technical_stage="TRIGGER",
            early_repricing_observation={
                "tier": "增强观察", "evidence_score": 3.0,
                "evidence_group_count": 2, "verified_pit_event_count": 2,
            },
            mainwave_type_classification={
                "driver_candidates": ["EARNINGS_ACCELERATION"],
                "qualified_types": ["EARNINGS_ACCELERATION"],
            },
        )
        self.assertTrue(result["candidate"])
        self.assertEqual(result["status"], "DRIVER_BACKED_MAINWAVE_CANDIDATE")
        self.assertEqual(result["causal_confirmation_status"], "VERIFIED_CAUSAL_TYPE")

    def test_initial_observation_does_not_become_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-01-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "初步观察", "evidence_score": 1.6,
                "evidence_group_count": 2, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertFalse(result["candidate"])
        self.assertEqual(result["status"], "INITIAL_REPRICING_OBSERVATION")

    def test_weak_confluence_with_watch_stage_is_not_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2013-11-28", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 4.6,
                "evidence_group_count": 4, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertFalse(result["candidate"])
        self.assertEqual(result["status"], "NO_UNIFIED_CANDIDATE")

    def test_counter_evidence_is_preserved_as_risk_review(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-01-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 5.6,
                "evidence_group_count": 5, "counter_evidence_count": 1,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertTrue(result["candidate"])
        self.assertTrue(result["risk_review_required"])


if __name__ == "__main__":
    unittest.main()
