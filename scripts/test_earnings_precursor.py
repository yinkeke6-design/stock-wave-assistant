import unittest

from mainwave.earnings_precursor import evaluate_earnings_precursor_observation


def ev(event_id, event_type, day="2013-10-31", **kw):
    row = {
        "event_id": event_id, "event_type": event_type,
        "first_public_date": day, "pit_verified": True,
        "beneficiary_verified": True, "source_url": "https://cninfo.example/2013q3",
        "evidence_grade": "B",
    }
    row.update(kw)
    return row


class EarningsPrecursorShadowTests(unittest.TestCase):
    def test_2013_q3_mixed_financial_clues_are_visible_but_not_promoted(self):
        result = evaluate_earnings_precursor_observation(
            asof_date="2014-01-07",
            events=[
                ev("rev", "revenue_growth", metric_name="revenue_yoy_9m_pct", metric_value=19.81),
                ev("profit", "profit_growth", metric_name="parent_net_profit_yoy_9m_pct", metric_value=1.73),
                ev("adjusted", "deducted_profit_recovery", metric_value=21723473.83,
                   comparison_value=-82687063.76),
            ],
        )
        self.assertEqual(result["status"], "PRECURSOR_OBSERVED_UNCONFIRMED")
        self.assertEqual(result["positive_event_count"], 3)
        self.assertEqual(result["positive_independent_source_count"], 1)
        self.assertFalse(result["formal_driver_candidate"])
        self.assertFalse(result["qualified_mainwave_type"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_same_source_positive_and_negative_is_mixed_quality(self):
        result = evaluate_earnings_precursor_observation(
            asof_date="2020-01-01",
            events=[ev("rev", "revenue_growth"), ev("risk", "profit_quality_deteriorated")],
        )
        self.assertEqual(result["status"], "PRECURSOR_ONLY_MIXED_QUALITY")
        self.assertEqual(len(result["negative_evidence"]), 1)
        self.assertEqual(result["positive_independent_source_count"], 1)

    def test_future_unverified_and_source_less_events_are_excluded(self):
        result = evaluate_earnings_precursor_observation(
            asof_date="2020-01-01",
            events=[
                ev("future", "revenue_growth", "2020-01-02"),
                ev("unverified", "profit_growth", pit_verified=False),
                ev("no-source", "deducted_profit_recovery", source_url=""),
            ],
        )
        self.assertEqual(result["status"], "NO_VERIFIED_FINANCIAL_PRECURSOR")
        self.assertEqual(len(result["excluded_evidence"]), 3)

    def test_risk_only_is_not_a_positive_precursor(self):
        result = evaluate_earnings_precursor_observation(
            asof_date="2020-01-01", events=[ev("risk", "impairment")]
        )
        self.assertEqual(result["status"], "FINANCIAL_RISK_OBSERVED")
        self.assertEqual(result["positive_evidence"], [])
        self.assertEqual(result["trade_signal"], "NONE")


if __name__ == "__main__":
    unittest.main()
