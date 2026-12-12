import importlib.util, unittest, csv, gzip, tempfile
from datetime import date, timedelta
from pathlib import Path
spec=importlib.util.spec_from_file_location("discovery",Path(__file__).with_name("discover_price_volume_patterns.py"))
discovery=importlib.util.module_from_spec(spec); spec.loader.exec_module(discovery)

class DiscoveryTests(unittest.TestCase):
    def test_summary_metrics(self):
        a=[{"signal_date":"2024-01-02","net_return":.10,"mae":-.03,"mfe":.12},{"signal_date":"2024-01-03","net_return":.02,"mae":-.01,"mfe":.04},{"signal_date":"2024-01-04","net_return":-.05,"mae":-.08,"mfe":.01}]
        r=discovery.summarize(a)
        self.assertEqual(r["events"],3); self.assertAlmostEqual(r["win_rate_pct"],66.67,places=2)
        self.assertAlmostEqual(r["profit_factor"],2.4,places=2)
        self.assertEqual(r["excluding_top_1_signal_date"]["events"],2)
        self.assertEqual(r["excluding_top_2_signal_dates"]["events"],1)
        self.assertEqual(r["excluding_2024"]["events"],0)
        self.assertEqual(r["unique_signal_dates"],3)
    def test_non_overlapping_per_stock(self):
        a=[{"code":"A","rn":10,"signal_date":"2020-01-10"},{"code":"A","rn":12,"signal_date":"2020-01-12"},{"code":"A","rn":15,"signal_date":"2020-01-15"},{"code":"B","rn":11,"signal_date":"2020-01-11"}]
        self.assertEqual([(x["code"],x["rn"]) for x in discovery.non_overlapping(a,5)],[("A",10),("A",15),("B",11)])
    def test_period_boundaries(self):
        self.assertEqual(discovery.period_for({"signal_date":"2020-12-20","exit_date":"2020-12-31"}),"train_1990_2020")
        self.assertIsNone(discovery.period_for({"signal_date":"2020-12-30","exit_date":"2021-01-05"}))
        self.assertEqual(discovery.period_for({"signal_date":"2021-01-04","exit_date":"2023-12-29"}),"validation_2021_2023")
        self.assertIsNone(discovery.period_for({"signal_date":"2023-12-29","exit_date":"2024-01-03"}))
        self.assertEqual(discovery.period_for({"signal_date":"2024-01-02","exit_date":"2024-02-01"}),"out_of_sample_2024_plus")
    def test_report_structure(self):
        r=discovery.build_report([],{})
        self.assertEqual(r["schema_version"],5)
        self.assertEqual(set(r["results"]),set(discovery.SIGNALS))
        self.assertIn("contraction_breakout_breadth_rising",r["results"])
        for x in r["results"].values():
            self.assertEqual(set(x["horizons"]),{"5","10","20"})
    def test_duckdb_pipeline_synthetic(self):
        try: import duckdb
        except ImportError: self.skipTest("DuckDB installed in GitHub Actions")
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); daily=root/"daily.csv.gz"; factors=root/"factors.csv.gz"; output=root/"out.json"
            dates=[]; day=date(2024,1,1)
            while len(dates)<130:
                if day.weekday()<5: dates.append(day)
                day+=timedelta(days=1)
            with gzip.open(daily,"wt",newline="",encoding="utf-8") as f:
                w=csv.writer(f); w.writerow(["date","code","open","high","low","close","amount","pctChg","isST","tradestatus"])
                prev=10.0
                for i,d in enumerate(dates):
                    close=10+i*.035+(0.8 if (i//8)%2==0 else -0.5)
                    if i%17 in (12,13,14): close-=.45
                    op=prev; hi=max(op,close)*1.012; lo=min(op,close)*.988
                    pct=(close/prev-1)*100
                    w.writerow([d.isoformat(),"sh.600001",op,hi,lo,close,100000*(2 if i%19==0 else 1),pct,"0","1"])
                    prev=close
            with gzip.open(factors,"wt",newline="",encoding="utf-8") as f:
                w=csv.writer(f); w.writerow(["code","dividOperateDate","backAdjustFactor"]); w.writerow(["sh.600001",dates[0].isoformat(),"1.0"])
            report=discovery.run(daily,factors,output)
            self.assertEqual(report["dataset"]["eligible_daily_rows"],130); self.assertTrue(output.exists())

if __name__=="__main__": unittest.main()
