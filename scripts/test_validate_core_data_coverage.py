import copy, importlib.util, json, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("validator", ROOT / "scripts/validate_core_data_coverage.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

class LedgerValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = json.loads((ROOT / "data/core-data-coverage-ledger.json").read_text(encoding="utf-8"))

    def test_current_ledger_has_all_required_domains_without_claiming_completion(self):
        self.assertEqual(MODULE.validate(self.ledger), [])
        self.assertFalse(self.ledger["policy"]["live_strategy_approval"])

    def test_missing_domain_fails(self):
        data = copy.deepcopy(self.ledger)
        data["datasets"] = [x for x in data["datasets"] if x["dataset_id"] != "security_master_lifecycle"]
        self.assertTrue(any("security_master_lifecycle" in e for e in MODULE.validate(data)))

    def test_verified_with_complete_artifact_evidence_passes(self):
        data = copy.deepcopy(self.ledger)
        item = data["datasets"][0]
        item.update(status="verified", security_universe_count=5000, record_count=100000,
                    file_count=1, sha256="a" * 64, captured_at="2026-12-23T00:00:00Z",
                    actual_range="1990-01-01..2026-12-22")
        errors = MODULE.validate(data)
        self.assertTrue(any("verified" in e for e in errors) is False)

    def test_verified_missing_sha256_fails(self):
        data = copy.deepcopy(self.ledger)
        item = data["datasets"][0]
        item.update(status="verified", security_universe_count=5000, record_count=100000,
                    file_count=1, sha256=None, captured_at="2026-12-23T00:00:00Z",
                    actual_range="1990-01-01..2026-12-22")
        errors = MODULE.validate(data)
        self.assertTrue(any("verified requires sha256" in e for e in errors))

    def test_verified_rejects_zero_record_count(self):
        data = copy.deepcopy(self.ledger)
        item = data["datasets"][0]
        item.update(status="verified", security_universe_count=5000, record_count=0,
                    file_count=1, sha256="a" * 64, captured_at="2026-12-23T00:00:00Z",
                    actual_range="1990-01-01..2026-12-22")
        errors = MODULE.validate(data)
        self.assertTrue(any("positive integer record_count" in e for e in errors))

    def test_running_without_run_id_fails(self):
        data = copy.deepcopy(self.ledger)
        item = next(x for x in data["datasets"] if x["status"] == "running")
        item["run_id"] = None
        self.assertTrue(any("running requires run_id" in e for e in MODULE.validate(data)))

if __name__ == "__main__":
    unittest.main()
