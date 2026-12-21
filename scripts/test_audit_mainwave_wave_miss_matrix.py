import unittest

from scripts.audit_mainwave_wave_miss_matrix import audit_report


def fixture():
    rows = []
    for i in range(260):
        obs = {
            "candidate": i in (100, 101, 200),
            "launch_point_candidate": i == 100,
            "initial_launch_candidate": i == 100,
            "recovery_ignition_candidate": False,
            "early_transition_candidate": i == 100,
            "reacceleration_candidate": False,
            "driver_candidate_types": ["TECHNICAL_BREAKTHROUGH"] if i in (100, 101, 200) else [],
            "qualified_mainwave_types": [],
            "causal_confirmation_status": "PARTIAL_PIT_CAUSAL_EVIDENCE",
            "technical_confirmation_status": "WATCH_ONLY",
        }
        rows.append({"date": f"2020-{(i//28)+1:02d}-{(i%28)+1:02d}", "close": 100.0, "unified_mainwave_observation": obs})
    for i in range(101, 221):
        rows[i]["close"] = 100.0 + (i - 100) * 0.5
    return {
        "code": "sh.600584", "scan_start": rows[0]["date"], "scan_end": rows[-1]["date"],
        "driver_lookback_sessions": 504, "daily_states": rows,
        "daily_state_summary": {
            "sessions_scanned": len(rows),
            "price_verified_wave_candidates": [{
                "episode_id": 1, "anchor_date": rows[100]["date"],
                "peak_date": rows[220]["date"], "advance_pct": 60.0,
            }],
        },
    }


class WaveMissMatrixTests(unittest.TestCase):
    def test_anchor_windows_are_inclusive_and_no_post_anchor_candidate_leaks(self):
        result = audit_report(fixture(), control_step=30)
        self.assertEqual(result["retrospective_price_label_count"], 1)
        self.assertEqual(result["coverage"]["20"]["candidate_anchors"], 1)
        self.assertEqual(result["coverage"]["60"]["route_anchors"], 1)
        self.assertFalse(result["methodology"]["post_anchor_rows_used_for_candidate_matching"])
        self.assertFalse(result["candidate_generation_modified"])

    def test_deterministic_controls_exclude_candidate_dates(self):
        result = audit_report(fixture(), control_step=1)
        controls = result["deterministic_control_sample"]
        self.assertEqual(controls["candidate_observations"], 0)
        self.assertTrue(all(not row["candidate"] for row in controls["rows"]))
        self.assertIn("all model candidate dates", controls["sampling"])

    def test_empty_labels_and_sorted_date_guard(self):
        report = fixture()
        report["daily_state_summary"]["price_verified_wave_candidates"] = []
        result = audit_report(report)
        self.assertIsNone(result["coverage"]["120"]["candidate_coverage_pct"])
        report["daily_states"][2]["date"] = report["daily_states"][1]["date"]
        with self.assertRaises(ValueError):
            audit_report(report)


if __name__ == "__main__":
    unittest.main()
