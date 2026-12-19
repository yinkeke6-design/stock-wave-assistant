from __future__ import annotations

import ast
import unittest
from pathlib import Path

from mainwave.policy_events import SEED_VERIFIED_POLICIES


class PolicyEventPITDateTests(unittest.TestCase):
    def test_changdian_2014_guideline_uses_its_actual_publication_date(self):
        event = next(
            item for item in SEED_VERIFIED_POLICIES
            if item.get("event_id") == "EVENT-20140626-IC-GUIDELINE"
        )
        self.assertEqual(event["published_date"], "2014-06-26")
        self.assertEqual(event["event_occurred_date"], "2014-06-26")
        self.assertIn("2014-09-24", event["pit_note"])
        self.assertIn("2014-10-14", event["pit_note"])

    def test_changdian_pipeline_case_uses_policy_publication_asof_date(self):
        source = Path(__file__).with_name("run_mainwave_pipeline.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        cases = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets = node.targets
                value = node.value
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
                value = node.value
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id in {"STAGE1_CASES", "STAGE2_CASES"}:
                    cases[target.id] = ast.literal_eval(value)
        for case_name in ("STAGE1_CASES", "STAGE2_CASES"):
            changdian = next(item for item in cases[case_name] if item["code"] == "sh.600584")
            self.assertEqual(changdian["event_id"], "EVENT-20140626-IC-GUIDELINE")
            self.assertEqual(changdian["event_date"], "2014-06-26")

    def test_later_fund_signing_is_not_claimed_public_by_2014_09_24(self):
        event = next(
            item for item in SEED_VERIFIED_POLICIES
            if item.get("event_id") == "EVENT-20140626-IC-GUIDELINE"
        )
        # The 9/24 signing and its 10/14-15 public reporting are distinct
        # from the 6/26 guideline publication; do not collapse them.
        self.assertNotEqual(event["event_occurred_date"], "2014-09-24")
        self.assertNotIn("发起人协议签署", event["title"])


if __name__ == "__main__":
    unittest.main()
