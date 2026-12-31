import unittest
from scripts.collect_baostock_corporate_actions import build_code_year_tasks

class CorporateActionCollectorTests(unittest.TestCase):
    def test_code_year_ranges_respect_ipo_year(self):
        universe = [
            {"code": "sh.600001", "ipoDate": "1989-11-10"},
            {"code": "sz.000001", "ipoDate": "1991-04-03"},
            {"code": "bj.430001", "ipoDate": "2010-01-01"},
        ]
        selected, tasks = build_code_year_tasks(universe, 1990, 1992, 0, 1)
        self.assertEqual([x["code"] for x in selected],
                         ["bj.430001", "sh.600001", "sz.000001"])
        self.assertEqual(tasks, [
            ("sh.600001", 1990), ("sh.600001", 1991), ("sh.600001", 1992),
            ("sz.000001", 1991), ("sz.000001", 1992)
        ])

    def test_shards_are_disjoint_and_cover_universe(self):
        universe = [{"code": f"sh.{i:06d}", "ipoDate": "2000-01-01"} for i in range(11)]
        shards = [build_code_year_tasks(universe, 2000, 2001, i, 4) for i in range(4)]
        selected_codes = [x["code"] for selected, _ in shards for x in selected]
        self.assertEqual(sorted(selected_codes), sorted(x["code"] for x in universe))
        self.assertEqual(len(selected_codes), len(set(selected_codes)))
        all_tasks = [task for _, tasks in shards for task in tasks]
        self.assertEqual(len(all_tasks), 22)
        self.assertEqual(len(all_tasks), len(set(all_tasks)))

    def test_invalid_shard_rejected(self):
        with self.assertRaises(ValueError):
            build_code_year_tasks([], 2000, 2001, 4, 4)

if __name__ == "__main__":
    unittest.main()
