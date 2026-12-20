import unittest
from unittest.mock import patch

from scripts.scan_mainwave_history import audit_trigger_forward_paths, compact_state, detect_price_acceleration_episodes, select_driver_events


class MainWaveAccelerationEpisodeTests(unittest.TestCase):
    def test_separates_distinct_60_session_acceleration_clusters(self):
        rows = []
        returns = [5, 32, 35, 28, 31, 8, 7] + [4] * 22 + [33, 38, 36, 10]
        for i, ret in enumerate(returns):
            rows.append({
                "date": f"2020-01-{i + 1:02d}",
                "ret60_pct": ret,
                "close": 10.0 + i,
            })
        episodes = detect_price_acceleration_episodes(rows, threshold_pct=30, max_gap_sessions=5)
        self.assertEqual(len(episodes), 2)
        self.assertEqual(episodes[0]["signal_start_date"], "2020-01-02")
        self.assertEqual(episodes[1]["signal_start_date"], "2020-01-30")
        self.assertIn("not an exact launch date", episodes[0]["definition"])

    def test_does_not_label_small_advance_as_acceleration(self):
        rows = [
            {"date": f"2020-02-{i + 1:02d}", "ret60_pct": 12.0, "close": 10.0 + i}
            for i in range(10)
        ]
        self.assertEqual(detect_price_acceleration_episodes(rows), [])

    def test_merges_short_gaps_without_merging_long_separate_runs(self):
        rows = [
            {"date": f"2020-03-{i + 1:02d}", "ret60_pct": ret, "close": 20.0 + i}
            for i, ret in enumerate([35, 0, 34, 0, 0, 0, 0, 0, 0, 36])
        ]
        episodes = detect_price_acceleration_episodes(rows, threshold_pct=30, max_gap_sessions=1)
        self.assertEqual(len(episodes), 2)


class TriggerForwardPathAuditTests(unittest.TestCase):
    def test_reports_ex_post_peak_return_end_return_and_drawdown_without_signal_promotion(self):
        rows = [
            {"date": f"2020-01-{day:02d}", "close": close}
            for day, close in enumerate([10.0, 12.0, 9.0, 13.0, 11.0, 14.0], start=1)
        ]
        clusters = [{"first_date": "2020-01-01", "last_date": "2020-01-02", "signal_sessions": 2}]
        result = audit_trigger_forward_paths(rows, clusters, horizons=(2, 4))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["classification"], "EX_POST_DIAGNOSTIC_ONLY_NOT_A_SIGNAL_OR_RETURN_TEST")
        self.assertEqual(result[0]["horizons"]["2"]["peak_close_gain_pct"], 20.0)
        self.assertEqual(result[0]["horizons"]["2"]["end_close_return_pct"], -10.0)
        self.assertEqual(result[0]["horizons"]["2"]["max_close_drawdown_pct"], -25.0)
        self.assertEqual(result[0]["horizons"]["4"]["status"], "COMPLETE_EX_POST_WINDOW")

    def test_marks_short_history_as_incomplete_instead_of_using_partial_future(self):
        rows = [{"date": "2020-01-01", "close": 10.0}, {"date": "2020-01-02", "close": 11.0}]
        result = audit_trigger_forward_paths(rows, [{"first_date": "2020-01-01"}], horizons=(2,))
        self.assertEqual(result[0]["horizons"]["2"]["status"], "INCOMPLETE_FORWARD_WINDOW")

    def test_keeps_technical_trigger_when_no_same_day_growth_driver_is_confirmed(self):
        rows = [{
            "date": "2020-01-01", "close": 10.0,
            "mainwave_type": "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE",
            "mainwave_qualified_types": [], "mainwave_driver_candidates": [],
            "path_integration_status": "PRE_BREAKOUT_TECHNICAL_TRIGGER",
        }, {"date": "2020-01-02", "close": 11.0}]
        result = audit_trigger_forward_paths(
            rows, [{"first_date": "2020-01-01", "last_date": "2020-01-01", "signal_sessions": 1}],
            horizons=(1,),
        )
        context = result[0]["same_day_driver_context"]
        self.assertEqual(context["status"], "UNCONFIRMED_NO_SAME_DAY_GROWTH_DRIVER")
        self.assertEqual(context["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE")
        self.assertTrue(context["asof_only"])
        self.assertFalse(context["future_events_used"])
        self.assertEqual(result[0]["classification"], "EX_POST_DIAGNOSTIC_ONLY_NOT_A_SIGNAL_OR_RETURN_TEST")

    def test_distinguishes_qualified_driver_from_candidate_only_at_trigger_date(self):
        rows = [
            {
                "date": "2020-02-01", "close": 10.0,
                "mainwave_type": "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE",
                "mainwave_qualified_types": [],
                "mainwave_driver_candidates": [{"type": "TECHNICAL_BREAKTHROUGH"}],
            },
            {
                "date": "2020-02-02", "close": 11.0,
                "mainwave_type": "COMPOUND_MAIN_WAVE",
                "mainwave_qualified_types": ["EARNINGS_ACCELERATION", "INDUSTRY_CYCLE"],
                "mainwave_driver_candidates": [],
            },
        ]
        candidate = audit_trigger_forward_paths(
            rows, [{"first_date": "2020-02-01"}], horizons=(1,)
        )[0]["same_day_driver_context"]
        qualified = audit_trigger_forward_paths(
            rows, [{"first_date": "2020-02-02"}], horizons=(1,)
        )[0]["same_day_driver_context"]
        self.assertEqual(candidate["status"], "SAME_DAY_GROWTH_DRIVER_CANDIDATE_ONLY")
        self.assertEqual(qualified["status"], "SAME_DAY_GROWTH_DRIVER_QUALIFIED")
        self.assertEqual(qualified["qualified_types"], ["EARNINGS_ACCELERATION", "INDUSTRY_CYCLE"])


class MainWaveCompactStateTests(unittest.TestCase):
    def test_preserves_causal_multi_path_evidence_for_historical_snapshots(self):
        evidence = {
            "status": "AVAILABLE",
            "asof_date": "2020-01-10",
            "volatility": {"recent_to_prior_volatility_ratio": 0.72},
            "downside_exhaustion": {"drawdown_from_60d_high_pct": -8.5},
            "trend_recovery": {"close_vs_ma20_pct": 2.1},
            "breakout": {"close_vs_prior_60d_high_pct": 0.4},
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2020-01-10", "technical_path_evidence": evidence},
                {},
            )
        self.assertEqual(state["technical_path_evidence"], evidence)
        self.assertEqual(state["technical_path_evidence_status"], "AVAILABLE")


    def test_compact_state_includes_persisted_lifecycle_without_buy_signal(self):
        lifecycle = {
            "status": "BREAKOUT_CONFIRMED",
            "base_anchor_date": "2013-11-08",
            "breakout_date": "2014-01-27",
            "trade_signal": "NONE",
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state({"asof_date": "2014-01-27"}, {}, lifecycle)
        self.assertEqual(state["base_lifecycle"], lifecycle)
        self.assertEqual(state["base_lifecycle"]["trade_signal"], "NONE")
        self.assertEqual(state["mainwave_path_status"], "BREAKOUT_CONFIRMED")
        self.assertEqual(state["mainwave_path_anchor_date"], "2013-11-08")
        self.assertEqual(state["mainwave_path_breakout_date"], "2014-01-27")
        self.assertTrue(state["mainwave_path_observation_only"])
        self.assertEqual(state["mainwave_path_trade_signal"], "NONE")
        self.assertEqual(state["path_integration_status"], "LIFECYCLE_BREAKOUT_TECHNICAL_STAGE_UNQUALIFIED")
        self.assertEqual(state["path_integration"]["lifecycle_status"], "BREAKOUT_CONFIRMED")
        self.assertIsNone(state["path_integration"]["technical_stage"])
        self.assertEqual(state["path_integration"]["trade_signal"], "NONE")

    def test_marks_both_paths_available_without_collapsing_them(self):
        lifecycle = {"status": "BASE_WATCH", "base_anchor_date": "2020-01-01", "trade_signal": "NONE"}
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={"stage": "WATCH", "status": "CLASSIFIED", "base_valid": True}):
            state = compact_state({"asof_date": "2020-01-10"}, {"stage": "WATCH", "status": "CLASSIFIED", "base_valid": True}, lifecycle)
        self.assertEqual(state["path_integration_status"], "BOTH_PATHS_OBSERVABLE")
        self.assertEqual(state["path_integration"]["technical_stage"], "WATCH")
        self.assertTrue(state["path_integration"]["observation_only"])
        self.assertEqual(state["path_integration"]["trade_signal"], "NONE")


    def test_marks_technical_trigger_before_lifecycle_breakout(self):
        lifecycle = {
            "status": "BASE_WATCH",
            "base_anchor_date": "2013-11-08",
            "trade_signal": "NONE",
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={
            "stage": "TRIGGER", "status": "CLASSIFIED", "base_valid": True,
        }):
            state = compact_state(
                {"asof_date": "2014-01-23"},
                {"stage": "TRIGGER", "status": "CLASSIFIED", "base_valid": True},
                lifecycle,
            )
        self.assertEqual(state["path_integration_status"], "PRE_BREAKOUT_TECHNICAL_TRIGGER")
        self.assertEqual(state["path_integration"]["lifecycle_status"], "BASE_WATCH")
        self.assertEqual(state["path_integration"]["technical_stage"], "TRIGGER")
        self.assertTrue(state["path_integration"]["observation_only"])
        self.assertEqual(state["path_integration"]["trade_signal"], "NONE")

    def test_preserves_vcp_range_atr_and_realized_volatility_diagnostics(self):
        vcp = {
            "status": "AVAILABLE",
            "contraction_ranges_pct": [12.0, 8.0, 4.0],
            "vcp_contracting": True,
            "atr_pct_by_segment": [3.0, 2.0, 1.0],
            "atr_contracting": True,
            "return_volatility_pct_by_segment": [2.0, 2.5, 3.0],
            "return_volatility_contracting": False,
            "vcp_measurement_disagreement": "RANGE_ONLY_CONTRACTION",
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state({"asof_date": "2014-01-23", "vcp": vcp}, {})
        self.assertEqual(state["vcp_measurement"], vcp)
        self.assertEqual(state["vcp_measurement"]["atr_pct_by_segment"], [3.0, 2.0, 1.0])
        self.assertEqual(
            state["vcp_measurement"]["vcp_measurement_disagreement"],
            "RANGE_ONLY_CONTRACTION",
        )

    def test_preserves_exact_trigger_gates_and_reason_for_next_session_audit(self):
        signals = {
            "vcp_contracting": True,
            "false_breakdown_reclaim": False,
            "day_volume_ratio_vs_20d": 1.35,
            "ma_bullish_aligned": True,
        }
        result = {
            "stage": "TRIGGER",
            "technical_stage_before_evidence_gate": "TRIGGER",
            "status": "CLASSIFIED",
            "base_valid": True,
            "signals": signals,
            "reason": "Qualified long base plus contraction/reclaim, volume expansion and improving moving-average structure.",
            "evidence_gated": False,
            "radar_confirmation_gates": None,
            "radar_confirmation_valid": None,
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2014-01-23"},
                result,
                {"status": "BASE_WATCH", "trade_signal": "NONE"},
            )
        self.assertEqual(state["technical_stage_signals"], signals)
        self.assertEqual(state["technical_stage_reason"], result["reason"])
        self.assertEqual(state["technical_stage_before_evidence_gate"], "TRIGGER")
        self.assertFalse(state["technical_stage_evidence_gated"])
        self.assertIsNone(state["radar_confirmation_gates"])



class MainWaveLaunchObservationTests(unittest.TestCase):
    def test_splits_nonconsecutive_trigger_days_into_distinct_clusters(self):
        rows = [
            {"date": f"2026-01-{i:02d}", "stage": stage, "trade_signal": "NONE"}
            for i, stage in enumerate(
                ["WATCH", "TRIGGER", "TRIGGER", None, "TRIGGER", None, None, "TRIGGER"],
                start=1,
            )
        ]
        from scripts.scan_mainwave_history import summarize_launch_observations
        result = summarize_launch_observations(rows)
        self.assertEqual(result["technical_trigger_cluster_count"], 3)
        self.assertEqual(result["technical_trigger_clusters"][0]["dates"],
                         ["2026-01-02", "2026-01-03"])
        self.assertEqual(result["technical_trigger_clusters"][1]["dates"], ["2026-01-05"])
        self.assertEqual(result["technical_trigger_clusters"][2]["dates"], ["2026-01-08"])
        self.assertIsNone(result["confirmed_mainwave_launch_points"])
        self.assertEqual(result["explicit_trade_signals"], 0)

    def test_hindsight_acceleration_is_not_added_to_trigger_count(self):
        rows = [
            {"date": f"2026-02-{i:02d}", "stage": None, "ret60_pct": 35.0,
             "close": 10.0 + i, "trade_signal": "NONE"}
            for i in range(1, 4)
        ]
        from scripts.scan_mainwave_history import summarize_launch_observations
        result = summarize_launch_observations(rows)
        self.assertEqual(result["technical_trigger_cluster_count"], 0)
        self.assertGreaterEqual(result["retrospective_acceleration_episode_count"], 1)

    def test_daily_scan_wires_growth_engine_and_compound_type_classifier(self):
        events = [
            {
                "event_id": "order-1", "event_type": "order_confirmed",
                "first_public_date": "2020-01-02", "pit_verified": True,
                "beneficiary_verified": True, "source_url": "https://example.com/order",
                "evidence_grade": "A",
            },
            {
                "event_id": "profit-1", "event_type": "profit_growth",
                "first_public_date": "2020-01-03", "pit_verified": True,
                "beneficiary_verified": True, "source_url": "https://example.com/profit",
                "evidence_grade": "A",
            },
            {
                "event_id": "cycle-1", "event_type": "industry_demand_recovery",
                "first_public_date": "2020-01-04", "pit_verified": True,
                "beneficiary_verified": True, "company_exposure_verified": True,
                "source_url": "https://example.com/industry", "evidence_grade": "B",
            },
        ]
        technical = {
            "asof_date": "2020-01-10", "stock_ret20_pct": 8.0,
            "stock_ret60_pct": 12.0, "adj_close": 12.0, "ma20": 11.0,
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(technical, {}, fundamental_events=events)
        self.assertEqual(state["mainwave_type"], "COMPOUND_MAIN_WAVE")
        self.assertEqual(
            set(state["mainwave_qualified_types"]),
            {"EARNINGS_ACCELERATION", "INDUSTRY_CYCLE"},
        )
        self.assertTrue(state["mainwave_compound"])
        self.assertEqual(
            state["company_growth_observation"]["growth_stage"],
            "GROWTH_REALIZATION",
        )
        self.assertEqual(state["trade_signal"], "NONE")

    def test_stale_growth_milestones_do_not_inflate_live_early_repricing_radar(self):
        old_event = {
            "event_id": "old-profit", "event_type": "profit_growth",
            "first_public_date": "2019-01-01", "_age_sessions": 300,
            "pit_verified": True, "beneficiary_verified": True,
            "source_url": "https://example.com/old-profit", "evidence_grade": "A",
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2020-01-10"}, {},
                fundamental_events=[old_event], driver_events=[old_event],
            )
        self.assertEqual(state["company_growth_historical_trajectory"]["pillar_event_counts"]["financial"], 1)
        self.assertEqual(state["company_growth_current_observation"]["pillar_event_counts"]["financial"], 0)
        self.assertEqual(state["early_repricing_observation"]["verified_pit_event_count"], 0)
        self.assertEqual(state["early_repricing_observation"]["evidence_score"], 0)
        self.assertEqual(state["dynamic_base_candidates"]["paths"]["FUNDAMENTAL_REVALUATION"]["status"], "NOT_OBSERVED")
    def test_daily_scan_excludes_future_catalysts_from_type_classification(self):
        future_event = {
            "event_id": "future-profit", "event_type": "profit_growth",
            "first_public_date": "2020-01-11", "pit_verified": True,
            "beneficiary_verified": True, "source_url": "https://example.com/future",
            "evidence_grade": "A",
        }
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2020-01-10", "stock_ret20_pct": 8.0,
                 "stock_ret60_pct": 12.0, "adj_close": 12.0, "ma20": 11.0},
                {}, fundamental_events=[future_event],
            )
        self.assertEqual(
            state["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE"
        )
        self.assertEqual(
            state["mainwave_type_classification"]["excluded_events"][0]["reason"],
            "NOT_PUBLIC_ASOF",
        )


    def test_future_commercial_event_cannot_confirm_past_technology_event(self):
        events = [
            {
                "event_id": "tech", "event_type": "technology_breakthrough",
                "first_public_date": "2020-01-02", "pit_verified": True,
                "beneficiary_verified": True, "source_url": "https://example.com/tech",
                "evidence_grade": "A",
            },
            {
                "event_id": "future-order", "event_type": "order_confirmed",
                "first_public_date": "2020-01-11", "pit_verified": True,
                "beneficiary_verified": True, "source_url": "https://example.com/future-order",
                "evidence_grade": "A",
            },
        ]
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2020-01-10", "stock_ret20_pct": 8.0,
                 "stock_ret60_pct": 12.0, "adj_close": 12.0, "ma20": 11.0},
                {}, fundamental_events=events,
            )
        self.assertEqual(
            state["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE"
        )
        self.assertFalse(
            state["mainwave_type_classification"]["qualification_gates"]["TECHNICAL_BREAKTHROUGH"]
        )



    def test_support_only_acquisition_and_stale_dilution_risk_are_not_growth_evidence(self):
        events = [
            {
                "event_id": "recent-ma-approval", "event_type": "acquisition",
                "first_public_date": "2017-03-03", "_age_sessions": 15,
                "pit_verified": True, "beneficiary_verified": True,
                "source_url": "https://example.com/ma", "evidence_grade": "B",
            },
            {
                "event_id": "old-dilution-risk", "event_type": "dilution_risk",
                "first_public_date": "2014-06-23", "_age_sessions": 600,
                "pit_verified": True, "beneficiary_verified": True,
                "source_url": "https://example.com/risk", "evidence_grade": "B",
            },
        ]
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2017-03-24"}, {},
                fundamental_events=events, driver_events=events,
            )
        self.assertEqual(state["company_growth_current_evidence_count"], 0)
        self.assertEqual(state["mainwave_current_driver_event_count"], 1)
        self.assertEqual(
            state["company_growth_current_observation"]["growth_stage"],
            "INSUFFICIENT_VERIFIED_GROWTH_EVIDENCE",
        )
        self.assertEqual(
            [row["event_id"] for row in state["mainwave_stale_driver_evidence"]],
            ["old-dilution-risk"],
        )


class DriverEvidenceWindowTests(unittest.TestCase):
    def test_window_is_inclusive_and_uses_trading_session_indices(self):
        session_index = {f"2020-01-{i:02d}": i for i in range(1, 32)}
        # Explicit synthetic trading-session index avoids treating calendar days as sessions.
        session_index = {f"S{i}": i for i in range(600)}
        events = [
            {"event_id": "inside-oldest", "first_public_date": "S49"},
            {"event_id": "outside", "first_public_date": "S48"},
            {"event_id": "asof", "first_public_date": "S300"},
            {"event_id": "future", "first_public_date": "S301"},
            {"event_id": "not-session", "first_public_date": "2020-01-01"},
        ]
        selected = select_driver_events(events, session_index, 300, 252)
        self.assertEqual(
            [event["event_id"] for event in selected],
            ["inside-oldest", "asof"],
        )

    def test_maps_disclosure_during_suspension_to_first_tradable_session(self):
        session_index = {
            "2015-01-14": 10,
            "2015-01-15": 11,
            "2015-01-16": 12,
        }
        events = [{
            "event_id": "suspended-acquisition",
            "first_public_date": "2015-01-05",
            "first_eligible_session": "2015-01-05",
        }]
        selected = select_driver_events(events, session_index, 10, 252)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["_effective_session_date"], "2015-01-14")
        self.assertEqual(selected[0]["_age_sessions"], 0)
        self.assertEqual(selected[0]["first_public_date"], "2015-01-05")


    def test_explicit_effective_trade_date_blocks_intraday_publication_until_next_session(self):
        session_index = {
            "2014-06-26": 100,
            "2014-06-27": 101,
            "2014-06-30": 102,
        }
        event = {
            "event_id": "same_day_policy_disclosure",
            "first_public_date": "2014-06-26",
            "first_eligible_session": "2014-06-26",
            "effective_trade_date": "2014-06-27",
        }
        self.assertEqual(select_driver_events([event], session_index, 100, 252), [])
        selected = select_driver_events([event], session_index, 101, 252)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["_effective_session_date"], "2014-06-27")
        self.assertEqual(selected[0]["_age_sessions"], 0)

    def test_holiday_disclosure_uses_explicit_eligible_date_then_next_stock_session(self):
        session_index = {
            "2024-02-19": 20,
            "2024-02-20": 21,
            "2024-02-21": 22,
        }
        events = [{
            "event_id": "holiday-disclosure",
            "first_public_date": "2024-02-10",
            "first_eligible_session": "2024-02-19",
        }]
        selected = select_driver_events(events, session_index, 21, 252)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["_effective_session_date"], "2024-02-19")
        self.assertEqual(selected[0]["_age_sessions"], 1)

    def test_compares_126_252_and_504_session_windows(self):
        session_index = {f"S{i}": i for i in range(600)}
        events = [
            {"event_id": "e95", "first_public_date": "S95"},
            {"event_id": "e200", "first_public_date": "S200"},
            {"event_id": "e250", "first_public_date": "S250"},
            {"event_id": "e300", "first_public_date": "S300"},
        ]
        self.assertEqual(
            [e["event_id"] for e in select_driver_events(events, session_index, 300, 126)],
            ["e200", "e250", "e300"],
        )
        self.assertEqual(
            [e["event_id"] for e in select_driver_events(events, session_index, 300, 252)],
            ["e95", "e200", "e250", "e300"],
        )
        self.assertEqual(
            [e["event_id"] for e in select_driver_events(events, session_index, 300, 504)],
            ["e95", "e200", "e250", "e300"],
        )

    def test_selected_driver_events_include_trading_session_age(self):
        session_index = {f"S{i}": i for i in range(600)}
        selected = select_driver_events(
            [{"event_id": "old", "first_public_date": "S100"}],
            session_index, 300, 252,
        )
        self.assertEqual(selected[0]["_age_sessions"], 200)
        self.assertEqual(selected[0]["event_id"], "old")

    def test_compact_state_does_not_use_stale_orders_and_earnings_as_current_drivers(self):
        events = [
            {
                "event_id": "old-order", "event_type": "order_activity_increased",
                "first_public_date": "2019-01-01", "pit_verified": True,
                "beneficiary_verified": True, "source_url": "https://example.com/order",
                "evidence_grade": "A", "_age_sessions": 300,
            },
            {
                "event_id": "old-profit", "event_type": "profit_growth",
                "first_public_date": "2019-01-01", "pit_verified": True,
                "beneficiary_verified": True, "source_url": "https://example.com/profit",
                "evidence_grade": "A", "_age_sessions": 300,
            },
        ]
        with patch("scripts.scan_mainwave_history.evaluate_stage", return_value={}):
            state = compact_state(
                {"asof_date": "2020-01-10", "stock_ret20_pct": 8.0,
                 "stock_ret60_pct": 12.0, "adj_close": 12.0, "ma20": 11.0},
                {}, fundamental_events=events, driver_events=events,
            )
        self.assertEqual(state["mainwave_type"], "UNCONFIRMED_OR_INSUFFICIENT_EVIDENCE")
        self.assertEqual(state["mainwave_driver_candidates"], [])
        self.assertEqual(state["mainwave_current_driver_event_count"], 0)
        self.assertEqual(
            {row["event_id"] for row in state["mainwave_stale_driver_evidence"]},
            {"old-order", "old-profit"},
        )

    def test_rejects_zero_or_negative_lookback(self):
        with self.assertRaises(ValueError):
            select_driver_events([], {"S0": 0}, 0, 0)

    def test_preserves_missing_event_registry_as_none(self):
        self.assertIsNone(select_driver_events(None, {"S0": 0}, 0, 252))


if __name__ == "__main__":
    unittest.main()
