import csv,gzip,tempfile,unittest
from pathlib import Path
from scripts.collect_baostock_industry_history import month_end_dates

class IndustryHistoryTests(unittest.TestCase):
    def test_month_end_dates_are_latest_available_market_sessions(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"daily.csv.gz"
            with gzip.open(p,"wt",newline="",encoding="utf-8") as f:
                w=csv.writer(f); w.writerow(["date","code"])
                w.writerows([
                    ["2006-12-28","sh.600000"],["2006-12-29","sh.600000"],
                    ["2006-12-29","sz.000001"],["2007-01-30","sh.600000"],
                    ["2007-01-31","sh.600000"],["2007-01-31","sz.000001"],
                    ["2007-02-01","sh.600000"]])
            self.assertEqual(month_end_dates(p,"2006-12-01"),["2006-12-29","2007-01-31","2007-02-01"])
            self.assertEqual(month_end_dates(p,"2007-01-01"),["2007-01-31","2007-02-01"])

if __name__=="__main__": unittest.main()
