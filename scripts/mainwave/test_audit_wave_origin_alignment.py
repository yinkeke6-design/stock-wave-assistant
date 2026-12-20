import unittest
from audit_wave_origin_alignment import audit_scan, segment_waves


def make_row(day, close, candidate=False, route=False, kinds=None):
    return {"date": f"2020-01-{day:02d}", "close": close,
            "unified_mainwave_observation": {
                "candidate": candidate, "launch_point_candidate": route,
                "qualified_mainwave_types": kinds or []}}


class WaveOriginAuditTests(unittest.TestCase):
    def test_retrospective_wave_and_pre_anchor_candidate(self):
        rows = [make_row(i, p, candidate=(i == 2))
                for i, p in enumerate([100, 90, 92, 100, 115, 130, 145, 110], 1)]
        scan = {"daily_states": rows}
        result = audit_scan(scan, advance_pct=40, reversal_pct=20, radius=3)
        self.assertTrue(result["research_only"])
        self.assertEqual(result["wave_count"], 1)
        self.assertEqual(result["waves"][0]["first_candidate_alignment"], "PRE_ANCHOR")

    def test_route_and_driver_are_reported_separately(self):
        rows = [make_row(i, p, route=(i == 3),
                         kinds=["TECHNICAL_BREAKTHROUGH"] if i == 3 else [])
                for i, p in enumerate([100, 90, 92, 95, 115, 135, 145, 115], 1)]
        result = audit_scan({"daily_states": rows}, advance_pct=40,
                            reversal_pct=20, radius=3)
        wave = result["waves"][0]
        self.assertEqual(wave["first_route_alignment"], "POST_ANCHOR")
        self.assertEqual(wave["qualified_driver_observations"][0]["type"],
                         "TECHNICAL_BREAKTHROUGH")


if __name__ == "__main__":
    unittest.main()
