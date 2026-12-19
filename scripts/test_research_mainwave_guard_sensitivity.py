import unittest
from research_mainwave_guard_sensitivity import blockers, scenario


class GuardSweepTests(unittest.TestCase):
    def test_extension_block_is_point_in_time(self):
        row = {"unified_mainwave_observation": {"technical_context_asof": {"ret20_pct": 55, "ret60_pct": 90, "pos250_pct": 88}}}
        cfg = {"ext_ret20": 50, "ext_ret60": 80, "ext_pos250": 80, "weak_ret20_max": 5, "weak_ret60_min": 20, "cooldown": 0}
        self.assertEqual(blockers(row, cfg), ["EXTENSION"])

    def test_weak_trend_block(self):
        row = {"unified_mainwave_observation": {"technical_context_asof": {"ret20_pct": 2, "ret60_pct": 30, "pos250_pct": 55, "ma20": 70, "ma60": 80}}}
        cfg = {"ext_ret20": 50, "ext_ret60": 80, "ext_pos250": 80, "weak_ret20_max": 5, "weak_ret60_min": 20, "cooldown": 0}
        self.assertEqual(blockers(row, cfg), ["WEAK_TREND"])

    def test_future_return_is_ignored(self):
        row = {"date": "d1", "close": 10, "future_return": 999, "unified_mainwave_observation": {"candidate": True, "technical_context_asof": {"ret20_pct": 2, "ret60_pct": 3, "pos250_pct": 40, "ma20": 11, "ma60": 10}}}
        report = {"daily_state_summary": {"price_verified_wave_candidates": []}}
        cfg = {"ext_ret20": 50, "ext_ret60": 80, "ext_pos250": 80, "weak_ret20_max": 5, "weak_ret60_min": 20, "cooldown": 0}
        out = scenario([row, dict(row, date="d2", close=11)], report, cfg)
        self.assertEqual(out["candidate_days"], 2)

    def test_cooldown_suppresses_immediate_candidate_revival(self):
        cfg = {"ext_ret20": 50, "ext_ret60": 80, "ext_pos250": 80, "weak_ret20_max": 5, "weak_ret60_min": 20, "cooldown": 3}
        rows = []
        for date in ("d1", "d2", "d3", "d4", "d5", "d6"):
            rows.append({"date": date, "close": 10, "unified_mainwave_observation": {"candidate": True, "technical_context_asof": {"ret20_pct": 2, "ret60_pct": 3, "pos250_pct": 40, "ma20": 11, "ma60": 10}}})
        rows[1]["unified_mainwave_observation"]["technical_context_asof"].update({"ret20_pct": 60, "ret60_pct": 90, "pos250_pct": 90})
        out = scenario(rows, {"daily_state_summary": {"price_verified_wave_candidates": []}}, cfg)
        self.assertEqual(out["candidate_days"], 3)


if __name__ == "__main__":
    unittest.main()
