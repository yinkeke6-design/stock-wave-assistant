import unittest
from datetime import date, timedelta

from scripts.mainwave.pre_acceleration_audit import build_pre_acceleration_audit


class PreAccelerationAuditTests(unittest.TestCase):
    def test_snapshots_are_prior_session_offsets_and_outcomes_are_separate(self):
        states = []
        start = date(2020, 1, 1)
        for i in range(100):
            states.append({
                "date": (start + timedelta(days=i)).isoformat(),
                "stage": "WATCH" if i < 90 else "TRIGGER",
                "status": "CLASSIFIED",
                "base_valid": False,
                "close": 10.0 + i,
                "ret20_pct": float(i),
                "long_base_evidence": {"consolidation_duration_candidates": []},
                "technical_path_evidence": {"status": "AVAILABLE", "volatility": {"recent_to_prior_volatility_ratio": i / 100.0}},
            })
        scan = {
            "code": "sh.600584",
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
        self.assertEqual(episode["pre_event_snapshots"]["20"]["features"]["technical_path_evidence"]["volatility"]["recent_to_prior_volatility_ratio"], 0.6)
        self.assertNotIn("max_rolling_60d_return_pct",
                         episode["pre_event_snapshots"]["20"]["features"])
        self.assertAlmostEqual(
            episode["pre_event_snapshots"]["20"]["forward_close_returns_pct"]["20"],
            (states[80]["close"] / states[60]["close"] - 1) * 100,
            places=3,
        )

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
            self.assertEqual(report["episodes"][0]["pre_event_snapshots"][window]["status"],
                             "INSUFFICIENT_PRIOR_SESSIONS")
            self.assertIsNone(report["episodes"][0]["pre_event_snapshots"][window]["features"])

    def test_controls_are_same_year_and_excluded_near_events_without_outcome_selection(self):
        start = date(2020, 1, 1)
        states = []
        for i in range(500):
            states.append({
                "date": (start + timedelta(days=i)).isoformat(),
                "close": 10.0 + i * 0.02,
                "stage": None,
                "base_valid": False,
            })
        event_index = 150
        scan = {
            "code": "sh.600584",
            "daily_states": states,
            "daily_state_summary": {
                "price_acceleration_candidates_60d_ge_30pct": [{
                    "candidate_id": 1,
                    "signal_start_date": states[event_index]["date"],
                    "signal_end_date": states[event_index + 10]["date"],
                    "signal_sessions": 5,
                }]
            },
        }
        report = build_pre_acceleration_audit(scan)
        controls = report["event_vs_control_comparison"]["20"]["controls_by_event"][0]
        self.assertEqual(controls["selection_rule"].find("outcome-blind") >= 0, True)
        for control in controls["control_dates"]:
            self.assertEqual(control["date"][:4], states[event_index - 20]["date"][:4])
            control_index = next(i for i, row in enumerate(states) if row["date"] == control["date"])
            self.assertGreater(abs(control_index - event_index), 120)
            self.assertLess(control_index, event_index - 20, "control date must precede the event snapshot")
        self.assertLessEqual(len(controls["control_dates"]), 10)
        self.assertEqual(report["control_design"]["selection_uses_future_outcomes"], False)
        comparison = report["event_vs_control_comparison"]["20"]
        self.assertEqual(comparison["matched_event_snapshot_count"], 1)
        self.assertEqual(comparison["unmatched_event_snapshot_count"], 0)
        self.assertEqual(comparison["unique_control_dates_count"], len(controls["control_dates"]))
        self.assertIn("paired_event_minus_peer_control_median_pct", comparison)


    def test_pooled_controls_are_deduplicated_when_events_share_the_same_peer_dates(self):
        start = date(2020, 1, 1)
        states = [
            {
                "date": (start + timedelta(days=i)).isoformat(),
                "close": 10.0 + i * 0.01,
                "stage": None,
                "base_valid": False,
            }
            for i in range(300)
        ]
        scan = {
            "code": "sh.600584",
            "daily_states": states,
            "daily_state_summary": {
                "price_acceleration_candidates_60d_ge_30pct": [
                    {
                        "candidate_id": 1,
                        "signal_start_date": states[150]["date"],
                        "signal_end_date": states[155]["date"],
                        "signal_sessions": 4,
                    },
                    {
                        "candidate_id": 2,
                        "signal_start_date": states[190]["date"],
                        "signal_end_date": states[195]["date"],
                        "signal_sessions": 4,
                    },
                ]
            },
        }

        report = build_pre_acceleration_audit(scan)
        comparison = report["event_vs_control_comparison"]["20"]

        self.assertEqual(comparison["matched_event_snapshot_count"], 2)
        self.assertEqual(comparison["control_observation_count_with_repeats"], 20)
        self.assertEqual(comparison["unique_control_dates_count"], 10)
        self.assertEqual(comparison["repeated_control_observations"], 10)
        self.assertEqual(len(comparison["controls_by_event"]), 2)
        first_dates = {
            row["date"] for row in comparison["controls_by_event"][0]["control_dates"]
        }
        second_dates = {
            row["date"] for row in comparison["controls_by_event"][1]["control_dates"]
        }
        self.assertEqual(first_dates, second_dates)


if __name__ == "__main__":
    unittest.main()
