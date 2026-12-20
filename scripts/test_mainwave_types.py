import unittest

from mainwave.mainwave_types import classify_mainwave_types, earnings_acceleration_is_current, split_current_driver_events


def ev(event_id, event_type, day="2020-01-01", **kw):
    row = {
        "event_id": event_id, "event_type": event_type,
        "first_public_date": day, "pit_verified": True,
        "beneficiary_verified": True, "source_url": "https://example.com/evidence",
        "evidence_grade": "A",
    }
    row.update(kw)
    return row


class MainWaveTypeTests(unittest.TestCase):
    def test_same_day_profit_quality_risk_blocks_earnings_acceleration(self):
        self.assertFalse(earnings_acceleration_is_current([
            ev("rev", "revenue_growth", "2014-04-28"),
            ev("risk", "profit_quality_deteriorated", "2014-04-28"),
        ]))

    def test_later_verified_positive_earnings_can_restore_candidate(self):
        self.assertTrue(earnings_acceleration_is_current([
            ev("risk", "profit_quality_deteriorated", "2014-04-28"),
            ev("rev", "revenue_growth", "2014-08-20"),
        ]))

    def test_old_positive_event_without_recent_risk_remains_valid_inside_window(self):
        self.assertTrue(earnings_acceleration_is_current([
            ev("rev", "profit_growth", "2014-04-18"),
        ]))

    def test_later_earnings_guidance_can_restore_earnings_candidate(self):
        self.assertTrue(earnings_acceleration_is_current([
            ev("risk", "profit_quality_deteriorated", "2014-04-28"),
            ev("guidance", "earnings_guidance_raised", "2014-07-03"),
        ]))

    def test_risk_without_positive_earnings_blocks_candidate(self):
        self.assertFalse(earnings_acceleration_is_current([
            ev("risk", "profit_decline", "2014-04-28"),
        ]))

    def test_event_specific_refresh_cadence_preserves_history_but_expires_current_role(self):
        current, stale = split_current_driver_events([
            ev("old-order", "order_activity_increased", "2019-01-01", _age_sessions=127),
            ev("old-profit", "profit_growth", "2019-01-01", _age_sessions=253),
            ev("tech-proof", "product_reliability_qualified", "2019-01-01", _age_sessions=400),
        ])
        self.assertEqual([row["event_id"] for row in current], ["tech-proof"])
        self.assertEqual({row["event_id"] for row in stale}, {"old-order", "old-profit"})
        self.assertEqual(
            {row["event_id"]: row["refresh_after_sessions"] for row in stale},
            {"old-order": 126, "old-profit": 252},
        )
        self.assertTrue(all(row["status"] == "HISTORICAL_MILESTONE_REQUIRES_REFRESH" for row in stale))
    def test_stale_negative_risk_is_retained_but_does_not_block_current_earnings(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[
                ev("old-risk", "profit_quality_deteriorated", "2019-01-01", _age_sessions=253),
                ev("new-order", "order_confirmed", "2020-10-01", _age_sessions=60),
                ev("new-profit", "profit_growth", "2020-10-01", _age_sessions=60),
            ],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
        )
        self.assertEqual(result["mainwave_type"], "EARNINGS_ACCELERATION")
        self.assertEqual([x["event_id"] for x in result["stale_driver_evidence"]], ["old-risk"])

    def test_stale_positive_driver_cannot_be_used_by_direct_classifier_call(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[ev("old-order", "order_confirmed", "2019-01-01", _age_sessions=127),
                    ev("old-profit", "profit_growth", "2019-01-01", _age_sessions=253)],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
        )
        self.assertEqual(result["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE")
        self.assertEqual({x["event_id"] for x in result["stale_driver_evidence"]},
                         {"old-order", "old-profit"})

    def test_old_financing_and_acquisition_announcements_expire_as_live_catalysts(self):
        current, stale = split_current_driver_events([
            ev("old-financing", "financing", "2019-01-01", _age_sessions=127),
            ev("old-capex", "capex", "2019-01-01", _age_sessions=253),
            ev("old-ma", "acquisition", "2019-01-01", _age_sessions=253),
            ev("old-policy", "policy", "2019-01-01", _age_sessions=127),
        ])
        self.assertEqual(current, [])
        self.assertEqual({x["event_id"] for x in stale},
                         {"old-financing", "old-capex", "old-ma", "old-policy"})
    def test_old_dilution_risk_expires_from_current_driver_state(self):
        current, stale = split_current_driver_events([
            ev("old-dilution", "dilution_risk", "2014-06-23", _age_sessions=600),
        ])
        self.assertEqual(current, [])
        self.assertEqual(stale[0]["event_id"], "old-dilution")
        self.assertEqual(stale[0]["refresh_after_sessions"], 252)

    def test_technical_breakthrough_requires_commercial_and_price_confirmation(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[ev("t", "technology_breakthrough")],
            company_operating_confirmation={"customer_or_production_validation": True},
            technical_confirmation={"price_trend_confirmed": True},
        )
        self.assertEqual(result["mainwave_type"], "TECHNICAL_BREAKTHROUGH")

    def test_earnings_acceleration_is_independent_of_base_shape(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[ev("o", "order_confirmed"), ev("p", "profit_growth")],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
        )
        self.assertEqual(result["mainwave_type"], "EARNINGS_ACCELERATION")

    def test_industry_cycle_requires_verified_company_exposure(self):
        base = [ev("i", "industry_supply_tightening")]
        no_exposure = classify_mainwave_types(
            asof_date="2020-12-31", events=base,
            industry_confirmation={"supply_demand_improving": True},
        )
        self.assertFalse(no_exposure["qualification_gates"]["INDUSTRY_CYCLE"])
        yes = classify_mainwave_types(
            asof_date="2020-12-31", events=base,
            technical_confirmation={"price_trend_confirmed": True},
            industry_confirmation={
                "supply_demand_improving": True, "company_exposure_verified": True,
            },
        )
        self.assertEqual(yes["mainwave_type"], "INDUSTRY_CYCLE")

    def test_asset_repricing_requires_realized_contribution(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[ev("m", "acquisition_completed")],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={"asset_contribution_or_synergy_verified": True},
        )
        self.assertEqual(result["mainwave_type"], "ASSET_REPRICING")

    def test_acquisition_proposal_is_expectation_candidate_not_qualified_asset_wave(self):
        result = classify_mainwave_types(
            asof_date="2015-01-05",
            events=[ev(
                "ma-proposal", "acquisition", "2015-01-05",
                commercial_stage="acquisition_proposed", proposal_only=True,
            )],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={"asset_contribution_or_synergy_verified": False},
        )
        self.assertEqual(result["driver_candidates"], ["ASSET_REPRICING"])
        self.assertEqual(result["qualified_types"], [])
        self.assertTrue(result["asset_repricing_expectation_evidence"])
        self.assertFalse(result["asset_contribution_or_synergy_verified"])
        self.assertEqual(result["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE")

    def test_acquisition_proposal_needs_realized_contribution_before_qualification(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[ev("ma", "acquisition", commercial_stage="CONTROL_TRANSFER_COMPLETED")],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={"asset_contribution_or_synergy_verified": True},
        )
        self.assertEqual(result["mainwave_type"], "ASSET_REPRICING")
        self.assertEqual(result["qualified_types"], ["ASSET_REPRICING"])

    def test_compound_wave_can_have_multiple_drivers(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[
                ev("o", "order_confirmed"), ev("p", "profit_growth"),
                ev("i", "industry_demand_recovery"),
            ],
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
            industry_confirmation={
                "company_exposure_verified": True, "supply_demand_improving": True,
            },
        )
        self.assertTrue(result["compound"])
        self.assertEqual(set(result["qualified_types"]), {"EARNINGS_ACCELERATION", "INDUSTRY_CYCLE"})
        self.assertEqual(result["mainwave_type"], "COMPOUND_MAIN_WAVE")

    def test_causal_driver_candidate_waits_for_price_confirmation(self):
        result = classify_mainwave_types(
            asof_date="2020-12-31",
            events=[ev("o", "order_confirmed"), ev("p", "profit_growth")],
            company_operating_confirmation={
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
            technical_confirmation={"price_trend_confirmed": False},
        )
        self.assertEqual(result["driver_candidates"], ["EARNINGS_ACCELERATION"])
        self.assertEqual(result["qualified_types"], [])
        self.assertEqual(result["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE")

    def test_future_or_unverified_events_are_excluded(self):
        result = classify_mainwave_types(
            asof_date="2020-06-30",
            events=[
                ev("future", "profit_growth", "2020-07-01"),
                ev("bad", "industry_demand_recovery", "2020-01-01", pit_verified=False),
            ],
            company_operating_confirmation={
                "orders_or_production_confirmed": True, "earnings_acceleration_confirmed": True,
            },
        )
        self.assertEqual(len(result["excluded_events"]), 2)
        self.assertEqual(result["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE")


if __name__ == "__main__":
    unittest.main()
