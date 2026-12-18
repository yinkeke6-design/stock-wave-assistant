"""Unit tests for repeated-event retention in the 100-security discovery pass."""
import unittest
from scripts.mainwave_100_deep_research import (select_cooldown_rows, match_quality_diagnostics, security_cluster_diagnostics)


class CooldownSelectionTests(unittest.TestCase):
    def test_retains_later_waves_after_120_stock_traded_bars(self):
        rows=[
            ("sh.600001",150,"A"),
            ("sh.600001",151,"B"),
            ("sh.600001",269,"C"),
            ("sh.600001",270,"D"),
            ("sh.600001",390,"E"),
            ("sh.600002",121,"F"),
            ("sh.600002",240,"G"),
            ("sh.600002",241,"H"),
        ]
        selected=select_cooldown_rows(rows,0,1,120)
        self.assertEqual([(r[0],r[1]) for r in selected],[
            ("sh.600001",150),("sh.600001",270),("sh.600001",390),
            ("sh.600002",121),("sh.600002",241),
        ])

    def test_different_ticker_resets_cooldown(self):
        rows=[("A",500),("B",10),("A",619),("A",620)]
        selected=select_cooldown_rows(rows,0,1,120)
        self.assertEqual(selected,[("A",500),("A",620),("B",10)])

    def test_empty_rows(self):
        self.assertEqual(select_cooldown_rows([],0,1,120),[])


class SecurityClusterDiagnosticsTests(unittest.TestCase):
    def test_equal_security_and_first_event_sensitivity(self):
        events = [
            {"code":"A","signal_date":"2020-01-02","rn":10,"future_bars120":120,"future_max_up120_pct":30},
            {"code":"A","signal_date":"2020-07-02","rn":140,"future_bars120":120,"future_max_up120_pct":70},
            {"code":"B","signal_date":"2020-03-02","rn":20,"future_bars120":120,"future_max_up120_pct":110},
            {"code":"C","signal_date":"2020-04-02","rn":30,"future_bars120":80,"future_max_up120_pct":150},
        ]
        result = security_cluster_diagnostics(events, seed=7, bootstrap_reps=200)
        self.assertEqual(result["candidate_events"], 4)
        self.assertEqual(result["securities_with_candidates"], 3)
        self.assertEqual(result["complete_120bar_events"], 3)
        self.assertEqual(result["events_per_security"]["median"], 1)
        self.assertEqual(result["event_concentration"]["top_1_security_event_share_pct"], 50.0)
        equal = result["security_equal_weighted"]
        self.assertEqual(equal["mean_of_security_event_medians_pct"], 80.0)
        self.assertEqual(equal["mean_security_hit_ge_50_pct"], 75.0)
        self.assertEqual(equal["mean_security_hit_ge_100_pct"], 50.0)
        first = result["first_complete_event_per_security"]
        self.assertEqual(first["n"], 2)
        self.assertEqual(first["median_future_max_up120_pct"], 70.0)
        self.assertEqual(first["hit_ge_50_pct"], 50.0)
        self.assertEqual(first["hit_ge_100_pct"], 50.0)
        self.assertEqual(equal["cluster_bootstrap_95_ci"]["mean_security_event_median_pct"]["replicates"], 200)

    def test_empty_event_set_is_explicit(self):
        result = security_cluster_diagnostics([], bootstrap_reps=20)
        self.assertEqual(result["candidate_events"], 0)
        self.assertEqual(result["securities_with_candidates"], 0)
        self.assertIsNone(result["security_equal_weighted"]["mean_of_security_event_medians_pct"])


class MatchQualityDiagnosticsTests(unittest.TestCase):
    def test_reports_paired_outcome_and_feature_imbalance(self):
        events=[
            {"code":"A","signal_date":"2020-01-01","future_bars120":120,"future_max_up120_pct":30},
            {"code":"B","signal_date":"2020-01-02","future_bars120":120,"future_max_up120_pct":10},
        ]
        controls=[]
        for code,date,up in [("A","2019-01-01",5),("B","2019-01-02",8)]:
            c={"code":code,"event_date":"2020-01-01" if code=="A" else "2020-01-02",
               "control_future_bars120":120,"control_future_max_up120_pct":up,
               "scaled_feature_distance":2.0}
            for feature in ("ret20","ret60","vol20","dd60","dist120","amount_ratio","turn20"):
                c["event_"+feature]=10.0
                c["control_"+feature]=8.0
            controls.append(c)
        result=match_quality_diagnostics(events,controls)
        self.assertEqual(result["matched_event_count"],2)
        self.assertEqual(result["match_rate_pct"],100.0)
        self.assertEqual(result["paired_120bar_future_max_up"]["n"],2)
        self.assertEqual(result["paired_120bar_future_max_up"]["paired_delta_median_percentage_points"],13.5)
        self.assertEqual(result["paired_120bar_future_max_up"]["matched_control_median_pct"],6.5)
        self.assertIn("ret20",result["feature_balance"])
        self.assertFalse(result["feature_balance"]["ret20"]["common_support_overlap"])

    def test_empty_matches_are_explicit(self):
        result=match_quality_diagnostics([{"code":"A","signal_date":"2020-01-01"}],[])
        self.assertEqual(result["matched_event_count"],0)
        self.assertEqual(result["match_rate_pct"],0.0)
        self.assertIsNone(result["distance"]["p50"])


if __name__=="__main__":
    unittest.main()
