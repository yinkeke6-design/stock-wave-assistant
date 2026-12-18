from __future__ import annotations

import unittest
from datetime import date, timedelta

from mainwave.changdian_policy_event_study import analyze_security_path, build_report


def make_bars(code: str, multiplier: float = 1.0):
    event = date(2014, 6, 26)
    dates = []
    cursor = event
    while len(dates) < 51:
        cursor -= timedelta(days=1)
        if cursor.weekday() < 5:
            dates.insert(0, cursor.isoformat())
    dates.append(event.isoformat())
    cursor = event
    while len(dates) < 100:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            dates.append(cursor.isoformat())
    bars = []
    for i, day in enumerate(dates):
        close = (100.0 + i) * multiplier
        bars.append({
            "date": day,
            "tradestatus": "1",
            "adj_open": close - 0.5,
            "adj_close": close,
        })
    return bars


class ChangdianPolicyEventStudyTests(unittest.TestCase):
    def test_t1_entry_and_horizon_are_trading_session_based(self):
        bars = make_bars("sh.600584")
        # Ensure a monotonic, unique session calendar around the event.
        for i, row in enumerate(bars):
            row["date"] = f"2014-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
        bars[50]["date"] = "2014-06-26"
        bars.sort(key=lambda x: x["date"])
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["t1_open_execution"]["entry_date"], bars[51]["date"])
        self.assertEqual(result["t1_open_execution"]["horizons"]["20"]["exit_date"], bars[70]["date"])

    def test_suspension_skips_to_next_tradable_bar(self):
        bars = make_bars("sh.600584")
        for i, row in enumerate(bars):
            row["date"] = f"2014-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
        bars[50]["date"] = "2014-06-26"
        bars[51]["tradestatus"] = "0"
        bars.sort(key=lambda x: x["date"])
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        self.assertEqual(result["t1_open_execution"]["entry_date"], bars[52]["date"])

    def test_report_marks_peer_relative_comparison(self):
        data = {
            "sh.600584": make_bars("sh.600584", 1.0),
            "sz.002156": make_bars("sz.002156", 1.1),
            "sz.002185": make_bars("sz.002185", 0.9),
        }
        for rows in data.values():
            for i, row in enumerate(rows):
                row["date"] = f"2014-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
            rows[50]["date"] = "2014-06-26"
            rows.sort(key=lambda x: x["date"])
        report = build_report(data, event_date="2014-06-26")
        self.assertEqual(report["schema_version"], "changdian-policy-peer-event-study-v1")
        self.assertEqual(report["relative_strength"]["20"]["peer_count"], 2)
        self.assertEqual(report["securities"]["sh.600584"]["status"], "AVAILABLE")


if __name__ == "__main__":
    unittest.main()
