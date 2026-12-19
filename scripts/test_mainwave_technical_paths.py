import unittest
from datetime import date, timedelta

from scripts.mainwave.technical_paths import compute_technical_path_evidence


def make_bars(count=150):
    rows = []
    for i in range(count):
        close = 100.0 + i * 0.08 + (3.0 if i % 12 < 6 else -3.0)
        rows.append({
            "date": f"2020-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
            "tradestatus": "1", "adj_close": close,
            "adj_high": close * 1.015, "adj_low": close * 0.985,
        })
    return rows


class TechnicalPathEvidenceTests(unittest.TestCase):
    def test_future_bars_are_excluded(self):
        bars = make_bars(100)
        baseline = compute_technical_path_evidence(bars, bars[-1]["date"])
        future = dict(bars[-1])
        future["date"] = "2030-01-01"
        future["adj_close"] = 9999
        future["adj_high"] = 10000
        bars.append(future)
        actual = compute_technical_path_evidence(bars, "2020-04-16")
        self.assertEqual(actual["sessions_available"], baseline["sessions_available"])
        self.assertEqual(actual["returns"], baseline["returns"])

    def test_missing_or_unknown_trade_status_rows_are_excluded(self):
        bars = make_bars(100)
        baseline = compute_technical_path_evidence(bars, bars[-1]["date"])
        bars[10].pop("tradestatus")
        bars[20]["tradestatus"] = ""
        bars[30]["tradestatus"] = "0"
        bars[40]["tradestatus"] = "unknown"
        result = compute_technical_path_evidence(bars, bars[-1]["date"])
        self.assertEqual(result["sessions_available"], baseline["sessions_available"] - 4)

    def test_longer_windows_are_reported_as_trading_sessions(self):
        result = compute_technical_path_evidence(make_bars(150), "2030-01-01")
        self.assertTrue(result["consolidation_windows"]["60d"]["available"])
        self.assertTrue(result["consolidation_windows"]["120d"]["available"])
        self.assertFalse(result["consolidation_windows"]["250d"]["available"])
        self.assertEqual(result["consolidation_windows"]["250d"]["sessions"], 150)

    def test_no_single_gate_or_trade_signal_is_emitted(self):
        result = compute_technical_path_evidence(make_bars(150), "2030-01-01")
        self.assertNotIn("pass", result)
        self.assertNotIn("score", result)
        self.assertNotIn("trade_signal", result)
        self.assertIn("downside_exhaustion", result)
        self.assertIn("trend_recovery", result)
        self.assertIn("breakout", result)

    def test_consolidation_duration_uses_trading_sessions_and_multiple_bands(self):
        bars = []
        start = date(2022, 1, 3)
        for i in range(80):
            close = 100.0 + (0.5 if i % 2 else -0.5)
            bars.append({"date": (start + timedelta(days=i)).isoformat(), "tradestatus": "1",
                         "adj_close": close, "adj_high": close * 1.005,
                         "adj_low": close * 0.995, "amount": 1000 + i,
                         "turn": 1.0 + i / 100.0})
        result = compute_technical_path_evidence(bars, "2022-12-31")
        bands = result["consolidation_duration_sensitivity"]
        self.assertEqual(set(bands), {"10pct", "15pct", "20pct", "30pct"})
        self.assertEqual(bands["10pct"]["sessions"], 80)
        self.assertEqual(bands["30pct"]["sessions"], 80)
        self.assertNotIn("trade_signal", bands["10pct"])

    def test_partial_amount_or_turnover_does_not_emit_ratio(self):
        bars = []
        start = date(2024, 1, 2)
        for i in range(80):
            close = 100.0 + (0.2 if i % 2 else -0.2)
            bars.append({"date": (start + timedelta(days=i)).isoformat(), "tradestatus": "1",
                         "adj_close": close, "adj_high": close * 1.005,
                         "adj_low": close * 0.995, "amount": 1000 + i,
                         "turn": 1.0 + i / 100.0})
        bars[5]["amount"] = None
        bars[65]["turn"] = None
        result = compute_technical_path_evidence(bars, "2024-12-31")
        band = result["consolidation_duration_sensitivity"]["10pct"]
        self.assertIsNone(band["amount_late_vs_early_ratio"])
        self.assertEqual(band["amount_metrics_status"], "NOT_AVAILABLE_INCOMPLETE_OR_INVALID_AMOUNT")
        self.assertIsNone(band["turnover_late_vs_early_ratio"])
        self.assertEqual(band["turnover_metrics_status"], "NOT_AVAILABLE_INCOMPLETE_OR_INVALID_TURNOVER")

    def test_prior_consolidation_survives_breakout_day(self):
        bars = []
        start = date(2023, 1, 3)
        for i in range(80):
            close = 100.0 + (0.2 if i % 2 else -0.2)
            bars.append({"date": (start + timedelta(days=i)).isoformat(), "tradestatus": "1",
                         "adj_close": close, "adj_high": close * 1.005,
                         "adj_low": close * 0.995, "amount": 1000 + i, "turn": 1.0})
        breakout_date = (start + timedelta(days=80)).isoformat()
        bars.append({"date": breakout_date, "tradestatus": "1", "adj_close": 120.0,
                     "adj_high": 121.0, "adj_low": 119.0, "amount": 5000, "turn": 5.0})
        result = compute_technical_path_evidence(bars, breakout_date)
        self.assertEqual(result["prior_consolidation_duration_sensitivity"]["10pct"]["sessions"], 80)
        self.assertEqual(result["prior_consolidation_duration_sensitivity"]["30pct"]["sessions"], 80)
        # The breakout day is itself a one-session narrow range; it must not be reported as zero.
        self.assertEqual(result["consolidation_duration_sensitivity"]["10pct"]["sessions"], 1)

    def test_consolidation_duration_is_point_in_time(self):
        bars = make_bars(80)
        base = compute_technical_path_evidence(bars, bars[-1]["date"])
        future = dict(bars[-1]); future["date"] = "2035-01-01"
        future["adj_high"] = 10000; future["adj_low"] = 1
        actual = compute_technical_path_evidence(bars + [future], bars[-1]["date"])
        self.assertEqual(base["consolidation_duration_sensitivity"], actual["consolidation_duration_sensitivity"])

    def test_future_only_or_missing_history_is_not_available(self):
        result = compute_technical_path_evidence(make_bars(20), "2000-01-01")
        self.assertEqual(result["status"], "NOT_AVAILABLE")

    def test_trailing_drawdown_is_unavailable_when_window_has_no_valid_highs(self):
        bars = make_bars(150)
        for row in bars:
            row["adj_high"] = None
        result = compute_technical_path_evidence(bars, "2030-01-01")
        self.assertIsNone(result["downside_exhaustion"]["drawdown_from_60d_high_pct"])
        self.assertIsNone(result["downside_exhaustion"]["drawdown_from_120d_high_pct"])

    def test_windows_with_partial_high_low_data_are_unavailable(self):
        bars = make_bars(250)
        bars[-10]["adj_high"] = None
        result = compute_technical_path_evidence(bars, "2030-01-01")
        self.assertFalse(result["consolidation_windows"]["250d"]["available"])
        self.assertIsNone(result["downside_exhaustion"]["drawdown_from_60d_high_pct"])
        self.assertIsNone(result["downside_exhaustion"]["drawdown_from_120d_high_pct"])

    def test_low_structure_and_breakout_require_complete_windows(self):
        bars = make_bars(100)
        bars[-5]["adj_low"] = None
        bars[-2]["adj_high"] = None
        result = compute_technical_path_evidence(bars, "2030-01-01")
        self.assertIsNone(result["downside_exhaustion"]["recent_20d_low_vs_prior_60d_low_pct"])
        self.assertIsNone(result["breakout"]["close_vs_prior_60d_high_pct"])

    def test_trailing_drawdown_is_unavailable_when_window_highs_are_incomplete(self):
        bars = make_bars(150)
        for row in bars[-60:]:
            row["adj_high"] = None
        bars[-1]["adj_high"] = 140.0
        result = compute_technical_path_evidence(bars, "2030-01-01")
        self.assertIsNone(result["downside_exhaustion"]["drawdown_from_60d_high_pct"])


if __name__ == "__main__":
    unittest.main()
