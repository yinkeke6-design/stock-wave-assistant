import unittest

from audit_unified_mainwave_execution import next_market_session_date


class MarketCalendarT1Tests(unittest.TestCase):
    def test_next_session_skips_weekend_and_holiday(self):
        dates = ["2024-02-08", "2024-02-19", "2024-02-20"]
        self.assertEqual(next_market_session_date("2024-02-08", dates), "2024-02-19")

    def test_no_calendar_session_returns_none(self):
        self.assertIsNone(next_market_session_date("2024-12-31", ["2024-12-30"]))


if __name__ == "__main__":
    unittest.main()
