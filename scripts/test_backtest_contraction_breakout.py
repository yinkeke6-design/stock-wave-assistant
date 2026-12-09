import csv
import tempfile
import unittest
from pathlib import Path

from backtest_contraction_breakout import read_bars, read_calendar, run_backtest


class BacktestEngineTests(unittest.TestCase):
    def setUp(self):
        self.calendar = [f"2024-01-{d:02d}" for d in range(1, 12)]
        self.fees = [{"start_date": "2020-01-01", "commission_bps": 3.0,
                      "stamp_tax_bps": 5.0, "transfer_bps": 0.1, "slippage_bps": 5.0}]

    def bars_fixture(self):
        # 2-day older window is volatile, 2-day recent window is tight;
        # day 5 closes above the prior range on higher volume.
        rows = [
            (10, 12, 9, 10, 100),
            (10, 13, 9, 11, 100),
            (10, 10.5, 9.8, 10.1, 100),
            (10.1, 10.4, 9.9, 10.2, 100),
            (10.2, 12, 10.1, 11.5, 200),
            (11.6, 12, 11.2, 11.8, 200),
            (11.8, 12.1, 11.5, 11.9, 150),
            (11.9, 12.2, 11.6, 12, 150),
            (12, 12.3, 11.7, 12.1, 150),
            (12.1, 12.4, 11.8, 12.2, 150),
            (12.2, 12.5, 11.9, 12.3, 150),
        ]
        out = {}
        for i, (o, h, l, c, v) in enumerate(rows):
            d = self.calendar[i]
            out[d] = {"open": o, "high": h, "low": l, "close": c, "volume": v,
                      "tradestatus": 1.0, "limit_up": 20.0, "limit_down": 1.0}
        return {"TEST": out}

    def test_signal_enters_next_session_and_exits_after_t_plus_one(self):
        result = run_backtest(self.bars_fixture(), self.calendar, self.fees,
                              box_days=2, contraction_pct=10, volume_multiple=1.2,
                              holding_days=1, initial_cash=100000, max_positions=1)
        self.assertGreaterEqual(len(result["trades"]), 1)
        trade = result["trades"][0]
        self.assertEqual(trade["entry_date"], self.calendar[5])
        self.assertEqual(trade["exit_date"], self.calendar[6])
        self.assertGreater(trade["holding_calendar_sessions"], 0)

    def test_close_exit_cash_is_not_used_for_same_day_open_entry(self):
        bars = self.bars_fixture()
        base = bars["TEST"]
        # A second security forms its breakout one session later. It signals
        # on the day the first position is due to exit, and must not use that
        # day's closing proceeds for an order at that same day's open.
        shifted = {}
        for i, day in enumerate(self.calendar):
            shifted[day] = {"open": 10.0, "high": 10.4, "low": 9.8,
                            "close": 10.1, "volume": 100.0, "tradestatus": 1.0,
                            "limit_up": 20.0, "limit_down": 1.0}
        for idx, source_idx in zip((1, 2, 3, 4, 5), (0, 1, 2, 3, 4)):
            source = list(base.values())[source_idx]
            shifted[self.calendar[idx]] = dict(source)
        bars["ZZZ"] = shifted
        result = run_backtest(bars, self.calendar, self.fees, box_days=2,
                              contraction_pct=10, volume_multiple=1.2,
                              holding_days=1, initial_cash=100000, max_positions=1)
        # The first trade is in TEST. ZZZ's entry is blocked at the open on
        # the same session TEST exits at the close.
        self.assertEqual(result["skipped_events"]["capacity_or_cash"], 1)
        self.assertNotIn("ZZZ", [t["code"] for t in result["trades"]])

    def test_limit_up_entry_is_skipped(self):
        bars = self.bars_fixture()
        bars["TEST"][self.calendar[5]]["open"] = 20.0
        result = run_backtest(bars, self.calendar, self.fees, box_days=2,
                              contraction_pct=10, volume_multiple=1.2,
                              holding_days=1, initial_cash=100000, max_positions=1)
        self.assertEqual(result["skipped_events"]["limit_up_entry_blocked"], 1)
        self.assertEqual(result["performance"]["completed_trades"], 0)

    def test_limit_down_exit_is_delayed(self):
        bars = self.bars_fixture()
        bars["TEST"][self.calendar[6]]["close"] = 1.0
        bars["TEST"][self.calendar[6]]["low"] = 1.0
        result = run_backtest(bars, self.calendar, self.fees, box_days=2,
                              contraction_pct=10, volume_multiple=1.2,
                              holding_days=1, initial_cash=100000, max_positions=1)
        self.assertEqual(result["skipped_events"]["limit_down_exit_delayed"], 1)
        self.assertEqual(result["performance"]["completed_trades"], 1)
        self.assertEqual(result["trades"][0]["exit_date"], self.calendar[7])

    def test_calendar_and_bars_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bars.csv"
            p.write_text("date,code,open,high,low,close,volume,tradestatus\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_bars(p, self.calendar)

    def test_duplicate_bar_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "calendar.csv"
            with p.open("w", newline="") as f:
                w = csv.writer(f); w.writerow(["date"]); w.writerow([self.calendar[0]])
            cal = read_calendar(p)
            b = Path(tmp) / "bars.csv"
            fields = ["date","code","open","high","low","close","volume","tradestatus","limit_up","limit_down"]
            with b.open("w", newline="") as f:
                w=csv.writer(f); w.writerow(fields)
                row=[cal[0],"X",10,11,9,10,100,1,11,9]
                w.writerow(row); w.writerow(row)
            with self.assertRaises(ValueError):
                read_bars(b, cal)


if __name__ == "__main__":
    unittest.main()
