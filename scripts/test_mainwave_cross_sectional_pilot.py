import unittest
from datetime import date, timedelta

from scripts.run_mainwave_cross_sectional_pilot import (
    audit_stock,
    build_same_date_controls,
    select_stratified_codes,
    summarize_pilot,
    summarize_feature_vectors,
    technical_feature_vector,
    summarize_stock_balanced_matched_outcomes,
)


class CrossSectionalPilotTests(unittest.TestCase):
    def test_missing_trade_status_rows_are_excluded_not_assumed_tradable(self):
        bars = []
        start = date(2024, 1, 1)
        for i in range(65):
            row = {
                "date": (start + timedelta(days=i)).isoformat(),
                "tradestatus": "1",
                "adj_close": 10.0 + i * 0.01,
            }
            bars.append(row)
        bars[30].pop("tradestatus")
        report = audit_stock("sh.600584", bars)
        self.assertEqual(report["tradable_sessions"], 64)
        self.assertNotIn(bars[30]["date"], [x["date"] for x in report["daily_observations"]])

    def test_stratified_sample_spans_code_prefixes_and_keeps_delisted_records(self):
        records = {
            "sh.600001": {"ipoDate": "2000-01-01", "status": "1"},
            "sh.600584": {"ipoDate": "2003-06-03", "status": "0"},
            "sh.601001": {"ipoDate": "2007-01-01", "status": "1"},
            "sz.000001": {"ipoDate": "1991-04-03", "status": "1"},
            "sz.300001": {"ipoDate": "2009-10-30", "status": "1"},
            "bj.830001": {"ipoDate": "2021-11-15", "status": "1"},
        }
        selected = select_stratified_codes(records, limit=4)
        self.assertEqual(len(selected), 4)
        self.assertEqual(len(selected), len(set(selected)))
        self.assertIn("sh.600584", selected)
        self.assertGreaterEqual(len({code[:6] for code in selected}), 3)

    def test_same_date_controls_are_prior_return_matched_and_outcome_blind(self):
        date = "2024-01-10"
        def stock(code, ret60, future20):
            return {
                "code": code,
                "events": [],
                "daily_observations": [{
                    "date": date,
                    "ret60_pct": ret60,
                    "forward_close_returns_pct": {"20": future20, "40": future20, "60": future20},
                }],
            }
        target = {
            "code": "sh.600584",
            "events": [{
                "candidate_id": 1,
                "pre_event_snapshots": {
                    "20": {
                        "status": "AVAILABLE",
                        "snapshot_date": date,
                        "features": {"snapshot_ret60_pct": 20.0},
                        "forward_close_returns_pct": {"20": 12.0, "40": 18.0, "60": 25.0},
                    },
                    "40": {
                        "status": "AVAILABLE",
                        "snapshot_date": date,
                        "features": {"snapshot_ret60_pct": 35.0},
                        "forward_close_returns_pct": {"20": 20.0, "40": 30.0, "60": 40.0},
                    },
                },
            }],
            "daily_observations": [],
        }
        reports = [
            target,
            stock("sh.600001", 19.0, 5.0),
            stock("sz.000001", 21.0, 7.0),
            stock("sz.000002", 25.0, -3.0),
            stock("sz.000005", 20.1, None),  # nearest match but no forward data; must not be filtered at selection
            stock("sz.000003", 35.0, 99.0),  # already crossed event threshold: excluded
            {
                "code": "sz.000004",
                "events": [],
                "daily_observations": [{
                    "date": "2024-01-11", "ret60_pct": 20.1,
                    "forward_close_returns_pct": {"20": 100.0},
                }],
            },
        ]
        result = build_same_date_controls(reports, max_controls=2)
        row = result["20"]["outcomes"]["20"]
        self.assertEqual(row["matched_event_snapshots"], 1)
        self.assertEqual(result["20"]["controls_per_event"]["median"], 2.0)
        # The nearest selected control has no forward data; only the other control
        # contributes to this horizon, proving future availability did not select it out.
        self.assertEqual(row["control_forward_median_pct"], 5.0)
        self.assertEqual(row["event_forward_median_pct"], 12.0)
        self.assertEqual(row["paired_event_minus_control_median_pct"], 7.0)
        self.assertIn("exact same trading date", result["20"]["selection_rule"])
        self.assertEqual(result["40"]["snapshot_eligibility"]["available"], 1)
        self.assertEqual(result["40"]["snapshot_eligibility"]["already_at_or_above_event_threshold"], 1)
        self.assertEqual(result["40"]["matched_event_snapshots"], 0)
        full = summarize_pilot([target])
        pre_threshold = summarize_pilot([target], pre_threshold_only=True)
        self.assertEqual(full["20"]["event_snapshots_available"], 1)
        self.assertEqual(full["40"]["event_snapshots_available"], 1)
        self.assertEqual(pre_threshold["20"]["event_snapshots_available"], 1)
        self.assertEqual(pre_threshold["40"]["event_snapshots_available"], 0)

    def test_same_date_controls_use_multidimensional_pit_distance_not_future_returns(self):
        date = "2024-01-10"
        target = {
            "code": "sh.600584",
            "events": [{
                "candidate_id": 1,
                "pre_event_snapshots": {
                    "20": {
                        "status": "AVAILABLE",
                        "snapshot_date": date,
                        "features": {
                            "snapshot_ret60_pct": 20.0,
                            "snapshot_ret20_pct": 5.0,
                            "snapshot_volatility60_pct": 2.0,
                            "snapshot_listing_age_days": 2000,
                        },
                        "forward_close_returns_pct": {"20": 10.0},
                    }
                },
            }],
            "daily_observations": [],
        }
        def control(code, ret60, ret20, vol60, age, future):
            return {
                "code": code, "events": [],
                "daily_observations": [{
                    "date": date, "ret60_pct": ret60, "ret20_pct": ret20,
                    "volatility60_pct": vol60, "listing_age_days": age,
                    "forward_close_returns_pct": {"20": future},
                }],
            }
        reports = [
            target,
            # Slightly closer on 60d return only, but far away on other PIT features.
            control("sz.000001", 20.1, 30.0, 5.0, 2000, 999.0),
            # Slightly farther on 60d return, but close on 20d return/volatility.
            control("sz.000002", 21.0, 5.0, 2.0, 2000, -50.0),
            control("sz.000003", 29.0, 5.0, 2.0, 2000, 500.0),
        ]
        result = build_same_date_controls(reports, max_controls=1)
        pair = result["_matched_rows"]["20"][0]
        self.assertEqual(pair["controls"][0]["code"], "sz.000002")
        self.assertEqual(pair["controls"][0]["matching_dimensions"], 4)
        self.assertIn("realized volatility", result["20"]["selection_rule"])
        # Forward outcomes do not determine matching: the chosen control has a loss.
        self.assertEqual(result["20"]["outcomes"]["20"]["control_forward_median_pct"], -50.0)

    def test_feature_vector_summary_keeps_missing_values_out_of_denominator(self):
        evidence = {
            "volatility": {"recent_to_prior_volatility_ratio": 0.8},
            "downside_exhaustion": {"recent_20d_low_vs_prior_60d_low_pct": 2.0},
            "trend_recovery": {"close_vs_ma20_pct": 1.0},
            "breakout": {"close_vs_prior_60d_high_pct": -3.0},
            "consolidation_duration_sensitivity": {
                "20pct": {"sessions": 80, "amount_late_vs_early_ratio": 0.7, "turnover_late_vs_early_ratio": None},
                "30pct": {"sessions": 40, "amount_late_vs_early_ratio": 0.2, "turnover_late_vs_early_ratio": 0.2},
            },
        }
        vector = technical_feature_vector(evidence)
        self.assertEqual(vector["amount_late_vs_early_ratio"], 0.7)
        self.assertIsNone(vector["turnover_late_vs_early_ratio"])
        summary = summarize_feature_vectors([vector, {"volatility_ratio": None}])
        self.assertEqual(summary["volatility_ratio"]["available"], 1)
        self.assertEqual(summary["volatility_ratio"]["favorable_rate_pct"], 100.0)
        self.assertEqual(summary["amount_late_vs_early_ratio"]["available"], 1)

    def test_event_snapshots_use_only_bars_up_to_snapshot_date(self):
        start = date(2020, 1, 1)
        bars = []
        for i in range(180):
            close = 10.0 * (1.008 ** i)
            bars.append({
                "date": (start + timedelta(days=i)).isoformat(),
                "tradestatus": "1",
                "adj_close": close,
                "adj_high": close * 1.01,
                "adj_low": close * 0.99,
                "amount": 1000000.0,
                "turn": 1.0,
            })
        report = audit_stock("sh.600584", bars)
        self.assertEqual(report["event_count"], 1)
        event = report["events"][0]
        snapshot = event["pre_event_snapshots"]["20"]
        self.assertEqual(snapshot["status"], "AVAILABLE")
        self.assertEqual(snapshot["snapshot_date"], bars[40]["date"])
        evidence = snapshot["features"]["technical_path_evidence"]
        self.assertEqual(evidence["asof_date"], bars[40]["date"])
        self.assertEqual(evidence["sessions_available"], 41)
        self.assertNotEqual(evidence["asof_date"], event["retrospective_episode_label"]["signal_start_date"])


    def test_matched_outcomes_balance_event_and_control_stocks(self):
        rows = {
            "20": [
                {
                    "event_code": "sh.600001",
                    "event_forward_returns_pct": {"20": 100.0},
                    "controls": [
                        {"code": "sz.000001", "forward_close_returns_pct": {"20": 10.0}},
                        {"code": "sz.000002", "forward_close_returns_pct": {"20": 20.0}},
                    ],
                },
                {
                    "event_code": "sh.600001",
                    "event_forward_returns_pct": {"20": 100.0},
                    "controls": [
                        {"code": "sz.000001", "forward_close_returns_pct": {"20": 10.0}},
                    ],
                },
                {
                    "event_code": "sh.600002",
                    "event_forward_returns_pct": {"20": -10.0},
                    "controls": [
                        {"code": "sz.000003", "forward_close_returns_pct": {"20": -5.0}},
                    ],
                },
            ]
        }
        result = summarize_stock_balanced_matched_outcomes(rows)["20"]["outcomes"]["20"]
        self.assertEqual(result["event_stocks_equal_weight"]["stocks"], 2)
        self.assertEqual(result["event_stocks_equal_weight"]["median_of_stock_medians"], 45.0)
        self.assertEqual(result["control_stocks_equal_weight"]["stocks"], 3)
        self.assertEqual(result["control_stocks_equal_weight"]["median_of_stock_medians"], 10.0)
        self.assertEqual(result["paired_event_minus_control_equal_weight"]["stocks"], 2)
        self.assertEqual(result["paired_event_minus_control_equal_weight"]["median_of_stock_medians"], 41.25)


if __name__ == "__main__":
    unittest.main()
