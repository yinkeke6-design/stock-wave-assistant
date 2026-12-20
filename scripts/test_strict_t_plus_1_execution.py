import unittest

from mainwave.market_engine import simulate_forward_execution


class StrictTPlusOneExecutionTests(unittest.TestCase):
    def _bars(self, next_bar):
        return [
            {"date": "2024-01-02", "open": 10, "high": 10, "low": 10, "close": 10,
             "adj_open": 10, "adj_high": 10, "adj_low": 10, "adj_close": 10,
             "tradestatus": "1", "pctChg": 0, "isST": "0", "backAdjustFactor": 1},
            next_bar,
            {"date": "2024-01-04", "open": 11, "high": 11.2, "low": 10.8, "close": 11,
             "adj_open": 11, "adj_high": 11.2, "adj_low": 10.8, "adj_close": 11,
             "tradestatus": "1", "pctChg": 10, "isST": "0", "backAdjustFactor": 1},
            {"date": "2024-01-05", "open": 11, "high": 11.2, "low": 10.8, "close": 11,
             "adj_open": 11, "adj_high": 11.2, "adj_low": 10.8, "adj_close": 11,
             "tradestatus": "1", "pctChg": 0, "isST": "0", "backAdjustFactor": 1},
        ]

    def test_strict_mode_blocks_suspended_t_plus_one_instead_of_delaying(self):
        t1 = {"date": "2024-01-03", "open": 10, "high": 10, "low": 10, "close": 10,
              "adj_open": 10, "adj_high": 10, "adj_low": 10, "adj_close": 10,
              "tradestatus": "0", "pctChg": 0, "isST": "0", "backAdjustFactor": 1}
        result = simulate_forward_execution("sh.600584", "2024-01-02", bars_override=self._bars(t1))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["reason"], "T_PLUS_1_SUSPENDED_OR_INVALID")
        self.assertEqual(result["entry_attempt_date"], "2024-01-03")

    def test_explicit_delayed_entry_sensitivity_can_still_be_requested(self):
        t1 = {"date": "2024-01-03", "open": 0, "high": 0, "low": 0, "close": 0,
              "adj_open": 0, "adj_high": 0, "adj_low": 0, "adj_close": 0,
              "tradestatus": "0", "pctChg": 0, "isST": "0", "backAdjustFactor": 1}
        result = simulate_forward_execution(
            "sh.600584", "2024-01-02", bars_override=self._bars(t1),
            strict_t_plus_1_only=False,
        )
        self.assertEqual(result["status"], "SIMULATED")
        self.assertEqual(result["actual_entry_date"], "2024-01-04")
        self.assertFalse(result["t_plus_1_only"])


if __name__ == "__main__":
    unittest.main()
