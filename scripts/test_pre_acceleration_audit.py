import unittest

from scripts.mainwave.pre_acceleration_audit import build_pre_acceleration_audit


class PreAccelerationAuditTests(unittest.TestCase):
    def test_snapshots_are_exactly_prior_session_offsets_and_outcomes_are_separate(self):
        states = []
        for i in range(100):
            states.append({
                "date": f"2020-01-{i + 1:03d}",
                "stage": "WATCH" if i < 90 else "TRIGGER",
                "status": "CLASSIFIED",
                "base_valid": False,
                "close": 10.0 + i,
                "ret20_pct": float(i),
                "long_base_evidence": {"consolidation_duration_candidates": []},
            })
        scan = {
            "code": "sh.600584",
            "scan_start": states[0]["date"],
            "scan_end": states[-1]["date"],
            "asof_rule": "date <= asof",
            "daily_states": states,
            "daily_state_summary": {
                "price_acceleration_candidates_60d_ge_30pct": [{
                    "candidate_id": 1,
                    "signal_start_date": states[80]["date"],
                    "signal_end_date": states[90]["date"],
                    "signal_sessions": 4,
                    "max_rolling_60d_return_pct": 45.0,
                    "first_signal_to_cluster_peak_pct": 12.0,
                }]
            },
        }
        report = build_pre_acceleration_audit(scan)
        episode = report["episodes"][0]
        self.assertEqual(episode["pre_event_snapshots"]["20"]["snapshot_date"], states[60]["date"])
        self.assertEqual(episode["pre_event_snapshots"]["40"]["snapshot_date"], states[40]["date"])
        self.assertEqual(episode["pre_event_snapshots"]["60"]["snapshot_date"], states[20]["date"])
        self.assertEqual(episode["pre_event_snapshots"]["20"]["features"]["ret20_pct"], 60.0)
        self.assertNotIn("max_rolling_60d_return_pct",
                         episode["pre_event_snapshots"]["20"]["features"])

    def test_insufficient_history_is_explicit_not_filled(self):
        scan = {
            "code": "sh.600584",
            "daily_states": [{"date": "2020-01-01", "close": 10}],
            "daily_state_summary": {
                "price_acceleration_candidates_60d_ge_30pct": [{
                    "candidate_id": 1, "signal_start_date": "2020-01-01"
                }]
            },
        }
        report = build_pre_acceleration_audit(scan)
        for window in ("20", "40", "60"):
            self.assertEqual(
                report["episodes"][0]["pre_event_snapshots"][window]["status"],
                "INSUFFICIENT_PRIOR_SESSIONS",
            )
            self.assertIsNone(
                report["episodes"][0]["pre_event_snapshots"][window]["features"]
            )


if __name__ == "__main__":
    unittest.main()
