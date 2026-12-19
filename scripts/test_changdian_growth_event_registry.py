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
        self.assertEqual(set(self.events_by_date), {"2013-10-31", "2014-04-18", "2014-04-28"})
        seen = set()
        for day, events in self.events_by_date.items():
            for event in events:
                self.assertEqual(event["first_public_date"], day)
                self.assertEqual(event["first_eligible_session"], day)
                self.assertTrue(event["published_date"] <= day)
                self.assertTrue(event["pit_verified"])
                self.assertTrue(event["beneficiary_verified"])
                self.assertIn(event["evidence_grade"], ("A", "B"))
                self.assertTrue(event["source_url"].startswith("https://"))
                self.assertGreaterEqual(len(event["evidence_quote"]), 8)
                self.assertNotIn(event["event_id"], seen)
                seen.add(event["event_id"])

    def test_2014_april_17_snapshot_excludes_same_day_after_hours_annual_report(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-04-17" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-04-17", events=events)
        self.assertNotIn(
            "CD-20140426-Q1-REVENUE-GROWTH",
            {e.get("event_id") for rows in growth["pillar_evidence"].values() for e in rows},
        )
        self.assertNotEqual(growth["growth_stage"], "GROWTH_REALIZATION")

    def test_2014_april_18_snapshot_admits_annual_report_and_composite_candidates(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-04-18" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-04-18", events=events)
        self.assertEqual(growth["growth_stage"], "GROWTH_REALIZATION")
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
        self.assertEqual(
            result["qualified_types"],
            ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
        )
        self.assertTrue(result["compound"])
        self.assertEqual(result["mainwave_type"], "COMPOUND_MAIN_WAVE")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_2014_q1_quality_risk_is_retained_not_hidden_by_revenue_growth(self):
        events = [e for day, rows in self.events_by_date.items() if day <= "2014-04-28" for e in rows]
        growth = evaluate_company_growth(asof_date="2014-04-28", events=events)
        self.assertTrue(any(
            e["event_type"] == "profit_quality_deteriorated"
            for e in growth["risk_events"]
        ))
        self.assertIn("financial", growth["active_growth_pillars"])


if __name__ == "__main__":
    unittest.main()
