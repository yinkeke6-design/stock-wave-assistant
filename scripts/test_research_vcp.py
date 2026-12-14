#!/usr/bin/env python3
"""Regression and verification tests for EXP-VCP-001 strategy suite."""

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))
import research_rigorous_wave as rrw


class TestVcpResearchSuite(unittest.TestCase):
    def test_vcp_spec_registration(self):
        expected_ids = {
            "VCP_STAGE2_BASE_V1": ("EXP-VCP-001", 20, -0.06, 0.08),
            "VCP_STAGE2_LEADER_TOP10": ("EXP-VCP-001-LEADER", 20, -0.06, 0.08),
            "VCP_STAGE2_TIGHT_H25": ("EXP-VCP-001-H25", 25, -0.055, 0.06),
        }
        for sid, (exp_id, hold, stop, t3_max) in expected_ids.items():
            self.assertIn(sid, rrw.STRATEGIES)
            spec = rrw.STRATEGIES[sid]
            self.assertEqual(spec.experiment_id, exp_id)
            self.assertEqual(spec.mode, "vcp_stage2_breakout")
            self.assertEqual(spec.hold_sessions, hold)
            self.assertAlmostEqual(spec.stop_loss_pct, stop)
            self.assertAlmostEqual(spec.vcp_t3_range_max, t3_max)
            self.assertGreater(spec.risk_budget_per_trade, 0.0)
            self.assertGreaterEqual(spec.regime_risk_off_b60, 0.20)
            self.assertGreater(spec.trailing_stop_pct, 0.0)

    def test_synthetic_audit_tests(self):
        report = rrw.run_synthetic_audit_tests()
        self.assertTrue(report.get("all_passed"))
        case_names = [c["case"] for c in report.get("cases", [])]
        self.assertIn("vcp_tight_stop_and_T1_execution", case_names)

    def test_vcp_simulation_risk_off_exit(self):
        spec = rrw.STRATEGIES["VCP_STAGE2_BASE_V1"]
        cal = ["2024-05-06", "2024-05-07", "2024-05-08", "2024-05-09"]
        bars = {
            ("2024-05-07", "sh.600001"): {
                "o": 10.0, "l": 9.9, "c": 10.1,
                "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0,
                "seg_id": 0, "scale_seg_id": 0,
            },
            ("2024-05-08", "sh.600001"): {
                "o": 10.1, "l": 10.0, "c": 10.05,
                "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0,
                "seg_id": 0, "scale_seg_id": 0,
            },
            ("2024-05-09", "sh.600001"): {
                "o": 10.0, "l": 9.9, "c": 10.0,
                "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0,
                "seg_id": 0, "scale_seg_id": 0,
            },
        }
        sigs = {"2024-05-06": [(2.5, "sh.600001", 10.0, "VCP", 0.50, 8e7, 0.02, 0.75)]}
        # Simulate risk-off trigger on 2024-05-08
        res = rrw.run_simulation(
            cal, sigs, bars, {"sh.600001": "2024-05-09"}, {}, spec,
            0.00175, 0.00325, risk_off_dates={"2024-05-08"},
        )
        self.assertEqual(res["total_trades"], 1)
        self.assertEqual(res["audit_telemetry"]["t1_violations"], 0)
        self.assertEqual(res["audit_telemetry"]["market_breadth_exit_triggers"], 1)


if __name__ == "__main__":
    unittest.main()
