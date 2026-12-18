import unittest
from datetime import date, timedelta

from scripts.mainwave.market_engine import _compute_vcp_contractions, compute_technical_features
from scripts.test_pre_acceleration_audit import PreAccelerationAuditTests  # shared PR regression coverage


def make_bars(count):
    rows = []
    start = date(2020, 1, 1)
    for i in range(count):
        close = 10.0 + i * 0.01
        rows.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
            "adj_open": close, "adj_high": close * 1.01, "adj_low": close * 0.99,
            "adj_close": close, "backAdjustFactor": 1.0, "volume": 1000.0,
            "amount": 10000.0, "turn": 1.0, "tradestatus": "1",
            "pctChg": 0.1, "isST": "0",
        })
    return rows


class TechnicalWindowIntegrityTests(unittest.TestCase):
    def test_short_history_never_masquerades_as_120_or_250_sessions(self):
        bars = make_bars(65)
        result = compute_technical_features("sh.600584", bars[-1]["date"], bars_override=bars)
        self.assertIsNone(result["base_120d_width_pct"])
        self.assertIsNone(result["base_250d_width_pct"])
        self.assertIsNone(result["base_6_to_24m_width_pct"])
        self.assertIsNone(result["pos_in_250d_pct"])

    def test_130_sessions_support_120d_and_6_to_24m_proxy_but_not_250d(self):
        bars = make_bars(130)
        result = compute_technical_features("sh.600584", bars[-1]["date"], bars_override=bars)
        self.assertIsNotNone(result["base_120d_width_pct"])
        self.assertIsNone(result["base_250d_width_pct"])
        self.assertIsNotNone(result["base_6_to_24m_width_pct"])
        self.assertIsNone(result["pos_in_250d_pct"])

    def test_missing_high_low_in_120_session_window_blocks_width_and_position(self):
        bars = make_bars(260)
        bars[-5]["adj_high"] = None
        result = compute_technical_features("sh.600584", bars[-1]["date"], bars_override=bars)
        self.assertIsNone(result["base_120d_width_pct"])
        self.assertIsNone(result["base_250d_width_pct"])
        self.assertIsNone(result["pos_in_250d_pct"])

    def test_non_positive_high_is_not_valid_window_evidence(self):
        bars = make_bars(260)
        bars[-7]["adj_high"] = 0
        result = compute_technical_features("sh.600584", bars[-1]["date"], bars_override=bars)
        self.assertIsNone(result["base_120d_width_pct"])
        self.assertIsNone(result["base_250d_width_pct"])
        self.assertIsNone(result["pos_in_250d_pct"])

    def test_false_breakdown_needs_full_80_session_window_and_complete_lows(self):
        bars = make_bars(79)
        result = compute_technical_features("sh.600584", bars[-1]["date"], bars_override=bars)
        self.assertFalse(result["false_breakdown_reclaim"])
        bars = make_bars(80)
        bars[-10]["adj_low"] = None
        result = compute_technical_features("sh.600584", bars[-1]["date"], bars_override=bars)
        self.assertFalse(result["false_breakdown_reclaim"])

    def test_vcp_segment_with_zero_high_is_unavailable(self):
        bars = make_bars(120)
        bars[-3]["adj_high"] = 0
        result = _compute_vcp_contractions(bars)
        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertFalse(result["vcp_contracting"])

    def test_vcp_segment_with_missing_high_low_is_unavailable(self):
        bars = make_bars(120)
        bars[-3]["adj_low"] = None
        result = _compute_vcp_contractions(bars)
        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertFalse(result["vcp_contracting"])
        self.assertEqual(result["contraction_ranges_pct"], [])


if __name__ == "__main__":
    unittest.main()
