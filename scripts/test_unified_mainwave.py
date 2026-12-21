import unittest

from mainwave.unified_mainwave import evaluate_unified_mainwave_observation


class UnifiedMainwaveObservationTests(unittest.TestCase):

    def test_early_transition_requires_two_distinct_pit_disclosure_dates(self):
        events = [
            {"event_type": "order_activity_increased", "first_public_date": "2014-04-18", "age_sessions": 20},
            {"event_type": "capacity_utilization_improved", "first_public_date": "2014-04-18", "age_sessions": 20},
            {"event_type": "product_reliability_qualified", "first_public_date": "2014-04-18", "age_sessions": 20},
            {"event_type": "mass_production_started", "first_public_date": "2014-04-18", "age_sessions": 20},
            {"event_type": "revenue_growth", "first_public_date": "2014-04-18", "age_sessions": 20},
            {"event_type": "profit_growth", "first_public_date": "2014-04-18", "age_sessions": 20},
        ]
        base = {
            "asof_date": "2014-05-28", "tier": "多类证据共振观察",
            "evidence_score": 5.75, "evidence_group_count": 6,
            "verified_pit_event_count": 6, "verified_pit_events": events,
        }
        types = {"driver_candidates": ["TECHNICAL_BREAKTHROUGH"], "qualified_types": []}
        context = {
            "ret20_pct": 12.31, "ret60_pct": -3.94,
            "close_vs_ma20_pct": 2.0, "close_vs_ma60_pct": 1.0,
            "drawdown_from_60d_high_pct": -8.0,
            "recent_to_prior_volatility_ratio": 0.8, "pos250_pct": 70.0,
            "close_vs_prior_60d_high_pct": -1.0,
        }
        one_date = evaluate_unified_mainwave_observation(
            asof_date="2014-05-28", technical_stage="WATCH",
            early_repricing_observation={**base, "verified_pit_disclosure_date_count": 1},
            mainwave_type_classification=types, technical_context=context,
        )
        self.assertFalse(one_date["early_transition_candidate"])
        self.assertFalse(one_date["launch_point_candidate"])
        two_dates = evaluate_unified_mainwave_observation(
            asof_date="2014-05-28", technical_stage="WATCH",
            early_repricing_observation={**base, "verified_pit_disclosure_date_count": 2},
            mainwave_type_classification=types, technical_context=context,
        )
        self.assertTrue(two_dates["early_transition_candidate"])
        self.assertTrue(two_dates["launch_point_candidate"])
        self.assertFalse(two_dates["launch_point_confirmed"])
        self.assertEqual(two_dates["trade_signal"], "NONE")

    def test_pit_disclosure_and_source_counts_are_exposed_for_audit(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-05-28", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 10.95,
                "evidence_group_count": 8, "verified_pit_event_count": 11,
                "verified_pit_disclosure_date_count": 3,
                "verified_pit_source_count": 3,
                "counter_evidence_count": 2,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": [],
            },
        )
        self.assertEqual(result["verified_pit_event_count"], 11)
        self.assertEqual(result["verified_pit_disclosure_date_count"], 3)
        self.assertEqual(result["verified_pit_source_count"], 3)
        self.assertEqual(result["counter_evidence_count"], 2)
        self.assertTrue(result["risk_review_required"])

    def test_old_persistent_milestone_cannot_confirm_a_new_ignition(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2016-10-20",
            technical_stage="TRIGGER",
            early_repricing_observation={
                "tier": "增强观察",
                "evidence_score": 3.0,
                "evidence_group_count": 2,
                "verified_pit_event_count": 1,
                "verified_pit_events": [{
                    "event_type": "mass_production_started",
                    "first_public_date": "2015-03-26",
                    "age_sessions": 239,
                }],
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH"],
            },
        )
        self.assertTrue(result["launch_point_candidate"])
        self.assertEqual(result["driver_fresh_qualified_event_count_type_aware"], 0)
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_strong_repricing_confluence_surfaces_unconfirmed_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2026-01-12",
            technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2026-01-12", "tier": "多类证据共振观察",
                "evidence_score": 5.75, "evidence_group_count": 7,
                "verified_pit_event_count": 0, "counter_evidence_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertTrue(result["candidate"])
        self.assertEqual(result["status"], "MULTI_EVIDENCE_PRE_IGNITION_CANDIDATE")
        self.assertEqual(result["causal_confirmation_status"], "NO_VERIFIED_CAUSAL_DRIVER")
        self.assertEqual(result["technical_confirmation_status"], "WATCH_ONLY")
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_asset_transaction_expectation_surfaces_partial_driver_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-01-05",
            technical_stage="WATCH",
            early_repricing_observation={
                "tier": "增强观察", "evidence_score": 3.5,
                "evidence_group_count": 3, "verified_pit_event_count": 1,
                "verified_pit_events": [{"event_type": "mass_production_started", "first_public_date": "2014-06-16"}],
            },
            mainwave_type_classification={
                "driver_candidates": ["ASSET_REPRICING"],
                "qualified_types": [],
            },
        )
        self.assertTrue(result["candidate"])
        self.assertEqual(result["status"], "DRIVER_CATALYST_EXPECTATION_CANDIDATE")
        self.assertEqual(result["causal_confirmation_status"], "PARTIAL_PIT_CAUSAL_EVIDENCE")
        self.assertFalse(result["driver_type_qualified"])
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_repricing_confluence_without_technical_observation_is_not_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2013-01-30", technical_stage="NONE",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 5.6,
                "evidence_group_count": 5, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertFalse(result["candidate"])
        self.assertEqual(
            result["status"], "REPRICING_CONFLUENCE_AWAITING_TECHNICAL_OBSERVATION"
        )

    def test_verified_type_requires_repricing_observation_too(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-01-10", technical_stage="TRIGGER",
            early_repricing_observation={
                "tier": "增强观察", "evidence_score": 3.0,
                "evidence_group_count": 2, "verified_pit_event_count": 2,
            },
            mainwave_type_classification={
                "driver_candidates": ["EARNINGS_ACCELERATION"],
                "qualified_types": ["EARNINGS_ACCELERATION"],
            },
        )
        self.assertTrue(result["candidate"])
        self.assertEqual(result["status"], "DRIVER_BACKED_MAINWAVE_CANDIDATE")
        self.assertEqual(result["causal_confirmation_status"], "VERIFIED_CAUSAL_TYPE")
        self.assertFalse(result["launch_point_confirmed"])

    def test_initial_observation_does_not_become_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-01-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "初步观察", "evidence_score": 1.6,
                "evidence_group_count": 2, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertFalse(result["candidate"])
        self.assertEqual(result["status"], "INITIAL_REPRICING_OBSERVATION")

    def test_weak_confluence_with_watch_stage_is_not_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2013-11-28", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 4.6,
                "evidence_group_count": 4, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertFalse(result["candidate"])
        self.assertEqual(result["status"], "NO_UNIFIED_CANDIDATE")

    def test_counter_evidence_is_preserved_as_risk_review(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-01-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 5.6,
                "evidence_group_count": 5, "counter_evidence_count": 1,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertTrue(result["candidate"])
        self.assertTrue(result["risk_review_required"])

    def test_extreme_late_stage_extension_is_risk_blocked(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-06-12", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 10.6,
                "evidence_group_count": 8, "verified_pit_event_count": 8,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 79.51, "ret60_pct": 103.81,
                "ma20": 92.22, "ma60": 66.03, "pos250_pct": 85.71,
            },
        )
        self.assertFalse(result["candidate"])
        self.assertIn("EXTREME_SHORT_TERM_EXTENSION", result["technical_risk_blockers"])
        self.assertTrue(result["risk_review_required"])
        self.assertEqual(
            result["status"], "RISK_BLOCKED_TECHNICAL_EXHAUSTION_OR_STALE_DRIVER"
        )

    def test_weak_rolling_trend_is_risk_blocked(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-08-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 9.45,
                "evidence_group_count": 6, "verified_pit_event_count": 6,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 2.96, "ret60_pct": 29.55,
                "ma20": 73.74, "ma60": 80.33, "pos250_pct": 54.0,
            },
        )
        self.assertFalse(result["candidate"])
        self.assertIn(
            "BEARISH_MA_ALIGNMENT_WITH_STALLED_SHORT_MOMENTUM",
            result["technical_risk_blockers"],
        )

    def test_2015_june_false_candidate_blocked_by_extension_below_old_80pct_cutoff(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-06-16", technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2015-06-16", "tier": "多类证据共振观察",
                "evidence_score": 10.6, "evidence_group_count": 8,
                "verified_pit_event_count": 8,
                "verified_pit_events": [
                    {"event_type": "earnings_guidance_raised", "first_public_date": "2015-03-26"},
                    {"event_type": "profit_growth", "first_public_date": "2015-01-26"},
                ],
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 64.76, "ret60_pct": 93.85,
                "ma20": 96.1541, "ma60": 67.6546, "pos250_pct": 77.35,
            },
        )
        self.assertFalse(result["candidate"])
        self.assertIn("EXTREME_SHORT_TERM_EXTENSION", result["technical_risk_blockers"])

    def test_august_rollover_is_blocked_while_production_milestone_remains_active(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-08-12", technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2015-08-12", "tier": "多类证据共振观察",
                "evidence_score": 10.2, "evidence_group_count": 7,
                "verified_pit_event_count": 6,
                "verified_pit_events": [
                    {"event_type": "earnings_guidance_raised", "first_public_date": "2015-03-26"},
                    {"event_type": "mass_production_started", "first_public_date": "2015-03-26"},
                    {"event_type": "profit_growth", "first_public_date": "2015-01-26"},
                ],
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 7.74, "ret60_pct": 27.6,
                "ma20": 73.9574, "ma60": 80.8832, "pos250_pct": 53.57,
            },
        )
        self.assertFalse(result["candidate"])
        self.assertNotIn("VERIFIED_DRIVER_EVIDENCE_STALE", result["technical_risk_blockers"])
        self.assertIn(
            "BEARISH_MA_ALIGNMENT_WITH_STALLED_SHORT_MOMENTUM",
            result["technical_risk_blockers"],
        )
        self.assertEqual(result["driver_persistent_event_count"], 1)

    def test_august_2015_weak_rebound_does_not_reactivate_old_driver(self):
        for asof, ret20, ret60, ma20, ma60 in [
            ("2015-08-13", 7.56, 17.76, 74.225, 81.0747),
            ("2015-08-14", -1.38, 5.37, 74.1725, 81.1384),
        ]:
            result = evaluate_unified_mainwave_observation(
                asof_date=asof, technical_stage="WATCH",
                early_repricing_observation={
                    "tier": "多类证据共振观察", "evidence_score": 10.2,
                    "evidence_group_count": 7, "verified_pit_event_count": 6,
                    "verified_pit_events": [
                        {"event_type": "mass_production_started", "first_public_date": "2015-03-26"},
                    ],
                },
                mainwave_type_classification={
                    "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                    "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                },
                technical_context={
                    "ret20_pct": ret20, "ret60_pct": ret60,
                    "ma20": ma20, "ma60": ma60, "pos250_pct": 54.0,
                },
            )
            self.assertFalse(result["candidate"], asof)
            self.assertIn("WEAK_REBOUND_BELOW_MEDIUM_TERM_TREND",
                          result["technical_risk_blockers"], asof)

    def test_bearish_deterioration_blocks_after_both_return_windows_turn_negative(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-08-18", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 10.2,
                "evidence_group_count": 7, "verified_pit_event_count": 6,
                "verified_pit_events": [
                    {"event_type": "mass_production_started", "first_public_date": "2015-03-26"},
                    {"event_type": "profit_growth", "first_public_date": "2015-03-26"},
                ],
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": -9.17, "ret60_pct": -21.34,
                "ma20": 73.811, "ma60": 80.7814, "pos250_pct": 45.68,
            },
        )
        self.assertFalse(result["candidate"])
        self.assertIn("BEARISH_TREND_DETERIORATION", result["technical_risk_blockers"])
        self.assertEqual(result["driver_persistent_event_count"], 1)

    def test_2014_early_observation_and_2026_preignition_are_retained(self):
        for asof, events, context in [
            ("2014-01-06", [{"first_public_date": "2013-10-31"}],
             {"ret20_pct": 1.25, "ret60_pct": 2.52, "ma20": 23.3179,
              "ma60": 22.4593, "pos250_pct": 80.36}),
            ("2026-01-12", [],
             {"ret20_pct": 19.97, "ret60_pct": 4.7, "ma20": 139.0976,
              "ma60": 140.7093, "pos250_pct": 79.18}),
        ]:
            result = evaluate_unified_mainwave_observation(
                asof_date=asof, technical_stage="WATCH",
                early_repricing_observation={
                    "asof_date": asof, "tier": "多类证据共振观察",
                    "evidence_score": 5.75, "evidence_group_count": 7,
                    "verified_pit_event_count": len(events),
                    "verified_pit_events": events,
                },
                mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
                technical_context=context,
            )
            self.assertTrue(result["candidate"], asof)
            self.assertEqual(result["technical_risk_blockers"], [], asof)

    def test_trigger_stage_is_reported_as_launch_candidate_not_confirmed_launch(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-01-07",
            technical_stage="TRIGGER",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.2,
                "evidence_group_count": 7, "verified_pit_event_count": 3,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
            technical_context={
                "ret20_pct": 3.04, "ret60_pct": 6.1,
                "ma20": 23.354, "ma60": 22.4827, "pos250_pct": 88.82,
            },
        )
        self.assertTrue(result["candidate"])
        self.assertTrue(result["launch_point_candidate"])
        self.assertEqual(
            result["launch_point_candidate_status"],
            "TECHNICAL_TRIGGER_WITH_PARTIAL_CAUSAL_EVIDENCE",
        )
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_watch_stage_remains_pre_ignition_not_launch_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-01-06",
            technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.2,
                "evidence_group_count": 7, "verified_pit_event_count": 3,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
            technical_context={
                "ret20_pct": 1.25, "ret60_pct": 2.52,
                "ma20": 23.3179, "ma60": 22.4593, "pos250_pct": 80.36,
            },
        )
        self.assertTrue(result["candidate"])
        self.assertFalse(result["launch_point_candidate"])
        self.assertEqual(result["launch_point_candidate_status"], "PRE_IGNITION_WATCH_ONLY")
        self.assertFalse(result["launch_point_confirmed"])

    def test_invalid_or_future_event_date_does_not_false_block_as_stale(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2020-01-01", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 5.6,
                "evidence_group_count": 5, "verified_pit_event_count": 1,
                "verified_pit_events": [
                    {"event_type": "mass_production_started", "first_public_date": "2014-06-16"},
                    {"event_type": "profit_growth", "first_public_date": "2020-01-02"},
                ],
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
        )
        self.assertTrue(result["candidate"])
        self.assertNotIn("VERIFIED_DRIVER_EVIDENCE_STALE", result["technical_risk_blockers"])


    def test_driver_backed_60d_breakout_survives_missing_base_stage(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-01-15",
            technical_stage=None,
            early_repricing_observation={
                "asof_date": "2015-01-15", "tier": "多类证据共振观察",
                "evidence_score": 11.85, "evidence_group_count": 7,
                "verified_pit_event_count": 17,
            },
            mainwave_type_classification={
                "driver_candidates": [
                    "TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION",
                    "ASSET_REPRICING",
                ],
                "qualified_types": [
                    "TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION",
                ],
            },
            technical_context={
                "ret20_pct": 9.46, "ret60_pct": 40.84,
                "ma20": 41.0989, "ma60": 39.4585, "pos250_pct": 100.0,
                "close_vs_prior_60d_high_pct": 5.744,
                "close_vs_ma20_pct": 14.942,
            },
        )
        self.assertTrue(result["candidate"])
        self.assertTrue(result["independent_driver_backed_breakout"])
        self.assertTrue(result["launch_point_candidate"])
        self.assertEqual(
            result["launch_point_candidate_status"],
            "DRIVER_BACKED_60D_BREAKOUT_WITH_VERIFIED_CAUSAL_TYPE",
        )
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_60d_breakout_without_causal_driver_does_not_create_launch_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-01-15",
            technical_stage=None,
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 11.85,
                "evidence_group_count": 7, "verified_pit_event_count": 0,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
            technical_context={
                "ret20_pct": 9.46, "ret60_pct": 40.84,
                "ma20": 41.0989, "ma60": 39.4585,
                "close_vs_prior_60d_high_pct": 5.744,
                "close_vs_ma20_pct": 14.942,
            },
        )
        self.assertFalse(result["independent_driver_backed_breakout"])
        self.assertFalse(result["launch_point_candidate"])

    def test_driver_backed_price_recovery_below_60d_high_is_not_launch_trigger(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-01-14",
            technical_stage=None,
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 13.6,
                "evidence_group_count": 8, "verified_pit_event_count": 19,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 4.21, "ret60_pct": 29.98,
                "ma20": 40.8946, "ma60": 39.2302,
                "close_vs_prior_60d_high_pct": -3.883,
                "close_vs_ma20_pct": 4.998,
            },
        )
        self.assertFalse(result["independent_driver_backed_breakout"])
        self.assertFalse(result["launch_point_candidate"])

    def test_2014_january_trigger_is_classified_as_early_launch_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-01-07",
            technical_stage="TRIGGER",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.2,
                "evidence_group_count": 7, "verified_pit_event_count": 3,
            },
            mainwave_type_classification={"driver_candidates": [], "qualified_types": []},
            technical_context={
                "ret20_pct": 3.04, "ret60_pct": 6.1,
                "ma20": 23.354, "ma60": 22.4827, "pos250_pct": 88.82,
            },
        )
        self.assertTrue(result["launch_point_candidate"])
        self.assertTrue(result["initial_launch_candidate"])
        self.assertFalse(result["reacceleration_candidate"])
        self.assertEqual(result["launch_timing_classification"], "EARLY_LAUNCH_CANDIDATE")

    def test_2015_january_driver_breakout_is_separated_as_late_reacceleration(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-01-15",
            technical_stage=None,
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 11.85,
                "evidence_group_count": 7, "verified_pit_event_count": 17,
            },
            mainwave_type_classification={
                "driver_candidates": [
                    "TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION", "ASSET_REPRICING",
                ],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 9.46, "ret60_pct": 40.84,
                "ma20": 41.0989, "ma60": 39.4585, "pos250_pct": 100.0,
                "close_vs_prior_60d_high_pct": 5.744,
                "close_vs_ma20_pct": 14.942,
            },
        )
        self.assertTrue(result["launch_point_candidate"])
        self.assertFalse(result["initial_launch_candidate"])
        self.assertTrue(result["reacceleration_candidate"])
        self.assertEqual(
            result["launch_timing_classification"],
            "LATE_STAGE_REACCELERATION_REVIEW",
        )
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_2015_january_16_remains_late_stage_after_position_percentile_dips(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2015-01-16",
            technical_stage=None,
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 11.85,
                "evidence_group_count": 7, "verified_pit_event_count": 17,
            },
            mainwave_type_classification={
                "driver_candidates": [
                    "TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION", "ASSET_REPRICING",
                ],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context={
                "ret20_pct": 11.1, "ret60_pct": 41.77,
                "ma20": 41.3446, "ma60": 39.7001, "pos250_pct": 92.54,
                "close_vs_prior_60d_high_pct": 4.2,
                "close_vs_ma20_pct": 12.0,
            },
        )
        self.assertTrue(result["launch_point_candidate"])
        self.assertFalse(result["initial_launch_candidate"])
        self.assertTrue(result["reacceleration_candidate"])
        self.assertEqual(
            result["launch_timing_classification"],
            "LATE_STAGE_REACCELERATION_REVIEW",
        )
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")



    def test_verified_driver_pullback_recovery_is_an_early_launch_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-06-23",
            technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2014-06-23",
                "tier": "多类证据共振观察",
                "evidence_score": 12.8,
                "evidence_group_count": 7,
                "verified_pit_event_count": 1,
                "verified_pit_events": [{"event_type": "mass_production_started", "first_public_date": "2014-06-16"}],
                "counter_evidence_count": 0,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH"],
            },
            technical_context={
                "ret20_pct": 7.67, "ret60_pct": 1.94,
                "ma20": 30.0, "ma60": 29.0, "pos250_pct": 66.1,
                "close_vs_prior_60d_high_pct": -8.677,
                "close_vs_ma20_pct": 2.1, "close_vs_ma60_pct": 4.2,
                "ma20_vs_prior_ma20_pct": 5.4,
                "drawdown_from_60d_high_pct": -8.677,
                "recent_to_prior_volatility_ratio": 0.82,
            },
        )
        self.assertTrue(result["candidate"])
        self.assertTrue(result["recovery_ignition_candidate"])
        self.assertTrue(result["launch_point_candidate"])
        self.assertEqual(result["launch_lifecycle_phase"], "IGNITION_CONFIRMED_PIT_STATE")
        self.assertTrue(result["initial_launch_candidate"])
        self.assertEqual(
            result["launch_point_candidate_status"],
            "DRIVER_BACKED_PULLBACK_RECOVERY_WITH_VERIFIED_CAUSAL_TYPE",
        )
        self.assertEqual(
            result["technical_confirmation_status"],
            "DRIVER_BACKED_PULLBACK_RECOVERY",
        )
        self.assertTrue(result["launch_point_confirmed"])
        self.assertEqual(result["launch_lifecycle_phase"], "IGNITION_CONFIRMED_PIT_STATE")
        self.assertEqual(result["launch_confirmation_status"], "IGNITION_CONFIRMED_PIT_STATE")
        self.assertEqual(result["trade_signal"], "NONE")

    def test_partial_asset_repricing_cannot_use_verified_recovery_route(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2024-06-03",
            technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.0,
                "evidence_group_count": 5, "verified_pit_event_count": 1,
                "verified_pit_events": [{"event_type": "mass_production_started", "first_public_date": "2014-06-16"}],
            },
            mainwave_type_classification={
                "driver_candidates": ["ASSET_REPRICING"],
                "qualified_types": [],
            },
            technical_context={
                "ret20_pct": 0.6, "ret60_pct": 7.02,
                "ma20": 100.0, "ma60": 99.0, "pos250_pct": 40.22,
                "close_vs_prior_60d_high_pct": -13.642,
                "close_vs_ma20_pct": 1.0, "close_vs_ma60_pct": 2.0,
                "ma20_vs_prior_ma20_pct": 1.0,
                "drawdown_from_60d_high_pct": -13.642,
                "recent_to_prior_volatility_ratio": 0.9,
            },
        )
        self.assertFalse(result["recovery_ignition_candidate"])
        self.assertFalse(result["launch_point_candidate"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_recovery_route_rejects_extended_price_and_high_position(self):
        base = {
            "ret20_pct": 7.67, "ret60_pct": 1.94,
            "ma20": 30.0, "ma60": 29.0, "pos250_pct": 66.1,
            "close_vs_prior_60d_high_pct": -8.677,
            "close_vs_ma20_pct": 2.1, "close_vs_ma60_pct": 4.2,
            "ma20_vs_prior_ma20_pct": 5.4,
            "drawdown_from_60d_high_pct": -8.677,
            "recent_to_prior_volatility_ratio": 0.82,
        }
        for context in [
            {**base, "ret20_pct": 18.0},
            {**base, "pos250_pct": 91.0},
        ]:
            result = evaluate_unified_mainwave_observation(
                asof_date="2014-06-23", technical_stage="WATCH",
                early_repricing_observation={
                    "tier": "多类证据共振观察", "evidence_score": 12.8,
                    "evidence_group_count": 7, "verified_pit_event_count": 1,
                "verified_pit_events": [{"event_type": "mass_production_started", "first_public_date": "2014-06-16"}],
                },
                mainwave_type_classification={
                    "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                    "qualified_types": ["TECHNICAL_BREAKTHROUGH"],
                },
                technical_context=context,
            )
            self.assertFalse(result["recovery_ignition_candidate"])
            self.assertFalse(result["launch_point_candidate"])

    def test_stale_persistent_milestone_plus_unrelated_fresh_event_cannot_create_recovery_ignition(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2017-03-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.5,
                "evidence_group_count": 7, "verified_pit_event_count": 2,
                "verified_pit_events": [
                    {"event_type": "mass_production_started", "first_public_date": "2015-03-26"},
                    {"event_type": "acquisition", "first_public_date": "2017-03-03"},
                ],
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "ASSET_REPRICING"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH"],
            },
            technical_context={
                "ret20_pct": 10.47, "ret60_pct": 3.41,
                "ma20": 68.0, "ma60": 65.0, "pos250_pct": 54.3,
                "close_vs_prior_60d_high_pct": -6.0,
                "close_vs_ma20_pct": 1.0, "close_vs_ma60_pct": 2.0,
                "ma20_vs_prior_ma20_pct": 1.0,
                "drawdown_from_60d_high_pct": -6.0,
                "recent_to_prior_volatility_ratio": 0.9,
            },
        )
        self.assertFalse(result["recovery_ignition_candidate"])
        self.assertFalse(result["launch_point_candidate"])
        self.assertEqual(result["driver_fresh_event_count_90d"], 1)
        self.assertEqual(result["driver_fresh_qualified_event_count_90d"], 0)
        self.assertEqual(result["trade_signal"], "NONE")

    def test_old_session_valid_but_calendar_stale_milestones_cannot_refresh_ignition(self):
        # These operating milestones have exceeded their own lifecycle limits;
        # unlike a still-current milestone at 150 sessions, they cannot refresh.
        stale_events = [
            {"event_type": "product_reliability_qualified", "first_public_date": "2014-04-18", "age_sessions": 600},
            {"event_type": "mass_production_started", "first_public_date": "2015-03-26", "age_sessions": 300},
            {"event_type": "acquisition", "first_public_date": "2016-01-01", "age_sessions": 300},
        ]
        base = {
            "tier": "多类证据共振观察", "evidence_score": 11.0,
            "evidence_group_count": 9, "verified_pit_event_count": 3,
            "verified_pit_disclosure_date_count": 2,
            "verified_pit_events": stale_events,
        }
        context = {
            "ret20_pct": 4.86, "ret60_pct": 10.39,
            "ma20": 71.9177, "ma60": 66.9643, "pos250_pct": 42.05,
            "close_vs_prior_60d_high_pct": -5.8,
            "close_vs_ma20_pct": 2.068, "close_vs_ma60_pct": 9.617,
            "ma20_vs_prior_ma20_pct": 11.856,
            "drawdown_from_60d_high_pct": -5.803,
            "recent_to_prior_volatility_ratio": 0.944,
        }
        recovery = evaluate_unified_mainwave_observation(
            asof_date="2016-10-20", technical_stage="WATCH",
            early_repricing_observation=base,
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION"],
            },
            technical_context=context,
        )
        self.assertEqual(recovery["driver_fresh_event_count_type_aware"], 0)
        self.assertEqual(recovery["driver_fresh_qualified_event_count_type_aware"], 0)
        self.assertFalse(recovery["recovery_ignition_candidate"])
        self.assertFalse(recovery["launch_point_candidate"])
        self.assertEqual(recovery["trade_signal"], "NONE")

        early = evaluate_unified_mainwave_observation(
            asof_date="2016-09-22", technical_stage="WATCH",
            early_repricing_observation=base,
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH", "EARNINGS_ACCELERATION", "ASSET_REPRICING"],
                "qualified_types": [],
            },
            technical_context={
                **context, "ret20_pct": 11.35, "ret60_pct": -4.94,
                "pos250_pct": 37.98, "close_vs_ma20_pct": 7.1,
                "close_vs_ma60_pct": 5.916, "ma20_vs_prior_ma20_pct": 2.396,
                "drawdown_from_60d_high_pct": -7.344,
                "recent_to_prior_volatility_ratio": 0.6897,
            },
        )
        self.assertEqual(early["driver_fresh_candidate_event_count_type_aware"], 0)
        self.assertFalse(early["early_transition_candidate"])
        self.assertFalse(early["launch_point_candidate"])
        self.assertEqual(early["trade_signal"], "NONE")


    def test_counter_evidence_keeps_recovery_candidate_visible_but_requires_review(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-06-23", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 13.25,
                "evidence_group_count": 10, "verified_pit_event_count": 9,
                "verified_pit_events": [{"event_type": "mass_production_started", "first_public_date": "2014-06-16"}],
                "counter_evidence_count": 3,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH"],
            },
            technical_context={
                "ret20_pct": 7.67, "ret60_pct": 1.94,
                "ma20": 30.0, "ma60": 29.0, "pos250_pct": 66.1,
                "close_vs_prior_60d_high_pct": -8.677,
                "close_vs_ma20_pct": 1.093, "close_vs_ma60_pct": 3.925,
                "ma20_vs_prior_ma20_pct": 8.436,
                "drawdown_from_60d_high_pct": -8.677,
                "recent_to_prior_volatility_ratio": 0.9441,
            },
        )
        self.assertTrue(result["recovery_ignition_candidate"])
        self.assertTrue(result["launch_point_candidate"])
        self.assertTrue(result["risk_review_required"])
        self.assertEqual(result["counter_evidence_count"], 3)
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")


    def test_2014_may28_partial_driver_reclaim_surfaces_early_transition_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-05-28",
            technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2014-05-28",
                "tier": "多类证据共振观察",
                "evidence_score": 10.95,
                "evidence_group_count": 8,
                "verified_pit_event_count": 8,
                "verified_pit_disclosure_date_count": 2,
                "verified_pit_events": [
                    {"event_type": "mass_production_started", "first_public_date": "2014-04-18"},
                    {"event_type": "product_reliability_qualified", "first_public_date": "2014-04-18"},
                ],
                "counter_evidence_count": 2,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": [],
            },
            technical_context={
                "ret20_pct": 12.31, "ret60_pct": -3.94,
                "ma20": 27.8251, "ma60": 29.3817, "pos250_pct": 63.64,
                "close_vs_prior_60d_high_pct": -11.702,
                "close_vs_ma20_pct": 7.687, "close_vs_ma60_pct": 1.982,
                "ma20_vs_prior_ma20_pct": -6.519,
                "drawdown_from_60d_high_pct": -11.702,
                "recent_to_prior_volatility_ratio": 0.8039,
            },
        )
        self.assertTrue(result["early_transition_candidate"])
        self.assertTrue(result["launch_point_candidate"])
        self.assertEqual(result["launch_point_candidate_status"], "PARTIAL_PIT_DRIVER_EARLY_TREND_RECLAIM")
        self.assertEqual(result["launch_lifecycle_phase"], "INITIAL_IGNITION_EARLY_TRANSITION_CANDIDATE")
        self.assertEqual(result["driver_fresh_candidate_event_count_90d"], 2)
        self.assertEqual(result["driver_fresh_qualified_event_count_90d"], 0)
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_2014_may13_downtrend_does_not_surface_early_transition_candidate(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2014-05-13",
            technical_stage="WATCH",
            early_repricing_observation={
                "asof_date": "2014-05-13",
                "tier": "多类证据共振观察",
                "evidence_score": 10.95,
                "evidence_group_count": 8,
                "verified_pit_event_count": 11,
                "verified_pit_events": [
                    {"event_type": "mass_production_started", "first_public_date": "2014-04-18"},
                    {"event_type": "product_reliability_qualified", "first_public_date": "2014-04-18"},
                ],
                "counter_evidence_count": 2,
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": [],
            },
            technical_context={
                "ret20_pct": 0.88, "ret60_pct": -5.51,
                "ma20": 29.3215, "ma60": 30.3757, "pos250_pct": 65.06,
                "close_vs_prior_60d_high_pct": -19.561,
                "close_vs_ma20_pct": -0.763, "close_vs_ma60_pct": -4.207,
                "ma20_vs_prior_ma20_pct": -1.066,
                "drawdown_from_60d_high_pct": -19.561,
                "recent_to_prior_volatility_ratio": 0.8487,
            },
        )
        self.assertFalse(result["early_transition_candidate"])
        self.assertFalse(result["launch_point_candidate"])
        self.assertEqual(result["trade_signal"], "NONE")


    def test_old_lifecycle_milestone_is_retained_but_not_fresh_for_ignition(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2017-03-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.5,
                "evidence_group_count": 5, "verified_pit_event_count": 1,
                "verified_pit_events": [{
                    "event_type": "mass_production_started",
                    "first_public_date": "2016-09-01",
                    "age_sessions": 150,
                }],
            },
            mainwave_type_classification={
                "driver_candidates": ["TECHNICAL_BREAKTHROUGH"],
                "qualified_types": ["TECHNICAL_BREAKTHROUGH"],
            },
        )
        self.assertEqual(result["driver_persistent_event_count"], 1)
        self.assertEqual(result["driver_fresh_event_count_type_aware"], 0)
        self.assertEqual(result["driver_fresh_qualified_event_count_type_aware"], 0)
        self.assertFalse(result["launch_point_confirmed"])
        self.assertEqual(result["trade_signal"], "NONE")

    def test_expired_one_off_event_is_not_refreshed_by_session_metadata(self):
        result = evaluate_unified_mainwave_observation(
            asof_date="2017-03-10", technical_stage="WATCH",
            early_repricing_observation={
                "tier": "多类证据共振观察", "evidence_score": 6.5,
                "evidence_group_count": 5, "verified_pit_event_count": 1,
                "verified_pit_events": [{
                    "event_type": "acquisition",
                    "first_public_date": "2016-01-01",
                    "age_sessions": 300,
                }],
            },
            mainwave_type_classification={
                "driver_candidates": ["ASSET_REPRICING"],
                "qualified_types": [],
            },
        )
        self.assertEqual(result["driver_fresh_event_count_type_aware"], 0)
        self.assertTrue(result["driver_evidence_stale"])
        self.assertEqual(result["trade_signal"], "NONE")

if __name__ == "__main__":
    unittest.main()
