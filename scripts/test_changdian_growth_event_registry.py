"""Regression checks for the first Changdian PIT growth-event registry."""
import json
import unittest
from pathlib import Path

from mainwave.company_growth import evaluate_company_growth
from mainwave.mainwave_types import classify_mainwave_types

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data/research/changdian-pit-growth-events-v1.json"


class ChangdianGrowthEventRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events_by_date = json.loads(REGISTRY.read_text(encoding="utf-8"))

    def test_registry_has_only_pit_verified_provenance_bearing_events(self):
        self.assertTrue({
            "2013-10-31", "2014-04-18", "2014-04-28", "2014-06-16",
            "2014-06-23", "2014-06-25", "2014-06-26", "2014-07-03", "2014-07-09",
            "2014-08-27", "2014-10-08", "2014-11-17", "2015-01-05",
            "2015-01-26", "2015-03-26", "2015-04-07", "2015-05-22",
            "2017-03-03", "2017-04-21", "2019-02-01", "2020-02-03",
            "2024-03-06", "2024-10-08", "2025-04-10",
        }.issubset(set(self.events_by_date)))
        seen = set()
        for day, events in self.events_by_date.items():
            for event in events:
                self.assertLessEqual(event["first_public_date"], day)
                self.assertEqual(event["first_eligible_session"], day)
                self.assertEqual(event.get("effective_trade_date", day), day)
                self.assertTrue(event["published_date"] <= day)
                self.assertTrue(event["pit_verified"])
                self.assertTrue(event["beneficiary_verified"])
                self.assertIn(event["evidence_grade"], ("A", "B"))
                self.assertTrue(event["source_url"].startswith("https://"))
                self.assertGreaterEqual(len(event["evidence_quote"]), 8)
                self.assertNotIn(event["event_id"], seen)
                seen.add(event["event_id"])


    def test_four_disclosures_are_available_only_on_correct_first_tradable_sessions(self):
        expected = {
            "CD-20140626-IC-GUIDELINE-POLICY-CONTEXT": ("2014-06-26", "2014-06-27"),
            "CD-20141115-FC-PROJECT-FUND-REPLACEMENT": ("2014-11-15", "2015-01-14"),
            "CD-20141231-STATS-CHIPPAC-ACQUISITION-PROPOSAL": ("2014-12-31", "2015-01-14"),
            "CD-20150403-Q1-EARNINGS-GUIDANCE": ("2015-04-03", "2015-05-21"),
        }
        found = {}
        for key, rows in self.events_by_date.items():
            for event in rows:
                if event["event_id"] in expected:
                    found[event["event_id"]] = (key, event)
        self.assertEqual(set(found), set(expected))
        for event_id, (published, effective) in expected.items():
            key, event = found[event_id]
            self.assertEqual(event["published_date"], published)
            self.assertEqual(event["first_public_date"], published)
            self.assertEqual(event["first_eligible_session"], effective)
            self.assertEqual(event["effective_trade_date"], effective)
            self.assertEqual(key, effective)
            self.assertEqual(event["availability_rule"],
                             "FIRST_TRADABLE_SESSION_ON_OR_AFTER_EFFECTIVE_TRADE_DATE")

    def test_later_stage_events_use_next_available_session_and_keep_counterevidence(self):
        before = [e for day, rows in self.events_by_date.items() if day <= "2017-04-20" for e in rows]
        after = [e for day, rows in self.events_by_date.items() if day <= "2017-04-21" for e in rows]
        before_ids = {e["event_id"] for e in before}
        after_ids = {e["event_id"] for e in after}
        self.assertNotIn("CD-20170420-EARNOUT-BELOW-ANNUAL-FORECAST", before_ids)
        self.assertIn("CD-20170420-EARNOUT-BELOW-ANNUAL-FORECAST", after_ids)
        growth = evaluate_company_growth(asof_date="2017-04-21", events=after)
        risk_ids = {e["event_id"] for e in growth["risk_events"]}
        self.assertIn("CD-20170420-EARNOUT-BELOW-ANNUAL-FORECAST", risk_ids)
        self.assertIn("CD-20170420-CUSTOMER-ORDER-LOSS", risk_ids)

    def test_acquisition_milestones_do_not_equal_realized_asset_contribution(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2024-10-08" for e in rows]
        growth = evaluate_company_growth(asof_date="2024-10-08", events=events)
        self.assertFalse(growth["pillar_evidence"]["asset"])
        self.assertTrue(any(e["event_id"] == "CD-20241001-SANDISK-ACQUISITION-CLOSED"
                            for e in growth["supporting_capital_and_policy_events"]))

    def test_preliminary_2025_results_are_not_promoted_to_audited_earnings_growth(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2025-04-10" for e in rows]
        growth = evaluate_company_growth(asof_date="2025-04-10", events=events)
        self.assertTrue(any(e["event_id"] == "CD-20250409-RESULTS-FLASH-PRELIMINARY"
                            for e in growth["unclassified_verified_events"]))
        self.assertFalse(any(e["event_id"] == "CD-20250409-RESULTS-FLASH-PRELIMINARY"
                             for e in growth["pillar_evidence"]["financial"]))

    def test_2014_april_17_snapshot_excludes_same_day_after_hours_annual_report(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-04-17" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-04-17", events=events)
        self.assertNotIn(
            "CD-20140426-Q1-REVENUE-GROWTH",
            {e.get("event_id") for rows in growth["pillar_evidence"].values() for e in rows},
        )
        self.assertNotEqual(growth["growth_stage"], "GROWTH_REALIZATION")

    def test_2014_april_18_snapshot_admits_technical_growth_but_blocks_earnings_acceleration(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-04-18" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-04-18", events=events)
        self.assertEqual(growth["growth_stage"], "GROWTH_VALIDATION_WITH_FINANCIAL_QUALITY_RISK")
        result = classify_mainwave_types(
            asof_date="2014-04-18",
            events=events,
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={
                "customer_or_production_validation": True,
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
            industry_confirmation={},
        )
        self.assertEqual(result["qualified_types"], ["TECHNICAL_BREAKTHROUGH"])
        self.assertFalse(result["compound"])
        self.assertEqual(result["mainwave_type"], "TECHNICAL_BREAKTHROUGH")
        self.assertFalse(growth["financial_quality_current"])
        self.assertFalse(growth["value_repricing_candidate"])
        self.assertFalse(result["earnings_evidence_current"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_2014_q1_quality_risk_is_retained_not_hidden_by_revenue_growth(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-04-28" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-04-28", events=events)
        self.assertTrue(any(
            e["event_type"] == "profit_quality_deteriorated"
            for e in growth["risk_events"]
        ))
        self.assertIn("financial", growth["active_growth_pillars"])
        self.assertFalse(growth["financial_quality_current"])

    def test_july_earnings_guidance_refreshes_the_financial_driver_after_q1_risk(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-07-03" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-07-03", events=events)
        self.assertTrue(growth["financial_quality_current"])
        self.assertEqual(growth["growth_stage"], "GROWTH_ACCELERATION")
        self.assertEqual(growth["latest_financial_evidence_type"], "earnings_guidance_raised")
        self.assertEqual(growth["latest_financial_quality_risk_date"], "2014-04-28")
        self.assertEqual(growth["latest_positive_financial_evidence_date"], "2014-07-03")
        result = classify_mainwave_types(
            asof_date="2014-07-03",
            events=events,
            technical_confirmation={"price_trend_confirmed": True},
            company_operating_confirmation={
                "customer_or_production_validation": True,
                "orders_or_production_confirmed": True,
                "earnings_acceleration_confirmed": True,
            },
        )
        self.assertIn("EARNINGS_ACCELERATION", result["qualified_types"])

    def test_short_term_debt_and_equity_dilution_are_not_project_growth(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-06-25" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-06-25", events=events)
        self.assertTrue(any(e["event_type"] == "dilution_risk" for e in growth["risk_events"]))
        self.assertEqual(len(growth["supporting_capital_and_policy_events"]), 2)
        self.assertFalse(growth["value_repricing_candidate"])


if __name__ == "__main__":
    unittest.main()
