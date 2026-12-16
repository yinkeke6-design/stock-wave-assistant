"""Regression tests for publishing event timing into the research snapshot."""
import unittest
from publish_mainwave_snapshot import build_snapshot


class MainwaveSnapshotEventTimingTests(unittest.TestCase):
    def test_event_timing_summary_is_published_as_research_only(self):
        acceptance={"automated_tests":{"total_run":12,"failures":0,"errors":0,"skipped":0,"all_passed":True}}
        stage2={"cases":[{"company_name":"样例","code":"sh.600000","event_date":"2024-01-01","modules":{"six_stage_state_machine":{"stage":"WATCH","status":"CLASSIFIED","reason":"仅观察"}}}]}
        event={"research_status":"PILOT_CASES_ONLY_NOT_FULL_MARKET","case_count":10,"event_input_count":66,
               "alignment_rule":"date-only disclosures align to next session","summary_by_event_type":{"POLICY":{"n":10}},"placebo_control":{"multiple_testing_method":"Holm-Bonferroni","number_of_hypotheses":4,"results":{"POLICY":{"real_next_launch_rate_pct":40.0,"placebo_mean_rate_pct":46.0,"empirical_p_value_real_ge_placebo":0.8,"empirical_p_value_holm_adjusted":1.0}}}}
        result=build_snapshot(acceptance,stage2,run_id="123",commit="abc",event_timing=event)
        self.assertEqual(result["event_timing_research"]["research_status"],"PILOT_CASES_ONLY_NOT_FULL_MARKET")
        self.assertEqual(result["event_timing_research"]["placebo_control"]["results"]["POLICY"]["real_next_launch_rate_pct"],40.0)
        self.assertEqual(result["event_timing_research"]["alignment_rule"],"date-only disclosures align to next session")
        self.assertEqual(result["event_timing_research"]["multiple_testing_method"],"Holm-Bonferroni")
        self.assertEqual(result["event_timing_research"]["number_of_hypotheses"],4)
        self.assertEqual(result["event_timing_research"]["trade_signal"],"NONE")
        self.assertFalse(result["live_enabled"])
        self.assertFalse(result["auto_buy_or_sell_enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
