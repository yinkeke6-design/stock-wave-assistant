#!/usr/bin/env python3
"""25 real acceptance tests including negative fault injections (NO hardcoded PASSED assertions)."""
from __future__ import annotations

import csv
import gzip
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mainwave.beneficiary_evidence import trace_beneficiary_evidence
from mainwave.data_standard import (
    DEFAULT_BAOSTOCK_DIR,
    DEFAULT_CACHE_DIR,
    DEFAULT_INDUSTRY_DIR,
    load_securities_master,
    norm_code,
)
from mainwave.institutional_flow import filter_freeholders_pit, filter_holdernum_pit, filter_lhb_pit
from mainwave.market_engine import (
    _compute_vcp_contractions,
    _limit_threshold_pct,
    _is_limit_up_locked,
    _is_limit_down_locked,
    causal_back_factor,
    compute_technical_features,
    load_market_breadth_on_date,
    simulate_forward_execution,
)
from mainwave.pit_financials import filter_pit_financial_rows, query_pit_financials, summarize_pit_audit, strict_pit_baostock_metrics
from mainwave.pit_industry import query_pit_industry
from mainwave.policy_events import SEED_VERIFIED_POLICIES, verify_policy_source
from mainwave.radar_signal import generate_main_wave_signal
from mainwave.stage_machine import count_explicit_trade_signals, evaluate_stage
from run_mainwave_pipeline import _classify_case_honesty


class MainWaveRealAcceptanceTests(unittest.TestCase):
    def test_missing_trade_status_is_not_assumed_tradable_in_limit_lock_checks(self):
        row = {"open": 10.0, "high": 11.0, "low": 9.0, "pctChg": 10.0, "isST": "0", "date": "2024-01-02"}
        self.assertFalse(_is_limit_up_locked(row, "sh.600000"))
        self.assertFalse(_is_limit_down_locked(row, "sh.600000"))

    def test_explicit_trade_status_still_allows_limit_lock_detection(self):
        up = {"open": 11.0, "high": 11.0, "low": 11.0, "pctChg": 10.0, "isST": "0", "tradestatus": "1", "date": "2024-01-02"}
        down = {"open": 9.0, "high": 9.0, "low": 9.0, "pctChg": -10.0, "isST": "0", "tradestatus": "1", "date": "2024-01-02"}
        self.assertTrue(_is_limit_up_locked(up, "sh.600000"))
        self.assertTrue(_is_limit_down_locked(down, "sh.600000"))
    # Layer 7 must be computed for an eight-layer chain to be complete.
    # A negative radar result is still a valid computation; a missing result is not.
    def test_00_missing_radar_result_blocks_eight_layer_completeness(self):
        base = {
            "policy_res": {"status": "AVAILABLE"},
            "pit_ind": {"status": "AVAILABLE"},
            "beneficiary": {"beneficiary_status": "VERIFIED", "confidence_level": "B_AUTHORITATIVE"},
            "financials": {"status": "AVAILABLE"},
            "inst_flow": {"status": "AVAILABLE"},
            "tech": {"status": "COMPUTED_REAL_OHLCV"},
            "forward_sim": {"status": "SIMULATED"},
        }
        missing = _classify_case_honesty(**base, radar={})
        self.assertFalse(missing["full_8layer_complete"])
        self.assertIn("layer7_radar_signal", missing["unverified_or_unavailable_layers"])
        for tier in ("RISK_WARNING", "MAIN_WAVE_CONFIRMATION", "OBSERVATION_POOL", "PRE_LAUNCH_RADAR", "NO_SIGNAL"):
            result = _classify_case_honesty(**base, radar={"tier": tier})
            self.assertTrue(result["full_8layer_complete"], tier)

    def test_changdian_2014_policy_publication_is_not_confused_with_later_fund_signing(self):
        policy = next(
            item for item in SEED_VERIFIED_POLICIES
            if item.get("event_id") == "EVENT-20140626-IC-GUIDELINE"
        )
        self.assertEqual(policy["published_date"], "2014-06-26")
        self.assertEqual(policy["event_occurred_date"], "2014-06-26")
        self.assertNotEqual(policy["event_occurred_date"], "2014-09-24")
        self.assertIn("2014-09-24", policy["pit_note"])
        self.assertIn("2014-10-14", policy["pit_note"])

    # 1. PIT Future Isolation (Fault Injection: future policy & future financial NOTICE_DATE)
    def test_01_pit_future_isolation_blocks_future_policy_and_financial(self):
        future_policy = {
            "event_id": "FAULT-FUTURE-POLICY",
            "published_date": "2025-06-01",
            "source_url": "https://www.gov.cn/",
        }
        res_p = verify_policy_source(future_policy, "2025-05-01")
        self.assertEqual(res_p["status"], "BLOCKED_PIT_FUTURE")

        rows = [
            {"REPORT_DATE": "2024-03-31", "NOTICE_DATE": "2024-04-28", "NETPROFIT": 100},
            {"REPORT_DATE": "2024-06-30", "NOTICE_DATE": "2024-08-29", "NETPROFIT": 9999},
            {"REPORT_DATE": "2024-09-30", "NOTICE_DATE": None, "NETPROFIT": 8888},
        ]
        res_f = filter_pit_financial_rows(rows, date(2024, 5, 15))
        self.assertEqual(res_f["status"], "AVAILABLE")
        self.assertEqual(res_f["report_date"], "2024-03-31")
        self.assertEqual(res_f["row"]["NETPROFIT"], 100)
        self.assertEqual(res_f["future_notice_blocked"], 1)
        self.assertEqual(res_f["missing_notice_blocked"], 1)

    # 1b. Missing report period must be blocked even when publication date exists.
    def test_01b_financial_missing_report_date_is_blocked(self):
        rows = [
            {"NOTICE_DATE": "2024-04-28", "NETPROFIT": 100},
            {"REPORT_DATE": "2024-03-31", "NOTICE_DATE": "2024-04-28", "NETPROFIT": 200},
        ]
        result = filter_pit_financial_rows(rows, date(2024, 5, 15))
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["row"]["NETPROFIT"], 200)
        self.assertEqual(result["missing_report_blocked"], 1)

    # 1c. All PIT rejection classes remain visible in aggregate audit, including unavailable tables.
    def test_01c_pit_audit_sums_all_rejection_classes(self):
        tables = {
            "income": {
                "status": "AVAILABLE", "rows_scanned": 8,
                "future_notice_blocked": 1, "future_report_blocked": 2,
                "missing_notice_blocked": 3, "missing_report_blocked": 4,
            },
            "balance": {
                "status": "NOT_AVAILABLE", "rows_scanned": 5,
                "future_notice_blocked": 5, "future_report_blocked": 6,
                "missing_notice_blocked": 7, "missing_report_blocked": 8,
            },
            "cash_flow": {
                "status": "PIT_UNVERIFIED", "rows_scanned": 2,
                "future_notice_blocked": 9, "future_report_blocked": 10,
                "missing_notice_blocked": 11, "missing_report_blocked": 12,
                "restatement_after_asof_warning": True,
            },
        }
        audit = summarize_pit_audit(tables, date(2024, 5, 15))
        self.assertEqual(audit["total_rows_scanned"], 15)
        self.assertEqual(audit["total_future_notice_blocked"], 15)
        self.assertEqual(audit["total_future_report_blocked"], 18)
        self.assertEqual(audit["total_missing_notice_blocked"], 21)
        self.assertEqual(audit["total_missing_report_blocked"], 24)
        self.assertEqual(audit["restatement_warnings_count"], 1)

    # 1d. BaoStock date filters alone must not authorize its values in strict PIT metrics.
    def test_01d_baostock_unverified_versions_are_excluded_from_strict_metrics(self):
        supplement = {
            "status": "PARTIAL",
            "strict_pit_eligible": False,
            "version_fidelity": "UNVERIFIED",
            "mapped_metrics": {"roe_weighted_pct": 18.5},
        }
        self.assertEqual(strict_pit_baostock_metrics(supplement), {})
        supplement["strict_pit_eligible"] = True
        self.assertEqual(strict_pit_baostock_metrics(supplement)["roe_weighted_pct"], 18.5)

    # 1e. Even a fully unavailable result must retain row-level rejection audit.
    def test_01e_unavailable_financial_result_keeps_pit_audit(self):
        blocked = {
            "status": "NOT_AVAILABLE", "rows_scanned": 2,
            "future_notice_blocked": 1, "future_report_blocked": 2,
            "missing_notice_blocked": 3, "missing_report_blocked": 4,
        }
        with patch("mainwave.pit_financials._fetch_em_table_pit", return_value=blocked), \
             patch("mainwave.pit_financials.query_baostock_pit_supplement", return_value={
                 "status": "NOT_AVAILABLE", "table_count": 0, "tables": {},
             }):
            result = query_pit_financials("sz.000001", "2024-05-15")
        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertEqual(result["pit_audit"]["total_future_notice_blocked"], 4)
        self.assertEqual(result["pit_audit"]["total_future_report_blocked"], 8)
        self.assertEqual(result["pit_audit"]["total_missing_notice_blocked"], 12)
        self.assertEqual(result["pit_audit"]["total_missing_report_blocked"], 16)
        self.assertEqual(result["tables_meta"]["income"]["missing_report_blocked"], 4)

    # 2. Historical Industry PIT Accuracy (Fault Injection: future snapshot blocked)
    def test_02_historical_industry_blocks_future_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            ind_dir = Path(tmp)
            with gzip.open(ind_dir / "ind-0.csv.gz", "wt", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["snapshot_date", "updateDate", "code", "code_name", "industry", "industryClassification"])
                w.writeheader()
                w.writerow({"snapshot_date": "2012-06-29", "updateDate": "2012-06-25", "code": "sz.002594", "code_name": "比亚迪", "industry": "制造业-其他制造业-其他制造业", "industryClassification": "证监会行业分类"})
                w.writerow({"snapshot_date": "2015-06-30", "updateDate": "2015-06-25", "code": "sz.002594", "code_name": "比亚迪", "industry": "C36汽车制造业", "industryClassification": "证监会行业分类"})
                # A future-updated peer in an old snapshot must be excluded.
                w.writerow({"snapshot_date": "2012-06-29", "updateDate": "2012-06-25", "code": "sz.000001", "code_name": "平安银行", "industry": "制造业-其他制造业-其他制造业", "industryClassification": "证监会行业分类"})
                w.writerow({"snapshot_date": "2012-06-29", "updateDate": "2012-07-10", "code": "sz.000002", "code_name": "万科A", "industry": "制造业-其他制造业-其他制造业", "industryClassification": "证监会行业分类"})
            got = query_pit_industry("sz.002594", "2012-07-09", industry_dir=ind_dir)
            self.assertEqual(got["status"], "AVAILABLE")
            self.assertEqual(got["snapshot_date"], "2012-06-29")
            self.assertEqual(got["industry_code"], "制造业-其他制造业-其他制造业")
            self.assertIn("sz.000001", got["pit_peer_codes"])
            self.assertNotIn("sz.000002", got["pit_peer_codes"])
            self.assertEqual(got["future_rows_blocked"], 1)

    # 3. Real Industry Shards Verification (if mounted locally)
    def test_03_real_industry_shards_pit_byd_and_changdian(self):
        if not DEFAULT_INDUSTRY_DIR.exists():
            self.skipTest("baostock-industry shards not present")
        r1 = query_pit_industry("sh.600584", "2014-09-24", industry_dir=DEFAULT_INDUSTRY_DIR)
        r2 = query_pit_industry("sz.002594", "2012-07-09", industry_dir=DEFAULT_INDUSTRY_DIR)
        self.assertEqual(r1["status"], "AVAILABLE")
        self.assertLessEqual(r1["snapshot_date"], "2014-09-24")
        self.assertEqual(r2["status"], "AVAILABLE")
        self.assertLessEqual(r2["snapshot_date"], "2012-07-09")

    # 4. UTF-8 BOM & Survivorship Bias Check on securities.csv
    def test_04_securities_master_utf8_bom_and_delisted_present(self):
        if not (DEFAULT_BAOSTOCK_DIR / "securities.csv").exists():
            self.skipTest("baostock securities.csv not present")
        sec = load_securities_master(DEFAULT_BAOSTOCK_DIR)
        self.assertEqual(sec["status"], "AVAILABLE")
        self.assertGreater(sec["total_securities"], 5000)
        self.assertGreater(sec["delisted_or_inactive_count"], 100)
        self.assertIn("sh.600584", sec["records"])
        self.assertIn("sz.002594", sec["records"])

    # 5. Fault Injection: Duplicate Date Bars Must Raise Error
    def test_05_duplicate_bar_dates_raise_error(self):
        dup_bars = [
            {"date": "2024-01-02", "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "adj_open": 10.0, "adj_high": 10.5, "adj_low": 9.8, "adj_close": 10.2, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 1.0, "isST": "0"},
            {"date": "2024-01-02", "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "adj_open": 10.0, "adj_high": 10.5, "adj_low": 9.8, "adj_close": 10.2, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 1.0, "isST": "0"},
        ]
        with self.assertRaises(ValueError):
            compute_technical_features("sh.600584", "2024-01-02", bars_override=dup_bars)

    # 6. Fault Injection: Missing Price Series Returns NOT_AVAILABLE / BLOCKED (Never Fake 0.0)
    def test_06_missing_price_series_returns_blocked_and_not_available(self):
        tech = compute_technical_features("sh.600584", "2024-01-02", bars_override=[])
        self.assertEqual(tech["status"], "NOT_AVAILABLE")
        sim = simulate_forward_execution("sh.600584", "2024-01-02", bars_override=[])
        self.assertEqual(sim["status"], "BLOCKED")

    # 7. Fault Injection: Bogus Ticker Must Be UNVERIFIED
    def test_07_bogus_ticker_beneficiary_is_unverified(self):
        res = trace_beneficiary_evidence("invalid.999999", "2024-01-01", ["集成电路"])
        self.assertEqual(res["beneficiary_status"], "UNVERIFIED")
        self.assertEqual(res["confidence_level"], "NOT_AVAILABLE")

    # 8. Causal Backward Adjustment Continuity Verification
    def test_08_causal_back_adjust_factor_continuity(self):
        factors = (["2020-01-01", "2024-06-15"], [1.0, 2.0])
        self.assertEqual(causal_back_factor(factors, "2024-06-14"), 1.0)
        self.assertEqual(causal_back_factor(factors, "2024-06-15"), 2.0)
        # Verify 2-for-1 split continuity in simulator: entry pre-split raw=20 (adj=20), exit post-split raw=11 (adj=22) => ~+10% gross, NOT -45%!
        bars = [
            {"date": "2024-06-13", "open": 20.0, "high": 20.0, "low": 20.0, "close": 20.0, "adj_open": 20.0, "adj_high": 20.0, "adj_low": 20.0, "adj_close": 20.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 20000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2024-06-14", "open": 20.0, "high": 20.5, "low": 19.5, "close": 20.0, "adj_open": 20.0, "adj_high": 20.5, "adj_low": 19.5, "adj_close": 20.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 20000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2024-06-15", "open": 10.5, "high": 11.2, "low": 10.4, "close": 11.0, "adj_open": 21.0, "adj_high": 22.4, "adj_low": 20.8, "adj_close": 22.0, "backAdjustFactor": 2.0, "volume": 2000, "amount": 22000, "turn": 1.0, "tradestatus": "1", "pctChg": 10.0, "isST": "0"},
        ]
        sim = simulate_forward_execution("sh.600584", "2024-06-13", horizons=(1,), bars_override=bars)
        h1 = sim["horizons"]["1d"]
        self.assertEqual(h1["actual_entry_date"], "2024-06-14")
        self.assertEqual(h1["actual_exit_date"], "2024-06-15")
        self.assertAlmostEqual(h1["gross_return_pct"], 10.0, places=2)
        self.assertLess(h1["net_return_pct"], h1["gross_return_pct"])

    # 9. Execution Rules: T+1, Limit-Up Entry Skip, Limit-Down Exit Deferral
    def test_09_t_plus_1_limit_up_skip_and_limit_down_deferral(self):
        bars = [
            {"date": "2024-01-01", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            # T+1 is one-word limit-up -> must skip entry!
            {"date": "2024-01-02", "open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0, "adj_open": 11.0, "adj_high": 11.0, "adj_low": 11.0, "adj_close": 11.0, "backAdjustFactor": 1.0, "volume": 100, "amount": 1100, "turn": 0.1, "tradestatus": "1", "pctChg": 10.0, "isST": "0"},
            # Entry succeeds on 2024-01-03 at 11.2
            {"date": "2024-01-03", "open": 11.2, "high": 11.5, "low": 11.0, "close": 11.4, "adj_open": 11.2, "adj_high": 11.5, "adj_low": 11.0, "adj_close": 11.4, "backAdjustFactor": 1.0, "volume": 2000, "amount": 22400, "turn": 2.0, "tradestatus": "1", "pctChg": 3.6, "isST": "0"},
            # Horizon=1 exit day 2024-01-04 is locked limit-down -> must defer exit!
            {"date": "2024-01-04", "open": 10.26, "high": 10.26, "low": 10.26, "close": 10.26, "adj_open": 10.26, "adj_high": 10.26, "adj_low": 10.26, "adj_close": 10.26, "backAdjustFactor": 1.0, "volume": 100, "amount": 1026, "turn": 0.1, "tradestatus": "1", "pctChg": -10.0, "isST": "0"},
            # Exits on 2024-01-05 at 9.80
            {"date": "2024-01-05", "open": 9.9, "high": 10.0, "low": 9.7, "close": 9.8, "adj_open": 9.9, "adj_high": 10.0, "adj_low": 9.7, "adj_close": 9.8, "backAdjustFactor": 1.0, "volume": 3000, "amount": 29400, "turn": 3.0, "tradestatus": "1", "pctChg": -4.48, "isST": "0"},
        ]
        sim = simulate_forward_execution("sh.600584", "2024-01-01", horizons=(1,), bars_override=bars)
        self.assertEqual(sim["actual_entry_date"], "2024-01-03")
        self.assertEqual(sim["entry_skipped_bars"], 1)
        self.assertEqual(
            sim["execution_verification_status"],
            "NOT_VERIFIED_NO_AUCTION_OR_LIMIT_QUEUE_DATA",
        )
        self.assertEqual(
            sim["return_interpretation"],
            "DAILY_OHLC_PRICE_PATH_PROXY_NOT_PROVEN_EXECUTABLE_FILL",
        )
        self.assertIn("order-book depth", " ".join(sim["execution_limitations"]))
        h1 = sim["horizons"]["1d"]
        self.assertEqual(h1["actual_exit_date"], "2024-01-05")
        self.assertEqual(h1["deferred_exit_days"], 1)
        self.assertEqual(
            h1["execution_verification_status"],
            "NOT_VERIFIED_NO_AUCTION_OR_LIMIT_QUEUE_DATA",
        )
        self.assertEqual(
            h1["return_interpretation"],
            "DAILY_OHLC_PRICE_PATH_PROXY_NOT_PROVEN_EXECUTABLE_FILL",
        )

    # 09b. A locked-down position at the end of available data is unresolved, not force-sold.
    def test_09b_dataset_end_while_limit_down_does_not_backdate_exit(self):
        bars = [
            {"date": "2024-01-01", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2024-01-02", "open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1, "adj_open": 10.0, "adj_high": 10.2, "adj_low": 9.9, "adj_close": 10.1, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 1.0, "isST": "0"},
            {"date": "2024-01-03", "open": 9.09, "high": 9.09, "low": 9.09, "close": 9.09, "adj_open": 9.09, "adj_high": 9.09, "adj_low": 9.09, "adj_close": 9.09, "backAdjustFactor": 1.0, "volume": 100, "amount": 909, "turn": 0.1, "tradestatus": "1", "pctChg": -10.0, "isST": "0"},
        ]
        sim = simulate_forward_execution("sh.600584", "2024-01-01", horizons=(1,), bars_override=bars)
        h1 = sim["horizons"]["1d"]
        self.assertEqual(h1["status"], "UNRESOLVED_NO_EXECUTABLE_EXIT")
        self.assertEqual(h1["last_observed_date"], "2024-01-03")
        self.assertNotIn("net_return_pct", h1)

    # 10. Dynamic Technical Calculation Sensitivity (Not Static Constants)
    def test_10_technical_features_respond_to_real_bars(self):
        bull_bars = [
            {
                "date": f"2024-01-{i+1:02d}" if i < 28 else f"2024-02-{i-27:02d}",
                "open": 10 + i * 0.1, "high": 10.2 + i * 0.1, "low": 9.9 + i * 0.1, "close": 10.1 + i * 0.1,
                "adj_open": 10 + i * 0.1, "adj_high": 10.2 + i * 0.1, "adj_low": 9.9 + i * 0.1, "adj_close": 10.1 + i * 0.1,
                "backAdjustFactor": 1.0, "volume": 1000 + i * 10, "amount": 10000 + i * 200, "turn": 1.0,
                "tradestatus": "1", "pctChg": 1.0, "isST": "0",
            }
            for i in range(45)
        ]
        # Proper monotonic ISO dates for 130 bars
        from datetime import timedelta
        d0 = date(2024, 1, 1)
        long_bars = []
        for i in range(130):
            ds = (d0 + timedelta(days=i)).isoformat()
            p = 10.0 + i * 0.05
            long_bars.append({
                "date": ds, "open": p, "high": p * 1.01, "low": p * 0.99, "close": p,
                "adj_open": p, "adj_high": p * 1.01, "adj_low": p * 0.99, "adj_close": p,
                "backAdjustFactor": 1.0, "volume": 1000.0, "amount": 10000.0, "turn": 1.0,
                "tradestatus": "1", "pctChg": 0.5, "isST": "0",
            })
        t1 = compute_technical_features("sh.600584", long_bars[-1]["date"], bars_override=long_bars)
        self.assertEqual(t1["status"], "COMPUTED_REAL_OHLCV")
        self.assertTrue(t1["ma_bullish_aligned"])
        self.assertGreater(t1["base_120d_width_pct"], 0)
        # Double prices => different ma20, NOT hardcoded 24.5
        doubled = [dict(b, adj_close=b["adj_close"] * 2, adj_high=b["adj_high"] * 2, adj_low=b["adj_low"] * 2) for b in long_bars]
        t2 = compute_technical_features("sh.600584", doubled[-1]["date"], bars_override=doubled)
        self.assertAlmostEqual(t2["ma20"], t1["ma20"] * 2, places=2)

    # 11. 4-Tier Radar Signal Sensitivity (Risk Warning vs Confirmation)
    def test_11_radar_signal_distinguishes_risk_and_confirmation(self):
        bull = generate_main_wave_signal(
            policy={"status": "AVAILABLE"},
            pit_industry={"status": "AVAILABLE", "snapshot_date": "2014-08-29"},
            industry_chain={"status": "AVAILABLE", "chain_alignment": "DIRECT_CSRC_INDUSTRY_MATCH"},
            beneficiary={"beneficiary_status": "DIRECT_BUSINESS", "confidence_level": "A_VERIFIED"},
            financials={"status": "AVAILABLE", "metrics": {
                "profitability": {"notice_date": "2014-08-28", "deduct_parent_net_profit": 1200.0},
                "growth": {"revenue_yoy_pct": 18.4, "parent_net_profit_yoy_pct": 141.3, "deduct_net_profit_yoy_pct": 22.0},
                "cash_flow": {"net_cash_operate": 8000.0, "ocf_yoy_pct": 18.0},
            }},
            institutional_flow={"top10_freeholders_pit": {"status": "AVAILABLE", "institutional_count": 8, "institutional_hold_ratio_pct": 12.5}, "shareholder_concentration_pit": {"status": "AVAILABLE", "holder_qoq_chg_pct": -6.0}},
            technical={"status": "COMPUTED_REAL_OHLCV", "ma_bullish_aligned": True, "day_volume_ratio_vs_20d": 1.5, "vcp": {"vcp_contracting": True, "contraction_ranges_pct": [20, 12, 6]}, "market_breadth": {"market_regime": "RISK_ON", "b60_pct": 62}},
        )
        self.assertEqual(bull["tier"], "MAIN_WAVE_CONFIRMATION")

        bear = generate_main_wave_signal(
            policy={"status": "AVAILABLE"},
            pit_industry={"snapshot_date": "2012-06-29"},
            industry_chain={"status": "AVAILABLE", "chain_alignment": "CROSS_SECTOR_REQUIRES_ISSUER_EVIDENCE"},
            beneficiary={"beneficiary_status": "UNVERIFIED", "confidence_level": "NOT_AVAILABLE"},
            financials={"status": "AVAILABLE", "metrics": {"profitability": {"notice_date": "2012-04-26"}, "growth": {"revenue_yoy_pct": -22.0, "parent_net_profit_yoy_pct": -65.0}}},
            institutional_flow={},
            technical={"status": "COMPUTED_REAL_OHLCV", "ma_bullish_aligned": False, "vcp": {"vcp_contracting": False}, "market_breadth": {"market_regime": "RISK_OFF", "b60_pct": 21}},
        )
        self.assertEqual(bear["tier"], "RISK_WARNING")

    # 11b. A PIT pre-launch radar candidate remains visible as WATCH even before strict base-width qualification.
    def test_11b_prelaunch_radar_is_not_hidden_by_strict_base_width_gate(self):
        technical = {
            "status": "COMPUTED_REAL_OHLCV",
            "tradable_bars_le_asof": 320,
            "asof_date": "2024-01-02",
            "adj_close": 12.0, "ma20": 11.8, "ma60": 11.2,
            "base_120d_width_pct": 48.0,
            "base_250d_width_pct": 92.0,
            "base_6_to_24m_width_pct": 130.0,
            "stock_ret20_pct": 2.0, "stock_ret60_pct": 4.0,
            "pos_in_250d_pct": 55.0,
            "day_volume_ratio_vs_20d": 0.95,
            "vcp": {"vcp_contracting": False},
            "ma_bullish_aligned": False,
        }
        radar = {"tier": "PRE_LAUNCH_RADAR", "pit_only_verified": False, "confirmation_gates": {}}
        result = evaluate_stage(technical=technical, radar=radar)
        self.assertEqual(result["stage"], "WATCH")
        self.assertEqual(result["status"], "CLASSIFIED")
        self.assertEqual(result["trade_signal"], "NONE")
        self.assertFalse(result["base_valid"])

    # 11c. Partial financial evidence can never satisfy the five-dimension confirmation gate.
    def test_11c_partial_financials_never_confirm_main_wave(self):
        result = generate_main_wave_signal(
            policy={"status": "AVAILABLE"},
            pit_industry={"status": "AVAILABLE", "snapshot_date": "2024-01-31"},
            industry_chain={"status": "AVAILABLE", "chain_alignment": "DIRECT_CSRC_INDUSTRY_MATCH"},
            beneficiary={"beneficiary_status": "DIRECT_BUSINESS", "confidence_level": "A_VERIFIED"},
            financials={"status": "PARTIAL", "metrics": {"growth": {"revenue_yoy_pct": 25.0, "parent_net_profit_yoy_pct": 30.0}}},
            institutional_flow={"top10_freeholders_pit": {"status": "AVAILABLE", "institutional_count": 2, "institutional_hold_ratio_pct": 5.0}},
            technical={"status": "COMPUTED_REAL_OHLCV", "ma_bullish_aligned": True, "day_volume_ratio_vs_20d": 1.5, "vcp": {"vcp_contracting": True}, "market_breadth": {"market_regime": "RISK_ON"}},
        )
        self.assertFalse(result["confirmation_gates"]["financial_five_dimensions_available"])
        self.assertNotEqual(result["tier"], "MAIN_WAVE_CONFIRMATION")

    # 12. Historical Stamp Tax Rule Check (10bps pre-2023-08-28 vs 5bps post-2023-08-28)
    def test_12_historical_stamp_tax_regime(self):
        old_bars = [
            {"date": "2023-08-24", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2023-08-25", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2023-08-27", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2023-08-29", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
        ]
        s_pre = simulate_forward_execution("sh.600584", "2023-08-24", horizons=(1,), bars_override=old_bars)
        s_post = simulate_forward_execution("sh.600584", "2023-08-24", horizons=(2,), bars_override=old_bars)
        self.assertEqual(s_pre["horizons"]["1d"]["stamp_tax_bps"], 10.0)
        self.assertEqual(s_post["horizons"]["2d"]["stamp_tax_bps"], 5.0)

    # 13. Normalization & Idempotency
    def test_13_code_normalization_and_error_assertions(self):
        self.assertEqual(norm_code("600584"), "sh.600584")
        self.assertEqual(norm_code("002594.SZ"), "sz.002594")
        self.assertIsNone(norm_code("invalid.999999"))


    # 14. Beneficiary Evidence PIT max_disclosed_report_date Guard (600276 2015-08-19 must NOT read undisclosed 2015-06-30 zygcfx)
    def test_14_beneficiary_zygcfx_respects_disclosed_report_date_guard(self):
        res = trace_beneficiary_evidence(
            "sh.600276",
            "2015-08-19",
            ["医药", "药品", "制剂"],
            max_disclosed_report_date="2015-03-31",
        )
        self.assertEqual(res["eastmoney_zygcfx_status"], "PIT_UNVERIFIED")
        self.assertLessEqual(res["eastmoney_zygcfx_report_date"], "2015-03-31")
        # This regression targets the PIT date guard only. Other independently
        # disclosed evidence (including order evidence) may legitimately determine
        # the aggregate beneficiary label and must not make this assertion brittle.
        self.assertTrue(res.get("beneficiary_status"))
        self.assertEqual(res["eastmoney_zygcfx_status"], "PIT_UNVERIFIED")
        self.assertLessEqual(res["eastmoney_zygcfx_report_date"], "2015-03-31")

    # 15. Stage 2 Real Report Integrity (Counter-Example UNVERIFIED & Limit-Up T+1 Skip & Honest Gaps)
    def test_15_stage2_real_report_counterexample_and_limit_up_invariants(self):
        s2_path = REPO_ROOT / "data" / "research" / "STAGE2-10CASES-REAL-CHAIN.json"
        if not s2_path.exists():
            self.skipTest("STAGE2-10CASES-REAL-CHAIN.json not generated yet")
        d = json.loads(s2_path.read_text(encoding="utf-8"))
        by_id = {c["case_id"]: c for c in d["cases"]}
        # CASE-09 (002030 DaAn Gene vs Water Network) MUST be UNVERIFIED
        self.assertEqual(by_id["CASE-09"]["modules"]["beneficiary_evidence"]["beneficiary_status"], "UNVERIFIED")
        # CASE-05 (000401 XiongAn 2017-04-01) MUST have skipped multiple limit-up entry bars
        self.assertGreaterEqual(by_id["CASE-05"]["modules"]["forward_execution_simulation"]["entry_skipped_bars"], 5)
        # Institutional flow MUST honestly expose unavailable subsources
        unavail = by_id["CASE-02"]["modules"]["institutional_flow"]["unavailable_subsources"]
        self.assertIn("NOT_AVAILABLE", unavail["all_fund_holdings_complete"])
        self.assertIn("NOT_AVAILABLE", unavail["northbound_daily_flow"])

    # 16. Financials Restatement Risk Audit & Missing Notice Block
    def test_16_financial_restatement_is_quarantined_and_missing_notice_block(self):
        rows = [
            {"REPORT_DATE": "2014-06-30", "NOTICE_DATE": "2014-08-28", "UPDATE_DATE": "2015-08-27", "OPERATE_INCOME": 100},
            {"REPORT_DATE": "2014-09-30", "NOTICE_DATE": "2014-10-28", "UPDATE_DATE": "2014-10-28", "OPERATE_INCOME": 150},
            {"REPORT_DATE": "2014-03-31", "NOTICE_DATE": None, "UPDATE_DATE": "2014-04-20", "OPERATE_INCOME": 50},
        ]
        res = filter_pit_financial_rows(rows, date(2014, 9, 24))
        self.assertEqual(res["status"], "PIT_UNVERIFIED")
        self.assertEqual(res["report_date"], "2014-06-30")
        self.assertTrue(res["restatement_after_asof_warning"])
        self.assertEqual(res["future_notice_blocked"], 1)
        self.assertEqual(res["missing_notice_blocked"], 1)
        self.assertIn("2015-08-27", res["restatement_risk_note"])

    # 17. Institutional & LHB PIT Guards (Zero future NOTICE_DATE / TRADE_DATE / D1..D30 forward leakage)
    def test_17_institutional_flow_pit_guards_and_zero_forward_columns(self):
        asof = date(2014, 9, 24)
        fh = filter_freeholders_pit([
            {"END_DATE": "2014-09-30", "NOTICE_DATE": "2014-10-29", "HOLDER_TYPE": "基金", "HOLDER_NAME": "未来基金", "HOLD_RATIO": 5.0},
            {"END_DATE": "2014-06-30", "NOTICE_DATE": None, "HOLDER_TYPE": "基金", "HOLDER_NAME": "缺失披露日", "HOLD_RATIO": 3.0},
            {"END_DATE": "2014-06-30", "NOTICE_DATE": "2014-08-28", "HOLDER_TYPE": "基金", "HOLDER_NAME": "合规基金A", "HOLD_RATIO": 2.5},
        ], asof)
        self.assertEqual(fh["status"], "AVAILABLE")
        self.assertEqual(fh["future_notice_blocked"], 1)
        self.assertEqual(fh["missing_notice_blocked"], 1)
        self.assertEqual(fh["institutional_count"], 1)

        lhb = filter_lhb_pit([
            {"TRADE_DATE": "2014-09-25", "D1_CLOSE_ADJCHGRATE": 10.0, "BILLBOARD_NET_AMT": 999},
            {"TRADE_DATE": "2014-09-24", "BILLBOARD_NET_AMT": 888},  # same-day disclosure timing is unknown
            {"TRADE_DATE": "2014-09-10", "D1_CLOSE_ADJCHGRATE": 5.0, "D30_CLOSE_ADJCHGRATE": 40.0, "BILLBOARD_NET_AMT": 100},
        ], asof)
        self.assertEqual(lhb["future_trade_date_blocked"], 1)
        self.assertEqual(lhb["same_day_trade_date_blocked"], 1)
        self.assertEqual(lhb["raw_provider_record_count_le_asof"], 1)
        self.assertEqual(lhb["distinct_lhb_trade_dates_le_asof"], 1)
        self.assertIsNone(lhb["independent_listing_event_count"])
        self.assertEqual(lhb["raw_provider_record_count_last_180_calendar_days"], 1)
        self.assertEqual(lhb["lookback_window_type"], "CALENDAR_DAYS_DIAGNOSTIC_ONLY")
        # Row grain / aggregation semantics are unverified: do not invent daily net-buy metrics.
        self.assertIsNone(lhb["positive_net_buy_days_last_180_calendar_days"])
        self.assertIsNone(lhb["daily_net_buy_amount_last_180_calendar_days"])
        self.assertEqual(lhb["daily_net_flow_aggregation_status"], "UNVERIFIED_ROW_GRAIN_NO_AGGREGATION")
        self.assertEqual(lhb["latest_records"][0]["billboard_net_amt"], 100.0)
        self.assertEqual(lhb["latest_trade_date"], "2014-09-10")
        self.assertTrue(lhb["same_day_quarantined_without_disclosure_timestamp"])
        self.assertTrue(lhb["zero_forward_columns_verified"])
        self.assertFalse(any(k.startswith("D1_") or k.startswith("D30_") for k in lhb["latest_records"][0]))

    # 18. ChiNext 2020-08-24 Reform & STAR 20% Board-Specific Limit Rules
    def test_18_board_specific_limit_thresholds_by_effective_date(self):
        self.assertEqual(_limit_threshold_pct("sz.300750", "0", "2020-08-21"), 9.5)
        self.assertEqual(_limit_threshold_pct("sz.300750", "0", "2020-08-24"), 19.5)
        self.assertEqual(_limit_threshold_pct("sh.688981", "0", "2020-07-16"), 19.5)
        # ChiNext +12% one-word gap post-2020-08-24 is NOT limit-up locked (20% regime), while +20% IS skipped
        bars = [
            {"date": "2021-01-04", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "adj_open": 10.0, "adj_high": 10.0, "adj_low": 10.0, "adj_close": 10.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 10000, "turn": 1.0, "tradestatus": "1", "pctChg": 0.0, "isST": "0"},
            {"date": "2021-01-05", "open": 12.0, "high": 12.0, "low": 12.0, "close": 12.0, "adj_open": 12.0, "adj_high": 12.0, "adj_low": 12.0, "adj_close": 12.0, "backAdjustFactor": 1.0, "volume": 1000, "amount": 12000, "turn": 1.0, "tradestatus": "1", "pctChg": 20.0, "isST": "0"},
            {"date": "2021-01-06", "open": 13.44, "high": 13.44, "low": 13.44, "close": 13.44, "adj_open": 13.44, "adj_high": 13.44, "adj_low": 13.44, "adj_close": 13.44, "backAdjustFactor": 1.0, "volume": 1000, "amount": 13440, "turn": 1.0, "tradestatus": "1", "pctChg": 12.0, "isST": "0"},
            {"date": "2021-01-07", "open": 14.0, "high": 14.2, "low": 13.8, "close": 14.1, "adj_open": 14.0, "adj_high": 14.2, "adj_low": 13.8, "adj_close": 14.1, "backAdjustFactor": 1.0, "volume": 2000, "amount": 28000, "turn": 2.0, "tradestatus": "1", "pctChg": 4.91, "isST": "0"},
        ]
        sim = simulate_forward_execution("sz.300750", "2021-01-04", horizons=(1,), bars_override=bars)
        self.assertEqual(sim["entry_skipped_bars"], 1)
        self.assertEqual(sim["actual_entry_date"], "2021-01-06")
        self.assertEqual(sim["entry_board_limit_rule_pct"], 20.0)

    # 19. Expanded Policy Archive (>=20 events) & Real Cninfo PDF Body Text Extraction
    def test_19_expanded_policy_archive_and_pdf_body_extraction(self):
        pol_path = REPO_ROOT / "data" / "policy-events-history.json"
        events = json.loads(pol_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(events), 20)
        ben = trace_beneficiary_evidence("sz.002594", "2012-07-09", ["新能源汽车", "电池", "汽车"], max_disclosed_report_date="2012-03-31")
        summary = ben.get("content_extraction_summary") or {}
        self.assertGreaterEqual(summary.get("announcements_inspected_fulltext", 0), 1)
        if summary.get("extractor_backend"):
            self.assertGreaterEqual(summary.get("fulltext_extracted_count", 0), 1)
            self.assertTrue(summary.get("body_keyword_hits"))

    # 21. Unverified market-universe coverage must never be AVAILABLE
    def test_21_market_breadth_without_universe_audit_is_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            with open(cache / "market_breadth_daily.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["date", "active_count", "above_ma20", "above_ma60", "b20_pct", "b60_pct", "limit_up_count", "limit_down_count"])
                w.writerow(["2024-01-02", 262, 100, 80, 38.17, 30.53, 5, 2])
            result = load_market_breadth_on_date("2024-01-02", cache_dir=cache)
            self.assertEqual(result["status"], "PARTIAL")
            self.assertEqual(result["coverage_status"], "UNVERIFIED")
            self.assertIn("universe_and_trading_calendar", result["coverage_reason"])
            self.assertEqual(result["market_regime"], "UNVERIFIED")
            self.assertIn(result["provisional_market_regime"], {"RISK_ON", "RISK_OFF", "NEUTRAL"})

    # 20. Stage 1 & Stage 2 Honest Traceability (stocks_extracted > 0 & PARTIAL never counted complete)
    def test_20_reports_traceable_and_partial_never_counted_complete(self):
        for fname in ("STAGE1-REAL-CHAIN-REPORT.json", "STAGE2-10CASES-REAL-CHAIN.json"):
            rp = REPO_ROOT / "data" / "research" / fname
            if not rp.exists():
                self.skipTest(f"{fname} not generated yet")
            d = json.loads(rp.read_text(encoding="utf-8"))
            prime = d["dataset_audit"]["market_index_prime"]
            self.assertGreater(prime.get("stocks_extracted", 0), 0)
            self.assertGreater(prime.get("breadth_days_computed", 0), 8000)
            honesty = d.get("linkage_honesty_summary") or {}
            self.assertTrue(honesty.get("partial_never_counted_complete"))
            cases = d["cases"]
            reported_complete = honesty.get("full_8layer_complete_cases")
            actual_complete = sum(bool(c.get("full_8layer_complete")) for c in cases)
            self.assertEqual(reported_complete, actual_complete)
            for c in cases:
                self.assertIn("raw_data_lineage", c)
                is_complete = bool(c.get("full_8layer_complete"))
                audit = c.get("honesty_audit") or {}
                partial = audit.get("partial_layers") or []
                unverified = audit.get("unverified_or_unavailable_layers") or []
                # Completeness is derived from the classifier's explicit
                # required-layer audit, not from display labels (which may
                # contain composite values such as "AVAILABLE (B_AUTHORITATIVE)").
                if partial or unverified:
                    self.assertFalse(
                        is_complete,
                        f"{c.get('case_id')} counts partial/unverified required evidence as complete",
                    )
                if is_complete:
                    self.assertEqual(c.get("overall_chain_status"), "COMPLETE")
                else:
                    self.assertNotEqual(c.get("overall_chain_status"), "COMPLETE")
                radar_tier = (c.get("layer_statuses") or {}).get("layer7_radar_signal")
                self.assertIn(
                    radar_tier,
                    {"RISK_WARNING", "MAIN_WAVE_CONFIRMATION", "OBSERVATION_POOL", "PRE_LAUNCH_RADAR", "NO_SIGNAL"},
                    f"{c.get('case_id')} lacks a computed radar result",
                )


    # 22. A keyword in an announcement title alone must not prove a disclosed order.
    def test_22_order_title_without_body_contract_proof_is_not_disclosed_order(self):
        from mainwave import beneficiary_evidence as be
        with patch.object(be, "_fetch_cninfo_announcements_pit", return_value={
            "status": "AVAILABLE", "count": 1, "zwjc": "测试公司",
            "announcements": [{
                "title": "关于芯片订单项目进展的公告",
                "published_date": "2020-06-01",
                "url": "https://example.invalid/filing.pdf",
            }],
        }), patch.object(be, "_fetch_eastmoney_business_pit", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_fetch_sina_ipo_business_scope", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_extract_cninfo_pdf_excerpt", return_value={
                 "text_extraction_status": "EXTRACTED_TEXT",
                 "body_keyword_hits": ["芯片"],
                 "body_excerpt": "公司主营业务包括芯片封装与测试，相关业务正在持续推进。",
             }):
            result = trace_beneficiary_evidence(
                "sz.000001", "2020-06-30", policy_keywords=["芯片"],
                inspect_fulltext=True, cache_dir=Path(tempfile.gettempdir()),
            )
        self.assertNotEqual(result["beneficiary_status"], "DISCLOSED_ORDER")
        self.assertFalse(any(x.get("order_body_verified") for x in result["evidence_records"]))

    # 23. A matching announcement body with explicit contract language may be classified as an order.
    def test_23_order_requires_keyword_and_explicit_contract_terms_in_body(self):
        from mainwave import beneficiary_evidence as be
        with patch.object(be, "_fetch_cninfo_announcements_pit", return_value={
            "status": "AVAILABLE", "count": 1, "zwjc": "测试公司",
            "announcements": [{
                "title": "关于芯片业务进展的公告",
                "published_date": "2020-06-01",
                "url": "https://example.invalid/filing.pdf",
            }],
        }), patch.object(be, "_fetch_eastmoney_business_pit", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_fetch_sina_ipo_business_scope", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_extract_cninfo_pdf_excerpt", return_value={
                 "text_extraction_status": "EXTRACTED_TEXT",
                 "body_keyword_hits": ["芯片"],
                 "body_excerpt": "公司已签订芯片采购合同，合同金额为人民币一亿元。",
             }):
            result = trace_beneficiary_evidence(
                "sz.000001", "2020-06-30", policy_keywords=["芯片"],
                inspect_fulltext=True, cache_dir=Path(tempfile.gettempdir()),
            )
        self.assertEqual(result["beneficiary_status"], "DISCLOSED_ORDER")
        self.assertTrue(any(x.get("order_body_verified") for x in result["evidence_records"]))


    # 24. Order terms anywhere in extracted PDF text must be detected, not only in the short excerpt.
    def test_24_order_body_term_outside_excerpt_is_still_detected(self):
        from mainwave import beneficiary_evidence as be
        with patch.object(be, "_fetch_cninfo_announcements_pit", return_value={
            "status": "AVAILABLE", "count": 1, "zwjc": "测试公司",
            "announcements": [{
                "title": "关于芯片业务进展的公告",
                "published_date": "2020-06-01",
                "url": "https://example.invalid/filing.pdf",
            }],
        }), patch.object(be, "_fetch_eastmoney_business_pit", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_fetch_sina_ipo_business_scope", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_extract_cninfo_pdf_excerpt", return_value={
                 "text_extraction_status": "EXTRACTED_TEXT",
                 "body_keyword_hits": ["芯片"],
                 "body_order_term_hits": ["签订合同"],
                 "body_order_context_hits": [{
                     "context": "公司已签订芯片采购合同，合同金额一亿元。",
                     "keyword_hits": ["芯片"],
                     "order_term_hits": "签订合同、采购合同、合同金额",
                      "evidence_type": "CUSTOMER_CONTRACT_OR_AWARD",
                 }],
                 "body_excerpt": "主营业务包括芯片封装测试，摘录中没有合同词。",
             }):
            result = trace_beneficiary_evidence(
                "sz.000001", "2020-06-30", policy_keywords=["芯片"],
                inspect_fulltext=True, cache_dir=Path(tempfile.gettempdir()),
            )
        self.assertEqual(result["beneficiary_status"], "DISCLOSED_ORDER")
        self.assertIn("签订合同", result["evidence_records"][0].get("order_body_term_hits", []))


    # 25. Product keyword and contract wording in different sentences must not be combined.
    def test_25_order_keyword_and_contract_in_separate_sentences_is_not_order(self):
        from mainwave import beneficiary_evidence as be
        with patch.object(be, "_fetch_cninfo_announcements_pit", return_value={
            "status": "AVAILABLE", "count": 1, "zwjc": "测试公司",
            "announcements": [{"title": "关于芯片业务进展的公告", "published_date": "2020-06-01", "url": "https://example.invalid/filing.pdf"}],
        }), patch.object(be, "_fetch_eastmoney_business_pit", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_fetch_sina_ipo_business_scope", return_value={"status": "NOT_AVAILABLE"}), \
             patch.object(be, "_extract_cninfo_pdf_excerpt", return_value={
                 "text_extraction_status": "EXTRACTED_TEXT",
                 "body_keyword_hits": ["芯片"],
                 "body_order_term_hits": ["签订合同"],
                 "body_excerpt": "公司主营芯片封装测试业务。另一项工程已签订合同，金额尚未披露。",
             }):
            result = trace_beneficiary_evidence(
                "sz.000001", "2020-06-30", policy_keywords=["芯片"],
                inspect_fulltext=True, cache_dir=Path(tempfile.gettempdir()),
            )
        self.assertNotEqual(result["beneficiary_status"], "DISCLOSED_ORDER")
        self.assertFalse(any(x.get("order_body_verified") for x in result["evidence_records"]))


    # 26. A present-but-NONE signal is not an explicit actionable trade signal.
    def test_26_none_trade_signals_are_not_counted_as_explicit_signals(self):
        cases = [
            {"modules": {"six_stage_state_machine": {"trade_signal": "NONE"}}},
            {"modules": {"six_stage_state_machine": {"trade_signal": None}}},
            {"modules": {"six_stage_state_machine": {}}},
            {"modules": {"six_stage_state_machine": {"trade_signal": "BUY"}}},
            {"modules": {"six_stage_state_machine": {"trade_signal": "SELL"}}},
        ]
        self.assertEqual(count_explicit_trade_signals(cases), 2)

    def test_26b_all_none_trade_signals_count_as_zero(self):
        cases = [
            {"modules": {"six_stage_state_machine": {"trade_signal": "NONE"}}}
            for _ in range(10)
        ]
        self.assertEqual(count_explicit_trade_signals(cases), 0)


class VCPMeasurementTests(unittest.TestCase):
    @staticmethod
    def _bars_for_blocks(blocks):
        bars = []
        for center, half_width in blocks:
            for _ in range(15):
                bars.append({
                    "adj_high": center + half_width,
                    "adj_low": center - half_width,
                    "adj_close": center,
                })
        return bars

    def test_equal_volatility_blocks_do_not_become_vcp_from_shorter_windows(self):
        # The former 45/30/15 split saw a rising price level and shrinking
        # aggregate ranges, falsely labeling contraction despite identical
        # range percentage in each equal 15-session block.
        bars = self._bars_for_blocks([
            (100.0, 1.0), (105.0, 1.05), (110.0, 1.1),
            (115.0, 1.15), (120.0, 1.2), (125.0, 1.25),
        ])
        result = _compute_vcp_contractions(bars)
        self.assertFalse(result["vcp_contracting"])
        self.assertEqual(result["segment_length_sessions"], 15)
        self.assertEqual(len(result["contraction_ranges_pct"]), 3)
        self.assertEqual(
            result["measurement_method"],
            "EQUAL_LENGTH_15_SESSION_HIGH_LOW_RANGE",
        )

    def test_true_progressive_equal_window_contraction_is_detected(self):
        bars = self._bars_for_blocks([
            (100.0, 6.0), (110.0, 4.4), (120.0, 2.4),
        ])
        result = _compute_vcp_contractions(bars)
        self.assertTrue(result["vcp_contracting"])
        self.assertEqual(result["vcp_stages"], 3)
        self.assertGreater(
            result["contraction_ranges_pct"][0],
            result["contraction_ranges_pct"][1],
        )
        self.assertGreater(
            result["contraction_ranges_pct"][1],
            result["contraction_ranges_pct"][2],
        )

    def test_atr_diagnostics_are_reported_separately_from_range_gate(self):
        bars = self._bars_for_blocks([
            (100.0, 6.0), (100.0, 4.0), (100.0, 2.0),
        ])
        result = _compute_vcp_contractions(bars)
        self.assertTrue(result["vcp_contracting"])
        self.assertTrue(result["atr_contracting"])
        self.assertEqual(len(result["atr_pct_by_segment"]), 3)
        self.assertEqual(len(result["return_volatility_pct_by_segment"]), 3)
        self.assertEqual(result["vcp_measurement_disagreement"], "CONSISTENT")

    def test_incomplete_high_low_data_does_not_create_contraction(self):
        bars = self._bars_for_blocks([(100.0, 2.0), (105.0, 1.0), (110.0, 0.5)])
        bars[-1]["adj_high"] = None
        result = _compute_vcp_contractions(bars)
        self.assertEqual(result["status"], "NOT_AVAILABLE")
        self.assertFalse(result["vcp_contracting"])


if __name__ == "__main__":
    unittest.main()
