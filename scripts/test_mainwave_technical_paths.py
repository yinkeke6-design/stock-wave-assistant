import unittest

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
        for i in range(80):
            close = 100.0 + (0.5 if i % 2 else -0.5)
            bars.append({"date": f"2022-01-{i+1:02d}", "tradestatus": "1",
                         "adj_close": close, "adj_high": close * 1.005,
                         "adj_low": close * 0.995, "amount": 1000 + i,
                         "turn": 1.0 + i / 100.0})
        result = compute_technical_path_evidence(bars, "2022-04-01")
        bands = result["consolidation_duration_sensitivity"]
        self.assertEqual(set(bands), {"10pct", "15pct", "20pct", "30pct"})
        self.assertEqual(bands["10pct"]["sessions"], 80)
        self.assertEqual(bands["30pct"]["sessions"], 80)
        self.assertNotIn("trade_signal", bands["10pct"])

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


if __name__ == "__main__":
    unittest.main()
