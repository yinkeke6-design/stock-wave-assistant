import unittest

from scripts.audit_unified_mainwave_outcomes import audit_report


def fixture_report():
    rows = []
    closes = [100.0, 90.0, 80.0, 110.0, 120.0, 130.0, 125.0, 140.0]
    for i, close in enumerate(closes):
        rows.append({"date": f"2020-01-{i+1:02d}", "close": close})
    return {
        "code": "sh.600584",
        "scan_start": "2020-01-01",
        "scan_end": "2020-01-08",
        "driver_lookback_sessions": 126,
        "daily_states": rows,
        "daily_state_summary": {
            "sessions_scanned": len(rows),
            "unified_mainwave_candidate_days": 1,
            "unified_mainwave_candidate_clusters": [{
                "candidate_id": 1,
                "first_date": "2020-01-01",
                "last_date": "2020-01-01",
                "sessions": 1,
                "strongest_evidence_score": 6.0,
                "causal_confirmation_statuses": ["NO_VERIFIED_CAUSAL_DRIVER"],
                "technical_confirmation_statuses": ["WATCH_ONLY"],
            }],
            "price_verified_wave_candidates": [{
                "anchor_date": "2020-01-02",
                "advance_pct": 50.0,
            }],
        },
    }


class UnifiedMainwaveOutcomeAuditTests(unittest.TestCase):
    def test_forward_metrics_are_separate_evaluation_only(self):
        result = audit_report(fixture_report())
        self.assertTrue(result["research_only"])
        self.assertFalse(result["candidate_generation_modified"])
        self.assertEqual(result["candidate_cluster_count"], 1)
        self.assertEqual(
            result["candidate_clusters"][0]["forward_path"]["20"]["status"],
            "INSUFFICIENT_FORWARD_DATA",
        )
        self.assertTrue(result["candidate_clusters"][0]["evaluation_only"])

    def test_short_horizon_metrics_and_label_context(self):
        report = fixture_report()
        report["daily_states"] = report["daily_states"][:5]
        result = audit_report(report)
        row = result["candidate_clusters"][0]
        # There are only four forward observations, so 20-session path is unavailable.
        self.assertIsNone(row["forward_path"]["20"]["close_return_pct"])
        self.assertEqual(
            row["nearest_retrospective_price_labels"][0]["anchor_offset_sessions_from_candidate"],
            1,
        )


if __name__ == "__main__":
    unittest.main()
