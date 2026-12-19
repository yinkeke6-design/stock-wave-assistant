import unittest

from mainwave.company_growth import EVENT_PILLAR, MATURITY, evaluate_company_growth


def event(event_id, event_type, public_date="2020-01-01", **overrides):
    row = {
        "event_id": event_id,
        "event_type": event_type,
        "first_public_date": public_date,
        "occurred_date": public_date,
        "pit_verified": True,
        "beneficiary_verified": True,
        "evidence_grade": "A",
        "source_url": "https://example.com/source",
        "business_line": "advanced_packaging",
    }
    row.update(overrides)
    return row


class CompanyGrowthTests(unittest.TestCase):
    def test_every_recognized_growth_event_has_a_maturity_level(self):
        self.assertEqual(set(EVENT_PILLAR), set(MATURITY))

    def test_financing_and_capex_alone_do_not_prove_growth(self):
        result = evaluate_company_growth(
            asof_date="2020-12-31",
            events=[event("f1", "financing"), event("c1", "capex")],
        )
        self.assertEqual(result["growth_stage"], "INSUFFICIENT_VERIFIED_GROWTH_EVIDENCE")
        self.assertFalse(result["value_repricing_candidate"])
        self.assertEqual(len(result["supporting_capital_and_policy_events"]), 2)

    def test_future_and_unverified_events_are_excluded(self):
        result = evaluate_company_growth(
            asof_date="2020-06-30",
            events=[
                event("future", "order_confirmed", "2020-07-01"),
                event("no_pit", "profit_growth", "2020-05-01", pit_verified=False),
                event("no_benefit", "mass_production_started", "2020-05-02", beneficiary_verified=False),
            ],
        )
        self.assertEqual(result["status"], "INSUFFICIENT_VERIFIED_EVIDENCE")
        self.assertEqual(len(result["excluded_events"]), 3)
        self.assertEqual(result["growth_stage"], "INSUFFICIENT_VERIFIED_GROWTH_EVIDENCE")

    def test_sample_or_qualification_is_validation_not_order_or_revenue(self):
        result = evaluate_company_growth(
            asof_date="2020-12-31",
            events=[
                event("tech", "technology_breakthrough"),
                event("sample", "customer_sample_started"),
                event("qual", "customer_qualification_passed"),
            ],
        )
        self.assertEqual(result["growth_stage"], "GROWTH_VALIDATION")
        self.assertFalse(result["value_repricing_candidate"])
        self.assertEqual(result["pillar_event_counts"]["customer"], 1)

    def test_order_production_and_financial_growth_form_acceleration_or_realization(self):
        result = evaluate_company_growth(
            asof_date="2021-12-31",
            events=[
                event("order", "order_confirmed"),
                event("mass", "mass_production_started"),
                event("revenue", "revenue_growth"),
            ],
        )
        self.assertEqual(result["growth_stage"], "GROWTH_REALIZATION")
        self.assertTrue(result["value_repricing_candidate"])
        self.assertEqual(
            result["active_growth_pillars"],
            ["customer", "production", "financial"],
        )

    def test_disclosed_order_activity_and_industry_events_are_classified(self):
        result = evaluate_company_growth(
            asof_date="2021-12-31",
            events=[
                event("orders", "order_activity_increased"),
                event("industry", "industry_supply_tightening"),
                event("asset", "asset_contribution_verified"),
            ],
        )
        self.assertEqual(result["growth_stage"], "GROWTH_VALIDATION")
        self.assertEqual(
            result["active_growth_pillars"],
            ["customer", "industry", "asset"],
        )

    def test_negative_event_is_preserved_as_risk(self):
        result = evaluate_company_growth(
            asof_date="2021-12-31",
            events=[
                event("tech", "technology_breakthrough"),
                event("delay", "production_delay", direction="negative"),
            ],
        )
        self.assertEqual(result["growth_stage"], "STALLED_OR_AT_RISK")
        self.assertEqual(len(result["risk_events"]), 1)
        self.assertFalse(result["value_repricing_candidate"])

    def test_same_day_profit_quality_risk_blocks_repricing_until_later_profit_evidence(self):
        blocked = evaluate_company_growth(
            asof_date="2020-04-30",
            events=[
                event("order", "order_confirmed", "2020-04-01"),
                event("mass", "mass_production_started", "2020-04-01"),
                event("profit", "profit_growth", "2020-04-30"),
                event("risk", "profit_quality_deteriorated", "2020-04-30", direction="negative"),
            ],
        )
        self.assertEqual(blocked["growth_stage"], "GROWTH_VALIDATION_WITH_FINANCIAL_QUALITY_RISK")
        self.assertFalse(blocked["value_repricing_candidate"])
        refreshed = evaluate_company_growth(
            asof_date="2020-06-30",
            events=[
                event("order", "order_confirmed", "2020-04-01"),
                event("mass", "mass_production_started", "2020-04-01"),
                event("risk", "profit_quality_deteriorated", "2020-04-30", direction="negative"),
                event("guidance", "earnings_guidance_raised", "2020-06-01"),
            ],
        )
        self.assertTrue(refreshed["financial_quality_current"])
        self.assertTrue(refreshed["value_repricing_candidate"])

    def test_unknown_headline_does_not_get_promoted_by_title(self):
        result = evaluate_company_growth(
            asof_date="2021-12-31",
            events=[event("unknown", "misc", title="重大订单、量产、业绩大增")],
        )
        self.assertEqual(result["growth_stage"], "INSUFFICIENT_VERIFIED_GROWTH_EVIDENCE")
        self.assertEqual(len(result["unclassified_verified_events"]), 1)
        self.assertFalse(result["value_repricing_candidate"])


if __name__ == "__main__":
    unittest.main()
