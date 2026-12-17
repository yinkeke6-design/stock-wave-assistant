import csv, json, tempfile, unittest
from pathlib import Path
from datetime import date, timedelta
from scripts.mainwave.prelaunch_event_study import first_usable_session, calculate_pre_event_features, run

class EventTimingTests(unittest.TestCase):
    def test_pre_features_are_strictly_lagged_and_future_invariant(self):
        bars=[]
        for i in range(261):
            close=10.0+i*0.02
            bars.append({"_date":date(2023,1,1)+timedelta(days=i),"_close":close,"_high":close*1.02,"amount":100+i,"turn":1.5})
        features, quality=calculate_pre_event_features(bars,260)
        self.assertEqual(features["pre_feature_asof_date"],bars[259]["_date"].isoformat())
        self.assertEqual(quality["pre_vol20_pct"],"AVAILABLE")
        self.assertEqual(quality["pre_distance_high250_pct"],"AVAILABLE")
        changed=list(bars)
        changed[260]={**changed[260],"_close":99999.0,"_high":99999.0,"amount":999999999}
        changed_features,_=calculate_pre_event_features(changed,260)
        self.assertEqual(features,changed_features)
        self.assertGreater(features["pre_amount_ratio5_vs_prior15"],0)

    def test_amount_expansion_uses_non_overlapping_5_vs_prior15_sessions(self):
        bars=[]
        for i in range(20):
            bars.append({"_date":date(2024,1,1)+timedelta(days=i),"_close":10.0,"_high":10.5,
                         "amount":100 if i < 15 else 200,"turn":1.0})
        features,quality=calculate_pre_event_features(bars,20)
        self.assertEqual(features["pre_amount_ratio5_vs_prior15"],2.0)
        self.assertEqual(quality["pre_amount_ratio5_vs_prior15"],"AVAILABLE")

    def test_amount_expansion_rejects_zero_or_negative_baseline(self):
        bars=[]
        for i in range(20):
            bars.append({"_date":date(2024,1,1)+timedelta(days=i),"_close":10.0,"_high":10.5,
                         "amount":0 if i < 15 else 200,"turn":1.0})
        features,quality=calculate_pre_event_features(bars,20)
        self.assertIsNone(features["pre_amount_ratio5_vs_prior15"])
        self.assertEqual(quality["pre_amount_ratio5_vs_prior15"],"INVALID_DENOMINATOR")

    def test_pre_features_mark_insufficient_history(self):
        bars=[{"_date":date(2024,1,1),"_close":10.0,"_high":10.5,"amount":100,"turn":1.0}]
        features,quality=calculate_pre_event_features(bars,1)
        self.assertIsNone(features["pre_vol20_pct"])
        self.assertEqual(quality["pre_vol20_pct"],"INSUFFICIENT_HISTORY")
        self.assertIsNone(features["pre_distance_high120_pct"])

    def test_unknown_time_defers(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"",[date(2024,1,2),date(2024,1,3)]),date(2024,1,3))
    def test_before_open_same_day(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"09:00:00",[date(2024,1,2),date(2024,1,3)],"CLOCK_TIME_VERIFIED"),date(2024,1,2))

    def test_unverified_preopen_clock_defers(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"09:00:00",[date(2024,1,2),date(2024,1,3)],"CLOCK_TIME_UNVERIFIED"),date(2024,1,3))

    def test_verified_time_at_market_open_defers(self):
        sessions=[date(2024,1,2),date(2024,1,3)]
        self.assertEqual(first_usable_session(date(2024,1,2),"09:30:00",sessions,"CLOCK_TIME_VERIFIED"),date(2024,1,3))

    def test_verified_time_after_market_open_defers(self):
        sessions=[date(2024,1,2),date(2024,1,3)]
        self.assertEqual(first_usable_session(date(2024,1,2),"09:31:00",sessions,"CLOCK_TIME_VERIFIED"),date(2024,1,3))

    def test_verified_time_before_open_is_case_normalized(self):
        sessions=[date(2024,1,2),date(2024,1,3)]
        self.assertEqual(first_usable_session(date(2024,1,2),"09:29:59",sessions,"clock_time_verified"),date(2024,1,2))

    def test_missing_time_quality_fails_closed(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"08:00:00",[date(2024,1,2),date(2024,1,3)]),date(2024,1,3))
    def test_midnight_timestamp_is_date_only_and_defers(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"00:00:00",[date(2024,1,2),date(2024,1,3)]),date(2024,1,3))
    def test_intraday_defers(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"10:00:00",[date(2024,1,2),date(2024,1,3)]),date(2024,1,3))
    def test_after_close_defers(self):
        self.assertEqual(first_usable_session(date(2024,1,2),"15:10:00",[date(2024,1,2),date(2024,1,3)]),date(2024,1,3))

    def test_uses_causal_back_adjust_factor_when_adj_close_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            def write(name, rows):
                with (root/name).open("w",newline="",encoding="utf-8") as f:
                    w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
            daily=[{"code":"000001","date":f"2024-01-{i:02d}","close":str(10+i/10),"backAdjustFactor":"1.25","tradestatus":"1","isST":"0"} for i in range(1,29)]
            write("daily.csv",daily)
            write("events.csv",[{"code":"000001","event_type":"ORDER","public_date":"2024-01-05","public_time":"","source_url":"https://example.test"}])
            write("launches.csv",[{"code":"000001","launch_date":"2024-01-10"}])
            r=run(root/"events.csv",root/"daily.csv",root/"launches.csv",root/"out.json")
            self.assertEqual(r["event_rows"][0]["price_basis"],"CAUSAL_BACK_ADJUST_FACTOR")
            self.assertEqual(r["price_basis_counts"]["CAUSAL_BACK_ADJUST_FACTOR"],1)

    def test_launch_on_usable_session_is_subsequent_to_preopen_disclosure(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            def write(name, rows):
                with (root/name).open("w",newline="",encoding="utf-8") as f:
                    w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
            daily=[{"code":"000001","date":f"2024-01-{i:02d}","close":str(10+i/10),"backAdjustFactor":"1.0","tradestatus":"1","isST":"0"} for i in range(1,29)]
            write("daily.csv",daily)
            write("events.csv",[{"code":"000001","event_type":"ORDER","public_date":"2024-01-05","public_time":"08:30:00","time_quality":"CLOCK_TIME_VERIFIED","source_url":"https://example.test"}])
            write("launches.csv",[{"code":"000001","launch_date":"2024-01-05"}])
            r=run(root/"events.csv",root/"daily.csv",root/"launches.csv",root/"out.json")
            self.assertEqual(r["event_rows"][0]["usable_date"],"2024-01-05")
            self.assertEqual(r["event_rows"][0]["next_launch_gap_trading_sessions"],0)
            self.assertTrue(r["event_rows"][0]["event_precedes_next_launch"])

    def test_end_to_end_and_no_future_leakage(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            def write(name, rows):
                with (root/name).open("w",newline="",encoding="utf-8") as f:
                    w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
            daily=[{"code":"000001","date":f"2024-01-{i:02d}","close":str(10+i/10),"adj_close":str(100+i),"tradestatus":"1","isST":"0"} for i in range(1,29)]
            write("daily.csv",daily)
            write("events.csv",[{"code":"000001","event_type":"ORDER","public_date":"2024-01-05","public_time":"","source_url":"https://example.test"}])
            write("launches.csv",[{"code":"000001","launch_date":"2024-01-10"}])
            out=root/"out.json"
            r=run(root/"events.csv",root/"daily.csv",root/"launches.csv",out)
            self.assertEqual(r["input_counts"]["aligned_events"],1)
            self.assertEqual(r["event_rows"][0]["usable_date"],"2024-01-06")
            self.assertEqual(r["event_rows"][0]["timestamp_quality"],"DATE_ONLY_CONSERVATIVE_NEXT_SESSION")
            self.assertEqual(r["event_rows"][0]["next_launch_date"],"2024-01-10")
            self.assertEqual(r["event_rows"][0]["next_launch_gap_trading_sessions"],4)
            self.assertTrue(r["event_rows"][0]["event_precedes_next_launch"])
            self.assertEqual(r["event_rows"][0]["price_basis"],"ADJUSTED_CLOSE")
            self.assertEqual(json.loads(out.read_text())["status"],"PIT_EVENT_TIMING_ASSOCIATION_ONLY_NOT_CAUSAL")

if __name__=="__main__": unittest.main()
