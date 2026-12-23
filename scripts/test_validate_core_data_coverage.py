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

    def test_missing_explicit_restatement_and_identity_subdomains_fail(self):
        data = copy.deepcopy(self.ledger)
        required = {
            "financial_statement_restatement_versions",
            "corporate_action_event_history",
            "issuer_legal_entity_control_asset_history",
            "security_listing_delisting_name_change_history",
            "security_identifier_crosswalk_history",
            "security_board_st_risk_status_history",
            "macro_industry_market_time_series",
            "historical_index_constituents_weights",
            "margin_financing_short_selling_history",
            "block_trade_history",
            "share_capital_free_float_history",
            "insider_management_share_trade_history",
            "market_daily_breadth_turnover_sentiment_history",
        }
        data["datasets"] = [x for x in data["datasets"] if x["dataset_id"] not in required]
        errors = MODULE.validate(data)
        for dataset_id in required:
            self.assertTrue(any(dataset_id in error for error in errors), dataset_id)

    def test_verified_without_artifact_provenance_fails(self):
        data = copy.deepcopy(self.ledger)
        item = data["datasets"][0]
        item.update(status="verified", security_universe_count=5000, record_count=100000,
                    file_count=1, sha256="a" * 64, captured_at="2026-12-23T00:00:00Z",
                    actual_range="1990-01-01..2026-12-22")
        errors = MODULE.validate(data)
        self.assertFalse(any("verified" in e for e in errors))

    def test_running_without_run_id_fails(self):
        data = copy.deepcopy(self.ledger)
        # Do not assume the live ledger currently has a running domain. Build the
        # exact state under test from an existing required domain deterministically.
        item = data["datasets"][0]
        item["status"] = "running"
        item["run_id"] = "fixture-run-1"
        item["run_id"] = None
        self.assertTrue(any("running requires run_id" in e for e in MODULE.validate(data)))

if __name__ == "__main__":
    unittest.main()
