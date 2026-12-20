import unittest

from research_changdian_pit_evidence_coverage import audit_registry


class ChangdianPITEvidenceCoverageTests(unittest.TestCase):
    def test_reports_missing_years_and_keeps_support_events_separate(self):
        registry = {
            "2013-10-31": [
                {"event_id": "e1", "event_type": "revenue_growth", "first_public_date": "2013-10-31", "pit_verified": True, "beneficiary_verified": True, "source_url": "https://example.com", "first_eligible_session": "2013-11-01"},
                {"event_id": "e2", "event_type": "policy", "first_public_date": "2013-10-31", "pit_verified": True, "beneficiary_verified": True, "source_url": "https://example.com", "first_eligible_session": "2013-11-01"},
            ],
            "2015-01-02": [
                {"event_id": "e3", "event_type": "industry_demand_recovery", "first_public_date": "2015-01-02", "pit_verified": True, "beneficiary_verified": True, "source_url": "https://example.com", "first_eligible_session": "2015-01-05"},
            ],
        }
        result = audit_registry(registry, 2013, 2015)
        self.assertEqual(result["coverage"]["event_count"], 3)
        self.assertEqual(result["coverage"]["years_without_events"], [2014])
        self.assertEqual(result["coverage"]["pillar_counts"]["financial"], 1)
        self.assertEqual(result["coverage"]["pillar_counts"]["support_only"], 1)
        self.assertEqual(result["coverage"]["pillar_counts"]["industry"], 1)
        self.assertFalse(result["candidate_generation_modified"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_flags_future_pit_date_and_missing_source(self):
        registry = {"2014-01-01": [
            {"event_id": "bad", "event_type": "asset_contribution_verified", "first_public_date": "2014-01-02", "pit_verified": False, "beneficiary_verified": True}
        ]}
        result = audit_registry(registry, 2014, 2014)
        issues = {row["issue"] for row in result["data_quality"]["issues"]}
        self.assertIn("PUBLIC_DATE_AFTER_REGISTRY_ASOF", issues)
        self.assertIn("PIT_NOT_VERIFIED", issues)
        self.assertIn("SOURCE_URL_MISSING", issues)
        self.assertIn("FIRST_ELIGIBLE_SESSION_MISSING", issues)


if __name__ == "__main__":
    unittest.main()
