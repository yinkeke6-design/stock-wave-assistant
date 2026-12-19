import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from scripts.scan_mainwave_history import compact_state, summarize_timeline, run_scan


class MainWaveRollingScanTests(unittest.TestCase):
    def test_consecutive_same_state_is_one_episode(self):
        rows = [
            {"date": "2020-01-02", "stage": "WATCH", "status": "CONTINUATION_OBSERVATION",
             "stage_path": "CONTINUATION", "continuation_status": "OBSERVATION_CANDIDATE",
             "continuation_eligible": True, "trade_signal": "NONE"},
            {"date": "2020-01-03", "stage": "WATCH", "status": "CONTINUATION_OBSERVATION",
             "stage_path": "CONTINUATION", "continuation_status": "OBSERVATION_CANDIDATE",
             "continuation_eligible": True, "trade_signal": "NONE"},
        ]
        result = summarize_timeline(rows)
        self.assertEqual(result["state_episode_count"], 1)
        self.assertEqual(result["state_episodes"][0]["sessions"], 2)
        self.assertEqual(result["continuation_observation_days"], 2)
        self.assertEqual(result["explicit_trade_signals"], 0)

    def test_stage_path_change_is_recorded_as_transition(self):
        rows = [
            {"date": "2020-01-02", "stage": "BASE", "status": "CLASSIFIED",
             "stage_path": "LONG_BASE", "continuation_status": "NOT_QUALIFIED",
             "continuation_eligible": False},
            {"date": "2020-01-03", "stage": "WATCH", "status": "CONTINUATION_OBSERVATION",
             "stage_path": "CONTINUATION", "continuation_status": "OBSERVATION_CANDIDATE",
             "continuation_eligible": True},
        ]
        result = summarize_timeline(rows)
        self.assertEqual(result["state_episode_count"], 2)
        self.assertEqual(len(result["state_transitions"]), 1)
        self.assertEqual(result["state_transitions"][0]["to"]["stage_path"], "CONTINUATION")
        self.assertEqual(result["first_seen_by_stage"]["BASE"], "2020-01-02")
        self.assertEqual(result["first_seen_by_stage"]["WATCH"], "2020-01-03")

    def test_unclassified_sessions_are_counted_not_hidden(self):
        rows = [
            {"date": "2020-01-02", "stage": None, "status": "BLOCKED_DATA_GAP",
             "stage_path": None, "continuation_status": "BLOCKED_DATA_GAP",
             "continuation_eligible": False},
        ]
        result = summarize_timeline(rows)
        self.assertEqual(result["stage_days"], {"NONE": 1})
        self.assertEqual(result["status_days"], {"BLOCKED_DATA_GAP": 1})
        self.assertEqual(result["explicit_trade_signals"], 0)

    def test_structural_exit_is_recorded_but_not_a_trade_signal(self):
        technical = {
            "asof_date": "2020-01-06",
            "status": "COMPUTED_REAL_OHLCV",
            "tradable_bars_le_asof": 300,
            "adj_close": 9.0,
            "ma20": 8.0,
            "ma60": 10.0,
            "ma120": 11.0,
            "stock_ret20_pct": -2.0,
            "stock_ret60_pct": -5.0,
            "base_120d_width_pct": 30.0,
            "base_250d_width_pct": 50.0,
            "base_6_to_24m_width_pct": 70.0,
            "ma_bullish_aligned": False,
        }
        state = compact_state(technical, {"stage": "BASE", "continuation_path": {}})
        self.assertTrue(state["structural_exit_observation"])
        self.assertFalse(state["structural_exit_is_trade_signal"])
        self.assertEqual(state["trade_signal"], "NONE")


    def test_compact_state_persists_parallel_dynamic_base_paths(self):
        technical = {
            "asof_date": "2020-01-06",
            "status": "COMPUTED_REAL_OHLCV",
            "tradable_bars_le_asof": 300,
            "adj_close": 9.0, "ma20": 8.0, "ma60": 10.0, "ma120": 11.0,
            "stock_ret20_pct": -2.0, "stock_ret60_pct": -5.0,
            "base_120d_width_pct": 30.0, "base_250d_width_pct": 50.0,
            "base_6_to_24m_width_pct": 70.0, "ma_bullish_aligned": False,
            "technical_path_evidence": {
                "status": "AVAILABLE",
                "consolidation_duration_sensitivity": {
                    "10pct": {"sessions": 75, "range_width_pct": 9.5},
                    "15pct": {"sessions": 80, "range_width_pct": 12.0},
                },
                "prior_consolidation_duration_sensitivity": {},
                "downside_exhaustion": {
                    "recent_20d_low_vs_prior_60d_low_pct": 2.0
                },
                "volatility": {"recent_to_prior_volatility_ratio": 0.8},
            },
            "false_breakdown_reclaim": None,
        }
        state = compact_state(technical, {"stage": None, "continuation_path": {}})
        dynamic = state["dynamic_base_candidates"]
        self.assertEqual(dynamic["status"], "AVAILABLE")
        self.assertIn("BOX_BASE", dynamic["candidate_paths"])
        self.assertIn("RISING_LOWS", dynamic["candidate_paths"])
        self.assertIn("VOLATILITY_CONTRACTION", dynamic["candidate_paths"])
        self.assertEqual(dynamic["paths"]["FALSE_BREAK_RECLAIM"]["status"], "UNAVAILABLE")
        self.assertEqual(dynamic["paths"]["FUNDAMENTAL_REVALUATION"]["status"], "UNAVAILABLE")
        self.assertTrue(dynamic["legacy_base_gate_unchanged"])
        self.assertEqual(dynamic["trade_signal"], "NONE")
        self.assertEqual(state["trade_signal"], "NONE")

    def test_compact_state_applies_fundamental_pit_cutoff(self):
        technical = {
            "asof_date": "2014-01-06", "status": "COMPUTED_REAL_OHLCV",
            "tradable_bars_le_asof": 300, "adj_close": 10.0,
            "ma20": 10.0, "ma60": 10.0, "ma120": 10.0,
            "stock_ret20_pct": 0.0, "stock_ret60_pct": 0.0,
            "base_120d_width_pct": 30.0, "base_250d_width_pct": 50.0,
            "base_6_to_24m_width_pct": 70.0, "ma_bullish_aligned": False,
            "technical_path_evidence": {"status": "NOT_AVAILABLE"},
        }
        events = [
            {"first_public_date": "2013-12-07", "pit_verified": True,
             "beneficiary_verified": True, "event_type": "CAPACITY_EXPANSION",
             "source_id": "verified-pre-asof"},
            {"first_public_date": "2014-04-17", "pit_verified": True,
             "beneficiary_verified": True, "event_type": "ANNUAL_REPORT",
             "source_id": "future-report"},
            {"first_public_date": "2013-12-07", "pit_verified": False,
             "beneficiary_verified": True, "event_type": "UNVERIFIED",
             "source_id": "unverified"},
        ]
        state = compact_state(technical, {"stage": None, "continuation_path": {}},
                              fundamental_events=events)
        path = state["dynamic_base_candidates"]["paths"]["FUNDAMENTAL_REVALUATION"]
        self.assertEqual(path["status"], "CANDIDATE")
        self.assertEqual([x["source_id"] for x in path["evidence"]["qualifying_events"]],
                         ["verified-pre-asof"])


    def test_run_scan_passes_only_matching_asof_pit_events(self):
        bars = [{"date": "2020-01-02", "tradestatus": "1", "adj_close": 10.0}]
        technical = {
            "asof_date": "2020-01-02", "status": "COMPUTED_REAL_OHLCV",
            "technical_path_evidence": {"status": "NOT_AVAILABLE"},
            "false_breakdown_reclaim": None,
        }
        events = {
            "2020-01-02": [{
                "first_public_date": "2019-12-20", "pit_verified": True,
                "beneficiary_verified": True, "event_type": "CAPACITY_EXPANSION",
                "source_id": "issuer-filing-20191220",
            }],
            "2020-01-03": [{
                "first_public_date": "2020-01-03", "pit_verified": True,
                "beneficiary_verified": True, "event_type": "FUTURE_FOR_NEXT_DAY",
                "source_id": "must-not-carry-back",
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "scan.json"
            with patch("scripts.scan_mainwave_history.load_stock_bars", return_value=bars), \
                 patch("scripts.scan_mainwave_history.compute_technical_features", return_value=technical), \
                 patch("scripts.scan_mainwave_history.evaluate_stage",
                       side_effect=[{"base_valid": False, "stage": None, "continuation_path": {}},
                                    {"stage": None, "continuation_path": {}}]), \
                 patch("scripts.scan_mainwave_history.advance_base_lifecycle",
                       return_value={"state": None, "status": "NOT_ESTABLISHED"}):
                report = run_scan("sh.600584", output,
                                  fundamental_events_by_date=events)
        dynamic = report["daily_states"][0]["dynamic_base_candidates"]
        path = dynamic["paths"]["FUNDAMENTAL_REVALUATION"]
        self.assertEqual(path["status"], "CANDIDATE")
        self.assertEqual(path["evidence"]["qualifying_events"][0]["source_id"],
                         "issuer-filing-20191220")
        self.assertNotIn("must-not-carry-back",
                         [x["source_id"] for x in path["evidence"]["qualifying_events"]])


if __name__ == "__main__":
    unittest.main()
