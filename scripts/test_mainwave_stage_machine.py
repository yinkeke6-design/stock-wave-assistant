import unittest

from scripts.mainwave.stage_machine import (evaluate_stage, evaluate_continuation_path, advance_base_lifecycle, evaluate_dynamic_base_candidates)


def sample(**overrides):
    row = {
        "status": "COMPUTED_REAL_OHLCV",
        "asof_date": "2026-12-15",
        "tradable_bars_le_asof": 600,
        "adj_close": 110.0,
        "ma20": 108.0,
        "ma60": 104.0,
        "ma120": 100.0,
        "base_120d_width_pct": 20.0,
        "base_250d_width_pct": 35.0,
        "base_6_to_24m_width_pct": 55.0,
        "stock_ret20_pct": 5.0,
        "stock_ret60_pct": 12.0,
        "pos_in_250d_pct": 85.0,
        "day_volume_ratio_vs_20d": 1.0,
        "ma_bullish_aligned": True,
        "vcp": {"vcp_contracting": False},
        "false_breakdown_reclaim": False,
    }
    row.update(overrides)
    return row


class MainWaveStageMachineTests(unittest.TestCase):
    def test_missing_history_is_blocked_not_prelaunch(self):
        result = evaluate_stage(technical={"status": "NOT_AVAILABLE"})
        self.assertIsNone(result["stage"])
        self.assertEqual(result["status"], "BLOCKED_DATA_GAP")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_trend_stage(self):
        result = evaluate_stage(technical=sample())
        self.assertEqual(result["stage"], "TREND")

    def test_watch_stage(self):
        row = sample(ma_bullish_aligned=False, vcp={"vcp_contracting": True},
                     day_volume_ratio_vs_20d=1.0, pos_in_250d_pct=50)
        self.assertEqual(evaluate_stage(technical=row)["stage"], "WATCH")

    def test_vcp_only_trigger_requires_near_high_price_location(self):
        row = sample(ma_bullish_aligned=False, ma20=105, ma60=104,
                     vcp={"vcp_contracting": True}, day_volume_ratio_vs_20d=1.5,
                     pos_in_250d_pct=55, stock_ret20_pct=0, stock_ret60_pct=0)
        result = evaluate_stage(technical=row)
        self.assertEqual(result["stage"], "WATCH")
        self.assertFalse(result["signals"]["vcp_trigger_position_gate"])
        self.assertFalse(result["signals"]["vcp_trigger_confirmed"])

    def test_vcp_trigger_qualifies_near_250d_high(self):
        row = sample(ma_bullish_aligned=False, ma20=105, ma60=104,
                     vcp={"vcp_contracting": True}, day_volume_ratio_vs_20d=1.5,
                     pos_in_250d_pct=85, stock_ret20_pct=0, stock_ret60_pct=0)
        result = evaluate_stage(technical=row)
        self.assertEqual(result["stage"], "TRIGGER")
        self.assertTrue(result["signals"]["vcp_trigger_position_gate"])
        self.assertTrue(result["signals"]["vcp_trigger_confirmed"])

    def test_false_breakdown_reclaim_remains_independent_trigger_route(self):
        row = sample(ma_bullish_aligned=False, ma20=105, ma60=104,
                     vcp={"vcp_contracting": False}, false_breakdown_reclaim=True,
                     day_volume_ratio_vs_20d=1.5, pos_in_250d_pct=55,
                     stock_ret20_pct=0, stock_ret60_pct=0)
        self.assertEqual(evaluate_stage(technical=row)["stage"], "TRIGGER")

    def test_hold_requires_explicit_position(self):
        result = evaluate_stage(technical=sample(), position_held=True)
        self.assertEqual(result["stage"], "HOLD")

    def test_exit_requires_held_position_and_structure_break(self):
        row = sample(adj_close=90, ma20=92, ma60=100, stock_ret20_pct=-8)
        self.assertEqual(evaluate_stage(technical=row)["stage"], "BASE")
        result = evaluate_stage(technical=row, position_held=True, previous_stage="HOLD")
        self.assertEqual(result["stage"], "EXIT")

    def test_technical_trend_is_downgraded_without_full_evidence_confirmation(self):
        radar = {
            "tier": "OBSERVATION_POOL",
            "confirmation_gates": {
                "policy_pit_available": True,
                "institutional_pit_evidence_available": False,
            },
        }
        result = evaluate_stage(technical=sample(), radar=radar)
        self.assertEqual(result["technical_stage_before_evidence_gate"], "TREND")
        self.assertEqual(result["stage"], "WATCH")
        self.assertEqual(result["status"], "EVIDENCE_GATED_DOWNGRADE")
        self.assertTrue(result["evidence_gated"])
        self.assertEqual(result["radar_tier"], "OBSERVATION_POOL")

    def test_risk_warning_blocks_unheld_technical_stage(self):
        result = evaluate_stage(
            technical=sample(),
            radar={"tier": "RISK_WARNING", "confirmation_gates": {}},
        )
        self.assertIsNone(result["stage"])
        self.assertEqual(result["status"], "BLOCKED_EVIDENCE_RISK")
        self.assertEqual(result["technical_stage_before_evidence_gate"], "TREND")

    def test_held_position_management_is_not_overridden_by_radar_gate(self):
        result = evaluate_stage(
            technical=sample(),
            radar={"tier": "RISK_WARNING"},
            position_held=True,
        )
        self.assertEqual(result["stage"], "HOLD")

    def test_confirmation_tier_with_missing_gates_is_not_trusted(self):
        radar = {
            "tier": "MAIN_WAVE_CONFIRMATION",
            "pit_only_verified": True,
            "confirmation_gates": {
                "policy_pit_available": True,
                "technical_real_ohlcv": True,
            },
        }
        result = evaluate_stage(technical=sample(), radar=radar)
        self.assertEqual(result["stage"], "WATCH")
        self.assertFalse(result["radar_confirmation_valid"])
        self.assertEqual(result["status"], "EVIDENCE_GATED_DOWNGRADE")

    def test_confirmation_requires_all_pit_gates_and_pit_flag(self):
        keys = (
            "policy_pit_available", "industry_pit_available",
            "policy_industry_chain_consistent", "beneficiary_authoritative",
            "financial_five_dimensions_available",
            "financial_quality_disclosed", "financial_quality_non_adverse",
            "institutional_pit_evidence_available", "technical_real_ohlcv",
            "ma_bullish_aligned", "volume_or_vcp_trigger", "no_risk_flags",
        )
        radar = {
            "tier": "MAIN_WAVE_CONFIRMATION",
            "pit_only_verified": True,
            "confirmation_gates": {key: True for key in keys},
        }
        result = evaluate_stage(technical=sample(), radar=radar)
        self.assertEqual(result["stage"], "TREND")
        self.assertTrue(result["radar_confirmation_valid"])

    def test_confirmation_is_blocked_by_adverse_financial_quality_at_final_boundary(self):
        keys = (
            "policy_pit_available", "industry_pit_available",
            "policy_industry_chain_consistent", "beneficiary_authoritative",
            "financial_five_dimensions_available", "financial_quality_disclosed",
            "financial_quality_non_adverse", "institutional_pit_evidence_available",
            "technical_real_ohlcv", "ma_bullish_aligned",
            "volume_or_vcp_trigger", "no_risk_flags",
        )
        gates = {key: True for key in keys}
        gates["financial_quality_non_adverse"] = False
        radar = {
            "tier": "MAIN_WAVE_CONFIRMATION",
            "pit_only_verified": True,
            "confirmation_gates": gates,
        }
        result = evaluate_stage(technical=sample(), radar=radar)
        self.assertEqual(result["stage"], "WATCH")
        self.assertFalse(result["radar_confirmation_valid"])
        self.assertEqual(result["status"], "EVIDENCE_GATED_DOWNGRADE")

    def test_confirmation_without_pit_verification_is_not_trusted(self):
        keys = (
            "policy_pit_available", "industry_pit_available",
            "policy_industry_chain_consistent", "beneficiary_authoritative",
            "financial_five_dimensions_available",
            "financial_quality_disclosed", "financial_quality_non_adverse",
            "institutional_pit_evidence_available", "technical_real_ohlcv",
            "ma_bullish_aligned", "volume_or_vcp_trigger", "no_risk_flags",
        )
        radar = {
            "tier": "MAIN_WAVE_CONFIRMATION",
            "pit_only_verified": False,
            "confirmation_gates": {key: True for key in keys},
        }
        result = evaluate_stage(technical=sample(), radar=radar)
        self.assertEqual(result["stage"], "WATCH")
        self.assertFalse(result["radar_confirmation_valid"])

    def test_wide_base_is_not_promoted(self):
        row = sample(base_120d_width_pct=80, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130)
        result = evaluate_stage(technical=row)
        self.assertIsNone(result["stage"])
        self.assertEqual(result["status"], "BASE_NOT_QUALIFIED")


    def test_continuation_observation_is_independent_of_long_base_width(self):
        row = sample(base_120d_width_pct=80, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130, amount_ratio_5_20=0.85)
        result = evaluate_stage(technical=row)
        self.assertEqual(result["stage"], "WATCH")
        self.assertFalse(result["base_valid"])
        self.assertIsNone(result["long_base_stage_before_continuation"])
        self.assertEqual(result["stage_path"], "CONTINUATION")
        self.assertEqual(result["status"], "CONTINUATION_OBSERVATION")
        self.assertEqual(result["continuation_path"]["status"], "OBSERVATION_CANDIDATE")
        self.assertEqual(result["continuation_path"]["trade_signal"], "NONE")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_confirmed_radar_can_be_observed_on_continuation_path_without_trigger(self):
        keys = (
            "policy_pit_available", "industry_pit_available",
            "policy_industry_chain_consistent", "beneficiary_authoritative",
            "financial_five_dimensions_available",
            "financial_quality_disclosed", "financial_quality_non_adverse",
            "institutional_pit_evidence_available", "technical_real_ohlcv",
            "ma_bullish_aligned", "volume_or_vcp_trigger", "no_risk_flags",
        )
        row = sample(base_120d_width_pct=80, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130, amount_ratio_5_20=0.85)
        radar = {
            "tier": "MAIN_WAVE_CONFIRMATION",
            "pit_only_verified": True,
            "confirmation_gates": {key: True for key in keys},
        }
        result = evaluate_stage(technical=row, radar=radar)
        self.assertEqual(result["stage"], "WATCH")
        self.assertTrue(result["radar_confirmation_valid"])
        self.assertEqual(result["stage_path"], "CONTINUATION")
        self.assertEqual(result["status"], "CONTINUATION_OBSERVATION")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_confirmed_pit_catalyst_gets_watch_even_without_long_base_or_continuation(self):
        keys = (
            "policy_pit_available", "industry_pit_available",
            "policy_industry_chain_consistent", "beneficiary_authoritative",
            "financial_five_dimensions_available",
            "financial_quality_disclosed", "financial_quality_non_adverse",
            "institutional_pit_evidence_available", "technical_real_ohlcv",
            "ma_bullish_aligned", "volume_or_vcp_trigger", "no_risk_flags",
        )
        row = sample(
            base_120d_width_pct=75.0,
            base_250d_width_pct=89.0,
            base_6_to_24m_width_pct=176.0,
            pos_in_250d_pct=69.0,
            stock_ret20_pct=3.25,
            stock_ret60_pct=10.58,
            vcp={"vcp_contracting": True},
            day_volume_ratio_vs_20d=1.01,
            amount_ratio_5_20=None,
        )
        radar = {
            "tier": "MAIN_WAVE_CONFIRMATION",
            "pit_only_verified": True,
            "confirmation_gates": {key: True for key in keys},
        }
        result = evaluate_stage(technical=row, radar=radar)
        self.assertFalse(result["base_valid"])
        self.assertFalse(result["continuation_path"]["eligible"])
        self.assertTrue(result["radar_confirmation_valid"])
        self.assertEqual(result["stage"], "WATCH")
        self.assertEqual(result["stage_path"], "CATALYST_REPRICING")
        self.assertEqual(result["status"], "CLASSIFIED")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_risk_warning_still_blocks_continuation_watch(self):
        row = sample(base_120d_width_pct=80, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130, amount_ratio_5_20=0.85)
        result = evaluate_stage(technical=row, radar={"tier": "RISK_WARNING"})
        self.assertIsNone(result["stage"])
        self.assertEqual(result["status"], "BLOCKED_EVIDENCE_RISK")
        self.assertEqual(result["continuation_path"]["status"], "BLOCKED_RISK_WARNING")

    def test_continuation_requires_consolidation_and_controlled_momentum(self):
        row = sample(amount_ratio_5_20=1.10)
        result = evaluate_continuation_path(technical=row)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["status"], "NOT_QUALIFIED")
        row = sample(amount_ratio_5_20=0.85, stock_ret20_pct=15, stock_ret60_pct=12)
        result = evaluate_continuation_path(technical=row)
        self.assertFalse(result["eligible"])

    def test_continuation_is_blocked_by_radar_risk_warning(self):
        row = sample(amount_ratio_5_20=0.85)
        result = evaluate_continuation_path(
            technical=row, radar={"tier": "RISK_WARNING"}
        )
        self.assertFalse(result["eligible"])
        self.assertEqual(result["status"], "BLOCKED_RISK_WARNING")

    def test_long_base_accepts_one_independent_width_window(self):
        row = sample(base_120d_width_pct=20, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130)
        result = evaluate_stage(technical=row)
        self.assertTrue(result["base_valid"])
        self.assertEqual(result["long_base_evidence"]["qualified_width_windows"],
                         ["base_120d_width_pct"])

    def test_long_base_uses_existing_multi_band_duration_evidence(self):
        row = sample(base_120d_width_pct=80, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130,
                     technical_path_evidence={
                         "status": "AVAILABLE",
                         "consolidation_duration_sensitivity": {
                             "10pct": {"sessions": 12, "range_width_pct": 9.0},
                             "15pct": {"sessions": 85, "range_width_pct": 14.0,
                                       "amount_metrics_status": "AVAILABLE",
                                       "turnover_metrics_status": "AVAILABLE"},
                             "20pct": {"sessions": 90, "range_width_pct": 18.0},
                             "30pct": {"sessions": 90, "range_width_pct": 18.0},
                         },
                         "prior_consolidation_duration_sensitivity": {},
                     })
        result = evaluate_stage(technical=row)
        self.assertFalse(result["base_valid"])
        self.assertEqual(result["long_base_evidence"]["consolidation_duration_candidates"][0]["band"],
                         "15pct")
        self.assertEqual(len(result["long_base_evidence"]["medium_base_candidates_not_long_base"]), 3)
        self.assertIsNone(result["stage"])

    def test_missing_width_windows_are_unknown_not_global_blockers(self):
        row = sample(base_120d_width_pct=None, base_250d_width_pct=None,
                     base_6_to_24m_width_pct=None,
                     technical_path_evidence={
                         "status": "AVAILABLE",
                         "consolidation_duration_sensitivity": {
                             "30pct": {"sessions": 75, "range_width_pct": 27.0}
                         },
                         "prior_consolidation_duration_sensitivity": {},
                     })
        result = evaluate_stage(technical=row)
        self.assertFalse(result["base_valid"])
        self.assertEqual(len(result["long_base_evidence"]["medium_base_candidates_not_long_base"]), 1)
        self.assertIsNone(result["base_width_gates"]["base_120d_width_pct"])
        self.assertIsNone(result["stage"])
        self.assertFalse(result["base_valid"])

    def test_wide_base_without_independent_evidence_remains_unqualified(self):
        row = sample(base_120d_width_pct=80, base_250d_width_pct=95,
                     base_6_to_24m_width_pct=130)
        result = evaluate_stage(technical=row)
        self.assertFalse(result["base_valid"])
        self.assertIsNone(result["stage"])

    def test_250_session_gate_does_not_block_short_history_radar_watch(self):
        row = sample(
            tradable_bars_le_asof=100,
            ma120=None,
            base_120d_width_pct=None,
            base_250d_width_pct=None,
            base_6_to_24m_width_pct=None,
            pos_in_250d_pct=None,
        )
        result = evaluate_stage(
            technical=row,
            radar={"tier": "PRE_LAUNCH_RADAR", "confirmation_gates": {}},
        )
        self.assertEqual(result["stage"], "WATCH")
        self.assertFalse(result["base_valid"])
        self.assertEqual(result["stage_path"], "EVIDENCE_RADAR")
        self.assertIsNone(result["long_base_stage_before_continuation"])
        self.assertEqual(result["continuation_path"]["status"], "BLOCKED_DATA_GAP")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_short_history_without_radar_is_not_misreported_as_data_gap(self):
        row = sample(
            tradable_bars_le_asof=100,
            ma120=None,
            base_120d_width_pct=None,
            base_250d_width_pct=None,
            base_6_to_24m_width_pct=None,
            pos_in_250d_pct=None,
        )
        result = evaluate_stage(technical=row)
        self.assertIsNone(result["stage"])
        self.assertEqual(result["status"], "BASE_NOT_QUALIFIED")
        self.assertFalse(result["base_valid"])

    def test_consolidation_quality_diagnostics_are_descriptive_not_gating(self):
        row = sample(
            base_120d_width_pct=80, base_250d_width_pct=95,
            base_6_to_24m_width_pct=130,
            technical_path_evidence={
                "status": "AVAILABLE",
                "consolidation_duration_sensitivity": {
                    "20pct": {
                        "sessions": 80, "range_width_pct": 18.0,
                        "late_low_vs_early_low_pct": 2.5,
                        "late_vs_early_return_volatility_ratio": 0.72,
                        "amount_late_vs_early_ratio": 0.65,
                        "turnover_late_vs_early_ratio": 1.12,
                        "amount_metrics_status": "AVAILABLE",
                        "turnover_metrics_status": "AVAILABLE",
                    }
                },
                "prior_consolidation_duration_sensitivity": {},
            },
        )

        result = evaluate_stage(technical=row)
        candidate = result["long_base_evidence"]["consolidation_duration_candidates"][0]

        self.assertFalse(result["base_valid"])
        self.assertEqual(candidate["quality_profile"], "DESCRIPTIVE_NON_GATING")
        self.assertEqual(candidate["low_structure"], "HIGHER_LOW")
        self.assertEqual(candidate["volatility_state"], "CONTRACTING")
        self.assertEqual(candidate["amount_state"], "QUIETER")
        self.assertEqual(candidate["turnover_state"], "NOT_QUIETER")

    def test_missing_consolidation_quality_fields_remain_unknown(self):
        row = sample(
            base_120d_width_pct=80, base_250d_width_pct=95,
            base_6_to_24m_width_pct=130,
            technical_path_evidence={
                "status": "AVAILABLE",
                "consolidation_duration_sensitivity": {
                    "30pct": {"sessions": 75, "range_width_pct": 28.0}
                },
                "prior_consolidation_duration_sensitivity": {},
            },
        )

        result = evaluate_stage(technical=row)
        candidate = result["long_base_evidence"]["consolidation_duration_candidates"][0]

        self.assertFalse(result["base_valid"])
        self.assertEqual(candidate["low_structure"], "UNKNOWN")
        self.assertEqual(candidate["volatility_state"], "UNKNOWN")
        self.assertEqual(candidate["amount_state"], "UNKNOWN")
        self.assertEqual(candidate["turnover_state"], "UNKNOWN")

    def test_duration_evidence_must_match_its_named_band_ceiling(self):
        row = sample(
            base_120d_width_pct=80, base_250d_width_pct=95,
            base_6_to_24m_width_pct=130,
            technical_path_evidence={
                "status": "AVAILABLE",
                "consolidation_duration_sensitivity": {
                    "15pct": {"sessions": 85, "range_width_pct": 19.0},
                    "30pct": {"sessions": 90, "range_width_pct": 31.0},
                },
                "prior_consolidation_duration_sensitivity": {},
            },
        )
        result = evaluate_stage(technical=row)
        self.assertFalse(result["base_valid"])
        self.assertEqual(result["long_base_evidence"]["consolidation_duration_candidates"], [])
        self.assertIsNone(result["stage"])


    def test_long_base_duration_requires_at_least_120_trading_sessions(self):
        row = sample(
            base_120d_width_pct=80, base_250d_width_pct=95,
            base_6_to_24m_width_pct=130,
            technical_path_evidence={
                "status": "AVAILABLE",
                "consolidation_duration_sensitivity": {
                    "20pct": {"sessions": 120, "range_width_pct": 18.0}
                },
                "prior_consolidation_duration_sensitivity": {},
            },
        )
        result = evaluate_stage(technical=row)
        self.assertTrue(result["base_valid"])
        self.assertEqual(
            result["long_base_evidence"]["qualified_long_duration_candidates"][0]["sessions"],
            120,
        )


    def test_lifecycle_preserves_base_anchor_after_range_expansion(self):
        first = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
            "base_range_high": 25.10, "base_range_low": 21.80,
            "base_width_pct": 14.95,
        })
        self.assertEqual(first["status"], "BASE_WATCH")
        next_bar = advance_base_lifecycle(
            previous_state=first["state"],
            technical={
                "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-27",
                "adj_close": 26.25, "ma20": 23.6, "ma60": 22.8,
                "base_valid": False,
            },
        )
        self.assertEqual(next_bar["status"], "BREAKOUT_CONFIRMED")
        self.assertEqual(next_bar["base_anchor_date"], "2014-01-06")
        self.assertEqual(next_bar["breakout_date"], "2014-01-27")
        self.assertAlmostEqual(next_bar["state"]["base_high"], 25.10)
        self.assertEqual(next_bar["trade_signal"], "NONE")

    def test_lifecycle_requires_explicit_base_bounds_and_real_data(self):
        missing = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
        })
        self.assertEqual(missing["status"], "NO_BASE_ANCHOR")
        blocked = advance_base_lifecycle(technical={
            "status": "NOT_AVAILABLE", "asof_date": "2014-01-06",
        })
        self.assertEqual(blocked["status"], "BLOCKED_DATA_GAP")

    def test_lifecycle_invalidates_only_after_floor_buffer_break(self):
        first = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
            "base_range_high": 25.10, "base_range_low": 21.80,
        })
        broken = advance_base_lifecycle(
            previous_state=first["state"],
            technical={"status": "COMPUTED_REAL_OHLCV",
                       "asof_date": "2014-01-07", "adj_close": 21.0},
        )
        self.assertEqual(broken["status"], "INVALIDATED")

    def test_lifecycle_expiry_uses_trading_bar_count_not_calendar_days(self):
        first = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
            "base_range_high": 25.10, "base_range_low": 21.80,
        })
        state = dict(first["state"])
        state["sessions_since_anchor"] = 120
        expired = advance_base_lifecycle(
            previous_state=state,
            technical={"status": "COMPUTED_REAL_OHLCV",
                       "asof_date": "2014-07-01", "adj_close": 24.0},
        )
        self.assertEqual(expired["status"], "EXPIRED")


    def test_lifecycle_tracks_breakout_retest_and_reclaim(self):
        anchored = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
            "base_range_high": 25.10, "base_range_low": 21.80,
        })
        breakout = advance_base_lifecycle(
            previous_state=anchored["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-27",
                       "adj_close": 26.25, "ma20": 23.6, "ma60": 22.8},
        )
        retest = advance_base_lifecycle(
            previous_state=breakout["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-28",
                       "adj_close": 25.5},
        )
        still_retesting = advance_base_lifecycle(
            previous_state=retest["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-29",
                       "adj_close": 26.20},
        )
        reclaim = advance_base_lifecycle(
            previous_state=still_retesting["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-30",
                       "adj_close": 26.4},
        )
        self.assertEqual(breakout["status"], "BREAKOUT_CONFIRMED")
        self.assertEqual(breakout["state"]["breakout_level"], 26.25)
        self.assertEqual(retest["status"], "PULLBACK_RETEST")
        self.assertEqual(still_retesting["status"], "PULLBACK_RETEST")
        self.assertEqual(still_retesting["state"]["breakout_date"], "2014-01-27")
        self.assertEqual(still_retesting["state"]["breakout_level"], 26.25)
        self.assertEqual(reclaim["status"], "BREAKOUT_RECLAIMED")
        self.assertEqual(reclaim["state"]["base_anchor_date"], "2014-01-06")
        self.assertEqual(reclaim["trade_signal"], "NONE")


    def test_terminal_lifecycle_restarts_only_for_materially_distinct_new_base(self):
        old = {
            "status": "INVALIDATED",
            "base_start_date": "2013-01-01",
            "base_anchor_date": "2013-06-01",
            "base_high": 30.0,
            "base_low": 20.0,
            "sessions_since_anchor": 130,
            "last_asof_date": "2013-12-31",
        }
        same_range = advance_base_lifecycle(
            previous_state=old,
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-02",
                       "adj_close": 23.0, "base_valid": True,
                       "base_range_high": 29.5, "base_range_low": 20.5,
                       "base_start_date": "2013-07-01"},
        )
        self.assertEqual(same_range["status"], "INVALIDATED")
        new_range = advance_base_lifecycle(
            previous_state=old,
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-03",
                       "adj_close": 21.0, "base_valid": True,
                       "base_range_high": 27.0, "base_range_low": 17.0,
                       "base_start_date": "2013-08-01"},
        )
        self.assertEqual(new_range["status"], "BASE_WATCH")
        self.assertEqual(new_range["state"]["base_start_date"], "2013-08-01")


    def test_lifecycle_marks_deep_breakout_failure_without_confusing_base_floor(self):
        anchored = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
            "base_range_high": 25.10, "base_range_low": 21.80,
        })
        breakout = advance_base_lifecycle(
            previous_state=anchored["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-27",
                       "adj_close": 26.25, "ma20": 23.6, "ma60": 22.8},
        )
        failed = advance_base_lifecycle(
            previous_state=breakout["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-28",
                       "adj_close": 24.80},
        )
        self.assertEqual(failed["status"], "BREAKOUT_FAILED")
        self.assertEqual(failed["state"]["breakout_date"], "2014-01-27")
        self.assertEqual(failed["state"]["breakout_level"], 26.25)
        self.assertEqual(failed["trade_signal"], "NONE")

        still_failed = advance_base_lifecycle(
            previous_state=failed["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-29",
                       "adj_close": 25.00, "base_valid": True,
                       "base_range_high": 25.10, "base_range_low": 21.80,
                       "base_start_date": "2013-10-01"},
        )
        self.assertEqual(still_failed["status"], "BREAKOUT_FAILED")
        self.assertEqual(still_failed["state"]["base_anchor_date"], "2014-01-06")
        self.assertEqual(still_failed["trade_signal"], "NONE")


    def test_lifecycle_rejects_duplicate_and_out_of_order_asof_dates(self):
        anchored = advance_base_lifecycle(technical={
            "status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
            "adj_close": 23.46, "base_valid": True,
            "base_range_high": 25.10, "base_range_low": 21.80,
        })
        duplicate = advance_base_lifecycle(
            previous_state=anchored["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-06",
                       "adj_close": 23.80},
        )
        rewind = advance_base_lifecycle(
            previous_state=anchored["state"],
            technical={"status": "COMPUTED_REAL_OHLCV", "asof_date": "2014-01-03",
                       "adj_close": 23.80},
        )
        for result in (duplicate, rewind):
            self.assertEqual(result["status"], "BLOCKED_NON_MONOTONIC_ASOF")
            self.assertEqual(result["state"], anchored["state"])
            self.assertEqual(result["trade_signal"], "NONE")


    def test_dynamic_box_base_rejects_unsupported_bands_and_invalid_widths(self):
        technical = {
            "status": "COMPUTED_REAL_OHLCV",
            "asof_date": "2026-01-05",
            "technical_path_evidence": {
                "status": "AVAILABLE",
                "consolidation_duration_sensitivity": {
                    "999pct": {"sessions": 120, "range_width_pct": 10.0},
                    "20pct": {"sessions": 120, "range_width_pct": -1.0},
                    "15pct": {"sessions": 120, "range_width_pct": 16.0},
                    "10pct": {"sessions": 59, "range_width_pct": 5.0},
                },
                "prior_consolidation_duration_sensitivity": {},
                "downside_exhaustion": {},
                "volatility": {},
            },
        }
        result = evaluate_dynamic_base_candidates(technical=technical)
        path = result["paths"]["BOX_BASE"]
        self.assertEqual(path["status"], "NOT_OBSERVED")
        self.assertEqual(path["evidence"]["candidates"], [])

    def test_false_reclaim_uses_actual_causal_boolean_schema(self):
        technical = {
            "status": "COMPUTED_REAL_OHLCV",
            "asof_date": "2014-01-23",
            "technical_path_evidence": {"status": "AVAILABLE"},
            "false_breakdown_reclaim": True,
        }
        result = evaluate_dynamic_base_candidates(technical=technical)
        path = result["paths"]["FALSE_BREAK_RECLAIM"]
        self.assertEqual(path["status"], "CANDIDATE")
        self.assertEqual(path["evidence"]["confirmation_date"], "2014-01-23")

    def test_false_reclaim_missing_value_stays_unavailable(self):
        technical = {
            "status": "COMPUTED_REAL_OHLCV",
            "asof_date": "2014-01-23",
            "technical_path_evidence": {"status": "AVAILABLE"},
            "false_breakdown_reclaim": None,
        }
        result = evaluate_dynamic_base_candidates(technical=technical)
        self.assertEqual(result["paths"]["FALSE_BREAK_RECLAIM"]["status"], "UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
