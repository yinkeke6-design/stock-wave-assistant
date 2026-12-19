from __future__ import annotations

import unittest
from datetime import date, timedelta

from mainwave.changdian_policy_event_study import analyze_security_path, build_report

# Event-study tests use trading-session indices, never calendar-day offsets.


def make_bars(code: str, multiplier: float = 1.0):
    event = date(2014, 6, 26)
    dates = []
    cursor = event
    while len(dates) < 50:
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
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["t1_open_execution"]["entry_date"], bars[51]["date"])
        self.assertEqual(result["t1_open_execution"]["horizons"]["20"]["exit_date"], bars[71]["date"])

    def test_suspension_skips_to_next_tradable_bar(self):
        bars = make_bars("sh.600584")
        bars[51]["tradestatus"] = "0"
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        self.assertEqual(result["t1_open_execution"]["entry_date"], bars[52]["date"])
        self.assertEqual(result["t1_open_execution"]["scheduled_t1_date"], bars[51]["date"])
        self.assertEqual(result["t1_open_execution"]["entry_delay_sessions"], 1)
        self.assertEqual(result["t1_open_execution"]["status"], "DELAYED_ENTRY_AFTER_SUSPENSION")

    def test_price_path_return_does_not_claim_proven_open_fill(self):
        bars = make_bars("sh.600584")
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        execution = result["t1_open_execution"]
        self.assertEqual(
            execution["fillability_status"],
            "NOT_VERIFIED_NO_AUCTION_OR_LIMIT_QUEUE_DATA",
        )
        self.assertEqual(
            execution["return_interpretation"],
            "PRICE_PATH_PROXY_NOT_PROVEN_EXECUTABLE_FILL",
        )
        self.assertEqual(execution["status"], "AVAILABLE_PRICE_PATH_ONLY")

    def test_holding_horizon_uses_exchange_sessions_and_flags_delayed_exit(self):
        bars = make_bars("sh.600584")
        bars[56]["tradestatus"] = "0"
        result = analyze_security_path(
            "sh.600584", "长电科技", bars, event_date="2014-06-26", horizons=(5,)
        )
        horizon = result["t1_open_execution"]["horizons"]["5"]
        self.assertEqual(horizon["scheduled_exit_date"], bars[56]["date"])
        self.assertEqual(horizon["exit_date"], bars[57]["date"])
        self.assertEqual(horizon["status"], "DELAYED_EXIT_AFTER_SUSPENSION")

    def test_missing_stock_bar_uses_shared_market_calendar_for_t1_delay(self):
        bars = make_bars("sh.600584")
        market_calendar = [row["date"] for row in bars]
        scheduled_t1 = bars[51]["date"]
        del bars[51]  # A suspended/missing stock bar is still a market session.
        result = analyze_security_path(
            "sh.600584", "长电科技", bars,
            event_date="2014-06-26", trading_calendar=market_calendar,
        )
        execution = result["t1_open_execution"]
        self.assertEqual(execution["scheduled_t1_date"], scheduled_t1)
        self.assertEqual(execution["entry_date"], bars[51]["date"])
        self.assertEqual(execution["entry_delay_sessions"], 1)
        self.assertEqual(execution["status"], "DELAYED_ENTRY_AFTER_SUSPENSION")

    def test_missing_trade_status_is_not_assumed_tradable(self):
        bars = make_bars("sh.600584")
        for row in bars:
            row.pop("tradestatus", None)
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        self.assertEqual(result["status"], "EVENT_DATE_NOT_TRADABLE")

    def test_missing_t1_open_does_not_report_available_execution(self):
        bars = make_bars("sh.600584")
        bars[51]["adj_open"] = None
        result = analyze_security_path("sh.600584", "长电科技", bars, event_date="2014-06-26")
        self.assertEqual(result["t1_open_execution"]["status"], "ENTRY_OPEN_UNAVAILABLE")
        self.assertIsNone(result["t1_open_execution"]["horizons"]["20"]["open_to_close_return_pct"])
        self.assertEqual(
            result["t1_open_execution"]["horizons"]["20"]["status"],
            "ENTRY_OPEN_UNAVAILABLE",
        )

    def test_daily_event_bar_does_not_claim_post_announcement_intraday_reaction(self):
        data = {
            "sh.600584": make_bars("sh.600584", 1.0),
            "sz.002156": make_bars("sz.002156", 1.1),
            "sz.002185": make_bars("sz.002185", 0.9),
            "sh.603005": make_bars("sh.603005", 1.2),
        }
        report = build_report(data, event_date="2014-06-26")
        timing = report["event_time_identification"]
        self.assertFalse(timing["daily_ohlc_can_isolate_post_publication_move"])
        self.assertEqual(
            timing["status"],
            "INTRADAY_DATA_REQUIRED_TO_IDENTIFY_POST_10_16_REACTION",
        )
        self.assertEqual(
            report["trading_calendar"]["coverage_status"],
            "UNVERIFIED_SECURITY_DATE_UNION",
        )

    def test_report_marks_peer_relative_comparison(self):
        data = {
            "sh.600584": make_bars("sh.600584", 1.0),
            "sz.002156": make_bars("sz.002156", 1.1),
            "sz.002185": make_bars("sz.002185", 0.9),
            "sh.603005": make_bars("sh.603005", 1.2),
        }
        report = build_report(data, event_date="2014-06-26")
        self.assertEqual(report["schema_version"], "changdian-policy-peer-event-study-v1")
        self.assertEqual(report["relative_strength"]["20"]["peer_count"], 3)
        self.assertEqual(report["securities"]["sh.600584"]["status"], "AVAILABLE")
        self.assertEqual(
            report["relative_strength"]["20"]["comparison_status"],
            "COMPARABLE_SAMPLE",
        )
        self.assertEqual(
            report["peer_sample_policy"]["available_peer_count_by_event_date"],
            3,
        )

    def test_two_available_peers_are_explicitly_provisional(self):
        data = {
            "sh.600584": make_bars("sh.600584", 1.0),
            "sz.002185": make_bars("sz.002185", 0.9),
            "sh.603005": make_bars("sh.603005", 1.2),
            # Missing bars simulate a peer with no usable event-date trading record.
        }
        report = build_report(data, event_date="2014-06-26")
        self.assertEqual(report["relative_strength"]["20"]["peer_count"], 2)
        self.assertEqual(
            report["relative_strength"]["20"]["comparison_status"],
            "PROVISIONAL_SMALL_PEER_SAMPLE",
        )
        self.assertEqual(
            report["peer_sample_policy"]["unavailable_peer_codes"],
            ["sz.002156"],
        )


if __name__ == "__main__":
    unittest.main()
