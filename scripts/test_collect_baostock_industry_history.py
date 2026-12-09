import unittest
from scripts.collect_baostock_industry_history import month_end_dates_from_calendar,shard_dates

class IndustryHistoryTests(unittest.TestCase):
    def test_month_end_dates_are_latest_trading_sessions(self):
        fields=["calendar_date","is_trading_day"]
        rows=[
            ["2006-12-28","1"],["2006-12-29","1"],["2006-12-30","0"],
            ["2007-01-30","1"],["2007-01-31","1"],["2007-02-01","1"]]
        self.assertEqual(month_end_dates_from_calendar(fields,rows,"2006-12-01"),
                         ["2006-12-29","2007-01-31","2007-02-01"])
        self.assertEqual(month_end_dates_from_calendar(fields,rows,"2007-01-01"),
                         ["2007-01-31","2007-02-01"])
        dates=["2006-12-29","2007-01-31","2007-02-01","2007-03-30","2007-04-30"]
        shards=[shard_dates(dates,i,3) for i in range(3)]
        self.assertEqual(sorted(sum(shards,[])),dates)
        self.assertEqual(sum(len(x) for x in shards),len(dates))

if __name__=="__main__": unittest.main()
