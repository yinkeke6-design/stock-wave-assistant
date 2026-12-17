from __future__ import annotations
import unittest
from datetime import date, timedelta
from mainwave.event_timing import analyze_event_timing, detect_price_launch_dates, holm_adjust_p_values, summarize_event_timing, summarize_placebo_controls


def bars_from_closes(closes):
    return [{"date": (date(2024, 1, 1) + timedelta(days=i)).isoformat(), "adj_close": float(v), "adj_high": float(v) * 1.001, "close": float(v), "high": float(v) * 1.001} for i, v in enumerate(closes)]


class EventTimingTests(unittest.TestCase):
    def test_launch_rule_is_causal_and_requires_breakout_and_momentum(self):
        closes = [100.0] * 61 + [100.0 + i for i in range(1, 22)]
        launches = detect_price_launch_dates(bars_from_closes(closes))
        self.assertTrue(launches)
        self.assertGreaterEqual(launches[0]["momentum_20d_pct"], 15.0)
        # A single sustained rise must not emit a daily sequence of launch labels.
        self.assertEqual(len(launches), 1)
        launch_idx = next(i for i, bar in enumerate(bars_from_closes(closes)) if bar["date"] == launches[0]["date"])
        # Only data available through the candidate session may determine its label.
        truncated = bars_from_closes(closes[:launch_idx + 1])
        self.assertEqual(detect_price_launch_dates(truncated)[0]["date"], launches[0]["date"])

    def test_sustained_launch_episode_rearms_only_after_full_inactive_window(self):
        closes = [100.0] * 61 + [100.0 + i for i in range(1, 22)] + [120.0] * 30 + [120.0 + i * 1.5 for i in range(1, 22)] + [151.5] * 70
        self.assertEqual(len(detect_price_launch_dates(bars_from_closes(closes))), 2)

    def test_incomplete_forward_horizon_is_censored_not_a_no_launch_failure(self):
        prices = bars_from_closes([100.0] * 100)
        result = analyze_event_timing([{"event_type":"POLICY","public_date":prices[-10]["date"],"source_url":"https://x.test/policy"}], prices)
        self.assertEqual(result["eligible_event_count"], 0)
        self.assertEqual(result["blocked_counts"]["incomplete_forward_horizon"], 1)
        self.assertEqual(result["blocked_counts"]["no_nearby_launch"], 0)

    def test_pre_event_returns_and_move_share_exclude_first_usable_session(self):
        # Disclosure is on session 69; session 70 is the first eligible session
        # and contains a large price jump that must NOT leak into pre-event features.
        prices = bars_from_closes([100.0] * 70 + [200.0] + [150.0] * 129)
        result = analyze_event_timing([{
            "code": "sh.600000", "event_type": "POLICY",
            "public_date": prices[69]["date"], "source_url": "https://x.test/policy",
        }], prices)
        self.assertEqual(result["eligible_event_count"], 1)
        row = result["event_rows"][0]
        self.assertEqual(row["analysis_start_date"], prices[70]["date"])
        self.assertEqual(row["pre_5d_return_pct"], 0.0)
        self.assertEqual(row["pre_10d_return_pct"], 0.0)
        self.assertEqual(row["pre_20d_return_pct"], 0.0)
        self.assertEqual(row["pre_60d_return_pct"], 0.0)
        self.assertEqual(row["pre_event_move_share_of_60d_future_peak"], 0.0)

    def test_public_date_not_occurrence_date_controls_alignment(self):
        closes = [100.0] * 61 + [100.0 + i * 1.2 for i in range(1, 22)] + [126.0] * 70
        prices = bars_from_closes(closes)
        result = analyze_event_timing([{
            "code": "sh.600000", "event_type": "ORDER", "occurred_date": "2024-03-01",
            "public_date": "2024-03-12", "source_url": "https://example.test/a.pdf",
        }], prices)
        self.assertEqual(result["matched_event_count"], 1)
        row = result["event_rows"][0]
        self.assertEqual(row["public_date"], "2024-03-12")
        self.assertEqual(row["occurred_date"], "2024-03-01")
        self.assertEqual(row["occurrence_to_public_calendar_days"], 11)
        dates = [date.fromisoformat(x["date"]) for x in prices]
        public_idx = dates.index(date.fromisoformat("2024-03-12"))
        self.assertEqual(row["analysis_start_date"], dates[public_idx + 1].isoformat())
        self.assertIn("next trading session", result["alignment_rule"])

    def test_prior_launch_is_not_hidden_by_a_later_nearby_launch(self):
        closes = [100.0] * 61 + [120.0] * 3 + [100.0] * 5 + [120.0] * 3 + [100.0] * 90
        prices = bars_from_closes(closes)
        # Event occurs after first launch and before the next potential launch.
        launches = detect_price_launch_dates(prices)
        self.assertTrue(launches)
        event_date = date.fromisoformat(launches[0]["date"]) + timedelta(days=1)
        from mainwave.event_timing import _nearest_launch_gap
        dates = [date.fromisoformat(x["date"]) for x in prices]
        aligned = _nearest_launch_gap(event_date, dates, launches, max_distance=60)
        self.assertIsNotNone(aligned)
        self.assertIsNotNone(aligned["prior_launch_date"])

    def test_future_or_missing_public_dates_are_blocked(self):
        prices = bars_from_closes([100.0] * 150)
        result = analyze_event_timing([
            {"event_type": "POLICY", "source_url": "https://x.test"},
            {"event_type": "ORDER", "public_date": "2025-01-01", "source_url": "https://x.test"},
            {"event_type": "FINANCIAL", "public_date": "2024-01-10"},
        ], prices)
        self.assertEqual(result["blocked_counts"]["missing_public_date"], 1)
        self.assertEqual(result["blocked_counts"]["public_date_after_price_data"], 1)
        self.assertEqual(result["blocked_counts"]["missing_source_url"], 1)

    def test_event_without_nearby_launch_is_not_force_matched(self):
        prices = bars_from_closes([100.0] * 150)
        result = analyze_event_timing([{
            "event_type": "POLICY", "public_date": "2024-01-10", "source_url": "https://x.test",
        }], prices)
        self.assertEqual(result["matched_event_count"], 0)
        self.assertEqual(result["eligible_event_count"], 1)
        self.assertEqual(len(result["event_rows"]), 1)
        self.assertEqual(result["event_rows"][0]["event_match_status"], "NO_NEARBY_LAUNCH")
        self.assertEqual(result["blocked_counts"]["no_nearby_launch"], 1)

    def test_positive_gap_means_disclosure_precedes_launch(self):
        closes = [100.0] * 61 + [100.0 + i * 1.2 for i in range(1, 22)] + [126.0] * 70
        prices = bars_from_closes(closes)
        result = analyze_event_timing([{
            "event_type": "POLICY", "public_date": "2024-02-20", "source_url": "https://x.test",
        }], prices)
        if result["event_rows"]:
            self.assertEqual(result["event_rows"][0]["event_before_launch"], result["event_rows"][0]["next_launch_gap_trading_days"] >= 0)
        else:
            self.fail("Expected the synthetic event to remain in the event denominator")

    def test_same_day_close_announcement_uses_next_session_not_same_day_close(self):
        prices = bars_from_closes([100.0] * 150)
        result = analyze_event_timing([{
            "event_type": "ISSUER_FILING", "public_date": prices[80]["date"],
            "source_url": "https://x.test/after-close.pdf",
        }], prices)
        self.assertEqual(result["event_rows"][0]["analysis_start_date"], prices[81]["date"])

    def test_latest_session_disclosure_is_censored_without_post_disclosure_session(self):
        prices = bars_from_closes([100.0] * 150)
        result = analyze_event_timing([{
            "event_type": "POLICY", "public_date": prices[-1]["date"],
            "source_url": "https://x.test/policy",
        }], prices)
        self.assertEqual(result["eligible_event_count"], 0)
        self.assertEqual(result["blocked_counts"]["no_post_disclosure_session"], 1)

    def test_launch_on_first_eligible_session_after_disclosure_counts_as_lead(self):
        closes = [100.0] * 61 + [100.0 + i * 1.2 for i in range(1, 22)] + [126.0] * 70
        prices = bars_from_closes(closes)
        launches = detect_price_launch_dates(prices)
        dates = [x["date"] for x in prices]
        launch_idx = dates.index(launches[0]["date"])
        result = analyze_event_timing([{
            "event_type": "ORDER", "public_date": dates[launch_idx - 1],
            "source_url": "https://x.test/order",
        }], prices)
        row = result["event_rows"][0]
        self.assertEqual(row["next_launch_gap_trading_days"], 0)
        self.assertTrue(row["event_before_launch"])
        self.assertEqual(summarize_event_timing([result])["ORDER"]["pct_disclosure_before_next_launch"], 100.0)

    def test_holm_adjustment_corrects_all_event_type_comparisons(self):
        adjusted = holm_adjust_p_values({
            "ISSUER_FILING": 0.0130, "ALL_EVENT_TYPES": 0.0190,
            "FINANCIAL_DISCLOSURE": 0.1149, "POLICY": 0.7872,
        })
        self.assertEqual(adjusted["ISSUER_FILING"], 0.052)
        self.assertEqual(adjusted["ALL_EVENT_TYPES"], 0.057)
        self.assertEqual(adjusted["FINANCIAL_DISCLOSURE"], 0.2298)
        self.assertEqual(adjusted["POLICY"], 0.7872)

    def test_no_launch_events_remain_in_denominator(self):
        prices = bars_from_closes([100.0] * 150)
        result = analyze_event_timing([
            {"event_type": "POLICY", "public_date": "2024-01-10", "source_url": "https://x.test/a"},
            {"event_type": "POLICY", "public_date": "2024-02-10", "source_url": "https://x.test/b"},
        ], prices)
        self.assertEqual(result["matched_event_count"], 0)
        self.assertEqual(result["eligible_event_count"], 2)
        self.assertEqual(result["blocked_counts"]["no_nearby_launch"], 2)
        summary = summarize_event_timing([result])
        self.assertEqual(summary["POLICY"]["n"], 2)
        self.assertEqual(summary["POLICY"]["n_events_without_nearby_launch"], 2)
        self.assertEqual(summary["POLICY"]["pct_disclosure_before_next_launch"], 0.0)
        self.assertEqual(summary["POLICY"]["pct_disclosure_before_next_launch_among_events_with_subsequent_launch"], None)

    def test_mixed_adjusted_and_raw_highs_fall_back_to_consistent_raw_basis(self):
        prices = bars_from_closes([100.0] * 150)
        prices[80]["adj_high"] = None
        # A partial adjusted series must not mix adjusted closes with raw highs.
        from mainwave.event_timing import _consistent_price_series
        _ordered, closes, highs, basis = _consistent_price_series(prices)
        self.assertEqual(basis, "RAW")
        self.assertEqual(closes[0], 100.0)
        self.assertAlmostEqual(highs[0], 100.1)

    def test_summary_uses_subsequent_launch_not_nearest_launch(self):
        summary = summarize_event_timing([{"event_rows": [{
            "event_type": "POLICY",
            "launch_gap_trading_days": -2,
            "prior_launch_gap_trading_days": -2,
            "next_launch_gap_trading_days": 12,
            "pre_event_move_share_of_60d_future_peak": 0.25,
        }]}])
        row = summary["POLICY"]
        self.assertEqual(row["median_days_from_disclosure_to_next_launch"], 12)
        self.assertEqual(row["pct_disclosure_before_next_launch"], 100.0)
        self.assertEqual(row["median_days_since_prior_launch"], -2)

    def test_summary_counts_event_types_without_conflating_them(self):
        summary = summarize_event_timing([
            {"event_rows": [
                {"event_type": "POLICY", "launch_gap_trading_days": 10, "pre_event_move_share_of_60d_future_peak": 0.2},
                {"event_type": "ORDER", "launch_gap_trading_days": -3, "pre_event_move_share_of_60d_future_peak": 0.8},
            ]}
        ])
        self.assertEqual(summary["POLICY"]["n"], 1)
        self.assertEqual(summary["ORDER"]["n"], 1)
        self.assertEqual(summary["POLICY"]["pct_disclosure_before_launch"], 100.0)


    def test_placebo_primary_statistic_weights_issuers_equally(self):
        prices = bars_from_closes([100.0] * 240)
        launch = {"date": prices[100]["date"]}
        report_a = {"code":"sh.600000","launches":[launch],"event_rows":[{"event_type":"ORDER","public_date":prices[i]["date"]} for i in (65,70,140)]}
        report_b = {"code":"sz.000001","launches":[],"event_rows":[{"event_type":"ORDER","public_date":prices[70]["date"]}]}
        result = summarize_placebo_controls([report_a,report_b],{"sh.600000":prices,"sz.000001":prices},permutations=30,seed=9)
        row=result["results"]["ORDER"]
        self.assertEqual(row["n_issuers"],2)
        self.assertNotEqual(row["real_next_launch_rate_pct"],row["event_weighted_real_next_launch_rate_pct"])

    def test_placebo_control_is_reproducible_and_reports_sample_size(self):
        prices = bars_from_closes([100.0] * 180)
        report = analyze_event_timing([{
            "code": "sh.600000", "event_type": "POLICY",
            "public_date": "2024-04-01", "source_url": "https://x.test/policy",
        }], prices)
        report["code"] = "sh.600000"
        a = summarize_placebo_controls([report], {"sh.600000": prices}, permutations=25, seed=7)
        b = summarize_placebo_controls([report], {"sh.600000": prices}, permutations=25, seed=7)
        self.assertEqual(a, b)
        self.assertEqual(a["results"]["POLICY"]["n_real_events_with_complete_horizon"], 1)
        self.assertEqual(a["results"]["POLICY"]["real_next_launch_rate_pct"], 0.0)
        self.assertEqual(a["results"]["POLICY"]["placebo_mean_rate_pct"], 0.0)

if __name__ == "__main__":
    unittest.main()
