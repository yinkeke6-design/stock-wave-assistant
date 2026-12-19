import unittest

from mainwave.stage_machine import evaluate_stage


def sample_technical(*, medium_base=True):
    path = {
        "status": "AVAILABLE",
        "consolidation_duration_sensitivity": {},
        "prior_consolidation_duration_sensitivity": {},
        "downside_exhaustion": {
            "recent_20d_low_vs_prior_60d_low_pct": 2.0 if medium_base else -2.0
        },
        "volatility": {"recent_to_prior_volatility_ratio": 0.92},
    }
    if medium_base:
        path["consolidation_duration_sensitivity"] = {
            "30pct": {"sessions": 80, "range_width_pct": 24.0}
        }
    return {
        "status": "COMPUTED_REAL_OHLCV",
        "asof_date": "2024-05-20",
        "tradable_bars_le_asof": 100,
        "adj_close": 10.5,
        "ma20": 10.2,
        "ma60": 10.0,
        "ma120": None,
        "stock_ret20_pct": 2.0,
        "stock_ret60_pct": 1.0,
        "pos_in_250d_pct": None,
        "day_volume_ratio_vs_20d": 1.0,
        "ma_bullish_aligned": False,
        "vcp": {"vcp_contracting": False},
        "false_breakdown_reclaim": False,
        "technical_path_evidence": path,
    }


class FlexibleBaseObservationTests(unittest.TestCase):
    def test_medium_consolidation_can_enter_watch_without_long_base(self):
        result = evaluate_stage(technical=sample_technical(medium_base=True))
        self.assertFalse(result["legacy_long_base_valid"])
        self.assertTrue(result["flexible_base_valid"])
        self.assertEqual(result["stage"], "WATCH")
        self.assertEqual(result["stage_path"], "FLEXIBLE_BASE")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_no_base_evidence_does_not_create_watch(self):
        technical = sample_technical(medium_base=False)
        technical["technical_path_evidence"]["volatility"]["recent_to_prior_volatility_ratio"] = 1.1
        result = evaluate_stage(technical=technical)
        self.assertFalse(result["flexible_base_valid"])
        self.assertIsNone(result["stage"])
        self.assertEqual(result["trade_signal"], "NONE")


if __name__ == "__main__":
    unittest.main()
