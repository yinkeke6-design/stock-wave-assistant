import unittest

from scripts.validate_earnings_expectation_baseline import validate_rows


def row(**overrides):
    value = {
        "code": "600000",
        "announcement_id": "12345",
        "published_shanghai": "2024-04-10T00:00:00+08:00",
        "fiscal_period": "",
        "baseline_type": "UNKNOWN",
        "baseline_metric": "",
        "baseline_period": "",
        "baseline_accounting_basis": "",
        "baseline_low": "",
        "baseline_high": "",
        "baseline_unit": "",
        "baseline_source_title": "",
        "baseline_source_url": "",
        "baseline_published_at": "",
        "baseline_time_quality": "",
        "event_metric": "",
        "event_low": "",
        "event_high": "",
        "event_unit": "",
        "event_accounting_basis": "",
        "expectation_surprise_status": "BASELINE_UNKNOWN",
        "notes": "",
    }
    value.update(overrides)
    return value


class TestExpectationBaselineValidator(unittest.TestCase):
    def test_unknown_baseline_is_valid_and_remains_unknown(self):
        self.assertEqual(validate_rows([row()]), [])

    def test_unknown_baseline_cannot_contain_a_guess(self):
        errors = validate_rows([row(baseline_low="1000")])
        self.assertTrue(any("fabricated/populated evidence" in x for x in errors))

    def test_baseline_must_precede_event(self):
        r = row(
            baseline_type="PRIOR_COMPANY_GUIDANCE",
            expectation_surprise_status="NOT_COMPARABLE",
            baseline_metric="net_profit",
            baseline_period="2023FY",
            baseline_accounting_basis="consolidated_attributable",
            baseline_unit="CNY",
            baseline_source_title="prior guidance",
            baseline_source_url="https://example.invalid/prior-guidance",
            baseline_published_at="2024-04-10",
            baseline_time_quality="DATE_ONLY",
            notes="date is same as event; cannot prove prior publication",
        )
        errors = validate_rows([r])
        self.assertTrue(any("strictly before event date" in x for x in errors))

    def test_comparable_requires_same_period_metric_basis_and_unit(self):
        r = row(
            fiscal_period="2023FY",
            baseline_type="PRIOR_COMPANY_GUIDANCE",
            expectation_surprise_status="COMPARABLE",
            baseline_metric="net_profit",
            baseline_period="2023FY",
            baseline_accounting_basis="consolidated_attributable",
            baseline_low="100",
            baseline_high="120",
            baseline_unit="CNY_10K",
            baseline_source_title="prior guidance",
            baseline_source_url="https://example.invalid/prior-guidance",
            baseline_published_at="2024-04-01",
            baseline_time_quality="DATE_ONLY",
            event_metric="net_profit",
            event_low="130",
            event_high="150",
            event_unit="CNY_10K",
            event_accounting_basis="consolidated_attributable",
        )
        self.assertEqual(validate_rows([r]), [])

    def test_comparable_metric_mismatch_is_blocked(self):
        r = row(
            fiscal_period="2023FY",
            baseline_type="ANALYST_CONSENSUS",
            expectation_surprise_status="COMPARABLE",
            baseline_metric="net_profit",
            baseline_period="2023FY",
            baseline_accounting_basis="consolidated_attributable",
            baseline_low="100",
            baseline_high="120",
            baseline_unit="CNY_10K",
            baseline_source_title="archived consensus",
            baseline_source_url="https://example.invalid/consensus",
            baseline_published_at="2024-04-01",
            baseline_time_quality="DATE_ONLY",
            event_metric="deducted_net_profit",
            event_low="130",
            event_high="150",
            event_unit="CNY_10K",
            event_accounting_basis="consolidated_attributable",
        )
        self.assertTrue(any("baseline_metric != event_metric" in x for x in validate_rows([r])))

    def test_not_comparable_requires_reason(self):
        r = row(
            baseline_type="PRIOR_COMPANY_GUIDANCE",
            expectation_surprise_status="NOT_COMPARABLE",
            baseline_metric="net_profit",
            baseline_period="2023FY",
            baseline_accounting_basis="consolidated_attributable",
            baseline_unit="CNY_10K",
            baseline_source_title="prior guidance",
            baseline_source_url="https://example.invalid/prior-guidance",
            baseline_published_at="2024-04-01",
            baseline_time_quality="DATE_ONLY",
        )
        self.assertTrue(any("requires a reason" in x for x in validate_rows([r])))

    def test_duplicate_event_is_blocked(self):
        self.assertTrue(any("duplicate event key" in x for x in validate_rows([row(), row()])))


if __name__ == "__main__":
    unittest.main()
