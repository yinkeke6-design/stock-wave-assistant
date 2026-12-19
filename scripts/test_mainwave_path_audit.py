import unittest

from run_mainwave_path_audit import summarize_scan


class MainWavePathAuditSummaryTests(unittest.TestCase):
    def test_consolidation_candidate_is_not_reported_as_qualified_long_base(self):
        report = {
            "code": "sh.600584",
            "scan_start": "2003-06-03",
            "scan_end": "2004-01-01",
            "daily_state_summary": {
                "sessions_scanned": 2,
                "stage_days": {"NONE": 2},
                "status_days": {"BASE_NOT_QUALIFIED": 2},
                "continuation_observation_days": 0,
                "explicit_trade_signals": 0,
                "price_acceleration_candidates_60d_ge_30pct": [],
            },
            "daily_states": [
                {
                    "date": "2003-09-12",
                    "base_valid": False,
                    "long_base_evidence": {
                        "status": "AVAILABLE",
                        "consolidation_duration_candidates": [
                            {"sessions": 60, "range_width_pct": 28.6}
                        ],
                        "qualified_width_windows": [],
                    },
                    "stage_path": "NONE",
                },
                {
                    "date": "2004-01-01",
                    "base_valid": True,
                    "long_base_evidence": {
                        "status": "AVAILABLE",
                        "consolidation_duration_candidates": [],
                        "qualified_width_windows": ["base_120d_width_pct"],
                    },
                    "stage_path": "LONG_BASE",
                },
            ],
        }

        result = summarize_scan(report)

        self.assertEqual(result["first_consolidation_candidate_evidence"], "2003-09-12")
        self.assertEqual(result["first_qualified_long_base"], "2004-01-01")
        self.assertEqual(result["radar_input_status"], "NOT_SUPPLIED_TECHNICAL_ONLY_AUDIT")
        self.assertIsNone(result["first_evidence_radar_watch"])

    def test_no_base_evidence_remains_unknown_not_qualified(self):
        report = {
            "code": "sz.300001",
            "scan_start": "2026-01-01",
            "scan_end": "2026-02-01",
            "daily_state_summary": {
                "sessions_scanned": 1,
                "stage_days": {"NONE": 1},
                "status_days": {"BASE_NOT_QUALIFIED": 1},
                "continuation_observation_days": 0,
                "explicit_trade_signals": 0,
                "price_acceleration_candidates_60d_ge_30pct": [],
            },
            "daily_states": [{
                "date": "2026-02-01",
                "base_valid": False,
                "long_base_evidence": {
                    "status": "NO_QUALIFYING_BASE_EVIDENCE",
                    "consolidation_duration_candidates": [],
                    "qualified_width_windows": [],
                },
                "stage_path": "NONE",
            }],
        }

        result = summarize_scan(report)

        self.assertIsNone(result["first_consolidation_candidate_evidence"])
        self.assertIsNone(result["first_qualified_long_base"])
        self.assertEqual(result["radar_input_status"], "NOT_SUPPLIED_TECHNICAL_ONLY_AUDIT")


if __name__ == "__main__":
    unittest.main()
