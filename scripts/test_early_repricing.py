import unittest
from mainwave.early_repricing import evaluate_early_repricing


class EarlyRepricingTests(unittest.TestCase):
    def test_future_and_unverified_events_are_excluded(self):
        result = evaluate_early_repricing(
            asof_date="2024-01-10",
            technical_path_evidence={"status": "NOT_AVAILABLE"},
            dynamic_base_candidates={},
            fundamental_events=[
                {"first_public_date": "2024-01-11", "event_type": "订单",
                 "pit_verified": True, "beneficiary_verified": True},
                {"first_public_date": "2024-01-09", "event_type": "订单",
                 "pit_verified": False, "beneficiary_verified": True},
                {"first_public_date": "2024-01-09", "event_type": "订单",
                 "pit_verified": True, "beneficiary_verified": False},
            ],
        )
        self.assertEqual(result["verified_pit_event_count"], 0)
        self.assertEqual(result["evidence_score"], 0)
        self.assertEqual(result["trade_signal"], "NONE")

    def test_verified_catalyst_and_technical_convergence_raise_observation(self):
        tech = {
            "status": "AVAILABLE",
            "returns": {"return_20d_pct": 4, "return_60d_pct": 9},
            "breakout": {"close_vs_prior_60d_high_pct": 1.2},
            "trend_recovery": {"close_vs_ma20_pct": 2, "ma20_vs_prior_ma20_pct": 1},
            "downside_exhaustion": {"recent_20d_low_vs_prior_60d_low_pct": 3},
            "volatility": {"recent_to_prior_volatility_ratio": 0.8},
            "consolidation_duration_sensitivity": {},
        }
        events = [
            {"first_public_date": "2024-01-09", "event_type": "customer_qualification_passed",
             "source_id": "cninfo-1", "source_url": "https://example.com/a",
             "evidence_grade": "B", "pit_verified": True, "beneficiary_verified": True}
        ]
        result = evaluate_early_repricing(
            asof_date="2024-01-10", technical_path_evidence=tech,
            dynamic_base_candidates={"paths": {"RISING_LOWS": {"status": "CANDIDATE"}}},
            fundamental_events=events,
        )
        self.assertGreaterEqual(result["evidence_score"], 4.5)
        self.assertEqual(result["tier"], "多类证据共振观察")
        self.assertEqual(result["verified_pit_event_count"], 1)
        self.assertEqual(result["trade_signal"], "NONE")

    def test_negative_profit_disclosures_are_counterevidence_not_positive_earnings_points(self):
        result = evaluate_early_repricing(
            asof_date="2024-01-10", technical_path_evidence={"status": "NOT_AVAILABLE"},
            dynamic_base_candidates={},
            fundamental_events=[
                {"event_id": "risk", "first_public_date": "2024-01-09",
                 "event_type": "profit_quality_deteriorated", "direction": "negative",
                 "source_url": "https://example.com/risk", "evidence_grade": "B",
                 "pit_verified": True, "beneficiary_verified": True},
                {"event_id": "positive", "first_public_date": "2024-01-09",
                 "event_type": "profit_growth", "source_url": "https://example.com/growth",
                 "evidence_grade": "B", "pit_verified": True, "beneficiary_verified": True},
            ],
        )
        self.assertEqual(result["evidence_score"], 2.0)
        self.assertEqual(result["verified_pit_event_count"], 1)
        self.assertEqual(result["counter_evidence_count"], 1)
        self.assertEqual(result["counter_evidence"][0]["event_id"], "risk")
    def test_acquisition_proposal_is_separate_expectation_evidence_group(self):
        result = evaluate_early_repricing(
            asof_date="2015-01-05",
            technical_path_evidence={"status": "NOT_AVAILABLE"},
            dynamic_base_candidates={},
            fundamental_events=[{
                "event_id": "ma-proposal", "first_public_date": "2015-01-05",
                "event_type": "acquisition", "commercial_stage": "acquisition_proposed",
                "proposal_only": True, "source_url": "https://example.com/ma",
                "evidence_grade": "B", "pit_verified": True, "beneficiary_verified": True,
            }],
        )
        self.assertEqual(result["evidence_score"], 1.0)
        self.assertEqual(result["evidence"][0]["group"], "资产重估预期")
        self.assertEqual(result["verified_pit_event_count"], 1)
        self.assertEqual(result["trade_signal"], "NONE")

    def test_verified_industry_cycle_event_is_separate_evidence_group(self):
        result = evaluate_early_repricing(
            asof_date="2024-01-10",
            technical_path_evidence={"status": "NOT_AVAILABLE"},
            dynamic_base_candidates={},
            fundamental_events=[{
                "event_id": "industry-demand", "first_public_date": "2024-01-09",
                "event_type": "industry_demand_recovery",
                "source_url": "https://example.com/industry",
                "evidence_grade": "B", "pit_verified": True,
                "beneficiary_verified": True, "_age_sessions": 12,
            }],
        )
        self.assertEqual(result["evidence_score"], 1.5)
        self.assertEqual(result["evidence"][0]["group"], "产业景气")
        self.assertEqual(result["verified_pit_event_count"], 1)
        self.assertEqual(result["verified_pit_events"][0]["age_sessions"], 12)
        self.assertEqual(result["trade_signal"], "NONE")

    def test_missing_technical_data_is_not_negative_evidence(self):
        result = evaluate_early_repricing(
            asof_date="2024-01-10", technical_path_evidence=None,
            dynamic_base_candidates=None, fundamental_events=None,
        )
        self.assertEqual(result["evidence_score"], 0)
        self.assertTrue(result["missing_evidence"])
        self.assertEqual(result["tier"], "证据不足")


if __name__ == "__main__":
    unittest.main()
