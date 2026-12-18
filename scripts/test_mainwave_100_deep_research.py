"""Unit tests for repeated-event retention in the 100-security discovery pass."""
import unittest
from scripts.mainwave_100_deep_research import select_cooldown_rows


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
        self.assertEqual(selected,[("A",500),("B",10),("A",620)])

    def test_empty_rows(self):
        self.assertEqual(select_cooldown_rows([],0,1,120),[])


if __name__=="__main__":
    unittest.main()
