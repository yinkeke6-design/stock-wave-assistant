#!/usr/bin/env python3
"""Regression tests: issuer announcement titles alone are not beneficiary proof."""
# Kept in the dedicated evidence-gate CI path.
from __future__ import annotations

import unittest

from mainwave.beneficiary_evidence import _classify_beneficiary_evidence


class BeneficiaryEvidenceClassificationTests(unittest.TestCase):
    def test_keyword_announcement_title_and_periodic_report_do_not_prove_direct_business(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=False,
            has_filing_kw_match=True,
            has_fulltext_body_match=False,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("PRODUCT_TECH_RELATED", "C_PARTIAL"))

    def test_dated_report_body_keyword_match_can_support_direct_business(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=True,
            has_filing_kw_match=False,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("DIRECT_BUSINESS", "B_AUTHORITATIVE"))

    def test_order_requires_verified_order_context(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=True,
            has_periodic_report_pit=False,
            has_periodic_report_body_match=False,
            has_filing_kw_match=True,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("DISCLOSED_ORDER", "B_AUTHORITATIVE"))


    def test_nonperiodic_filing_body_match_is_not_upgraded_by_unrelated_periodic_report(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False,
            matched_revenue_pct=0.0,
            has_order_or_project_match=False,
            has_periodic_report_pit=True,
            has_periodic_report_body_match=False,
            has_filing_kw_match=True,
            has_fulltext_body_match=True,
            has_profile_kw_match=False,
        )
        self.assertEqual((status, grade), ("PRODUCT_TECH_RELATED", "C_PARTIAL"))



if __name__ == "__main__":
    unittest.main(verbosity=2)
