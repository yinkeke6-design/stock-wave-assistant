import unittest
from scripts.audit_mainwave_feature_stability import build_report, quartiles

class FeatureStabilityTests(unittest.TestCase):
    def test_threshold_is_percentage_points_not_fraction(self):
        rows = [
            {"code":"A","signal_date":"2020-01-01","future_return_120d":49.9,"base_width_pct":1},
            {"code":"B","signal_date":"2020-01-02","future_return_120d":50.0,"base_width_pct":2},
            {"code":"C","signal_date":"2020-01-03","future_return_120d":80.0,"base_width_pct":3},
            {"code":"D","signal_date":"2020-01-04","future_return_120d":-5.0,"base_width_pct":4},
        ]
        got=quartiles(rows,"base_width_pct","future_return_120d")
        self.assertEqual([x["n"] for x in got],[1,1,1,1])
        self.assertEqual(got[1]["hit_50pct_max_close_pct"],100.0)
        self.assertEqual(got[0]["hit_50pct_max_close_pct"],0.0)

    def test_report_keeps_incomplete_windows_out_of_hit_rate_denominator(self):
        events=[
            {"signal_date":"2020-01-01","future_return_120d":60,"future_n120":120,"base_width_pct":2},
            {"signal_date":"2020-01-02","future_return_120d":None,"future_n120":80,"base_width_pct":3},
        ]
        data={"status":"exploratory_main_wave_event_discovery_not_strategy","events":events}
        got=build_report(data)["horizons"]["120d"]["all_candidates"]
        self.assertEqual(got["candidate_events"],2)
        self.assertEqual(got["complete_labels"],1)
        self.assertEqual(got["incomplete_labels"],1)
        self.assertEqual(got["hit_rates_by_future_max_close_return_pct"]["50"],100.0)

    def test_vol_ratio_is_not_misdescribed_as_volume(self):
        data={"status":"exploratory_main_wave_event_discovery_not_strategy","events":[]}
        got=build_report(data)
        self.assertIn("NOT volume",got["method"]["feature_definitions"]["vol_ratio_20_60"])

if __name__ == "__main__":
    unittest.main()
