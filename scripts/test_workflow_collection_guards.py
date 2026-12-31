from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


class WorkflowGovernanceTests(unittest.TestCase):
    def test_no_workflow_writes_directly_to_main(self):
        offenders = []
        for path in sorted(WORKFLOWS.glob("*.yml")):
            source = path.read_text(encoding="utf-8")
            if re.search(r"git\s+push\s+origin\s+HEAD:main\b", source):
                offenders.append(path.name)
            if re.search(r"(?m)^\s*(?:contents|pages|id-token):\s*write\s*$", source):
                offenders.append(path.name + " (write permission)")
        self.assertEqual(offenders, [], "Workflows must publish artifacts, not mutate main: " + ", ".join(offenders))

    def test_full_history_batch_requires_explicit_33_of_33_gate(self):
        source = (WORKFLOWS / "historical-data-audit.yml").read_text(encoding="utf-8")
        self.assertIn("full-history-gate:", source)
        self.assertIn("needs: full-history-gate", source)
        self.assertIn("LONGXING_33_DOMAIN_CONTRACT_STATUS", source)
        self.assertIn("PASS_33_OF_33", source)
        self.assertIn('FULL_HISTORY_BATCH_ENABLED: "false"', source)
        self.assertNotIn('cron: "0 17 * * 0"', source)

    def test_industry_history_batch_is_manual_and_gated(self):
        source = (WORKFLOWS / "historical-industry-snapshots.yml").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^\s*push:")
        self.assertIn("contract_gate:", source)
        self.assertIn("PASS_33_OF_33", source)
        self.assertIn('FULL_HISTORY_BATCH_ENABLED: "false"', source)
        self.assertIn("if: github.event_name == 'workflow_dispatch'", source)
        self.assertNotIn("git push origin HEAD:main", source)

    def test_generated_reports_remain_artifact_only(self):
        names = [
            "compact-pages-backtest-report.yml",
            "historical-strategy-backtest.yml",
            "industry-leadership-research.yml",
            "market-news-archive.yml",
            "price-volume-discovery.yml",
            "stock-selection-research.yml",
        ]
        for name in names:
            source = (WORKFLOWS / name).read_text(encoding="utf-8")
            self.assertIn("actions/upload-artifact@v4", source, name)
            self.assertNotRegex(source, r"git\s+push\s+origin\s+HEAD:main\b", name)


if __name__ == "__main__":
    unittest.main()
