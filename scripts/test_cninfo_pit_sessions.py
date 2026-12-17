import unittest
from datetime import date

from scripts.cninfo_pit_sessions import first_eligible_session


class TestCNINFOPITSessionMapping(unittest.TestCase):
    def test_date_only_skips_publication_day(self):
        sessions = ["2024-04-08", "2024-04-09", "2024-04-10"]
        self.assertEqual(
            first_eligible_session("2024-04-08", "DATE_ONLY", sessions),
            "2024-04-09",
        )

    def test_unverified_clock_is_treated_like_date_only(self):
        sessions = ["2018-10-12", "2018-10-15", "2018-10-16"]
        self.assertEqual(
            first_eligible_session("2018-10-12", "CLOCK_TIME_UNVERIFIED", sessions),
            "2018-10-15",
        )

    def test_weekend_and_holiday_are_taken_from_exchange_calendar(self):
        # Calendar intentionally omits weekend and an exchange holiday.
        sessions = ["2024-04-03", "2024-04-08", "2024-04-09"]
        self.assertEqual(
            first_eligible_session("2024-04-04", "DATE_ONLY", sessions),
            "2024-04-08",
        )

    def test_accepts_date_objects_and_deduplicates_sessions(self):
        sessions = [date(2024, 4, 9), date(2024, 4, 9), date(2024, 4, 10)]
        self.assertEqual(
            first_eligible_session(date(2024, 4, 9), "DATE_ONLY", sessions),
            "2024-04-10",
        )

    def test_unknown_or_missing_time_quality_fails_closed(self):
        for quality in ("MISSING", "", None, "VERIFIED"):
            with self.subTest(quality=quality):
                with self.assertRaises(ValueError):
                    first_eligible_session("2024-04-08", quality, ["2024-04-09"])

    def test_empty_calendar_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "supplied session calendar"):
            first_eligible_session("2024-04-08", "DATE_ONLY", [])

    def test_no_future_session_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "no later"):
            first_eligible_session("2024-04-10", "DATE_ONLY", ["2024-04-09"])

    def test_invalid_date_fails_closed(self):
        with self.assertRaises(ValueError):
            first_eligible_session("2024-02-30", "DATE_ONLY", ["2024-03-01"])


if __name__ == "__main__":
    unittest.main()

# Research-branch CI trigger: PIT session mapping tests are part of the CNINFO audit gate.
