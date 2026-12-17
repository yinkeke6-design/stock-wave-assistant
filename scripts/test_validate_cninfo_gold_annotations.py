import unittest

from scripts.validate_cninfo_gold_annotations import validate_rows


def row(**overrides):
    value = {
        "kind": "BID_WIN",
        "semantic_stage_gold": "",
        "economic_materiality_gold": "",
        "amount_gold": "",
        "counterparty_gold": "",
        "profit_impact_gold": "",
        "evidence_page": "",
        "evidence_quote": "",
        "reviewer_1": "",
        "reviewer_2": "",
        "adjudication": "",
        "notes": "",
    }
    value.update(overrides)
    return value


def annotated(**overrides):
    value = row(
        semantic_stage_gold="PREQUALIFIED_CANDIDATE",
        economic_materiality_gold="MEDIUM",
        evidence_page="1",
        evidence_quote="被确定为第一中标候选人",
        reviewer_1="reviewer-a",
        reviewer_2="reviewer-b",
        adjudication="PREQUALIFIED_CANDIDATE",
        notes="公告正文确认处于候选人阶段，尚未构成正式中标。",
    )
    value.update(overrides)
    return value


class TestCNINFOGoldAnnotationValidator(unittest.TestCase):
    def test_blank_queue_row_is_allowed(self):
        self.assertEqual(validate_rows([row()]), [])

    def test_valid_dual_review_annotation(self):
        self.assertEqual(validate_rows([annotated()]), [])

    def test_invalid_label_for_category_is_blocked(self):
        errors = validate_rows([annotated(semantic_stage_gold="FIRST_FORECAST")])
        self.assertTrue(any("invalid semantic_stage_gold" in x for x in errors))

    def test_missing_quote_is_blocked(self):
        errors = validate_rows([annotated(evidence_quote="")])
        self.assertTrue(any("missing evidence_quote" in x for x in errors))

    def test_page_must_be_positive_integer(self):
        errors = validate_rows([annotated(evidence_page="0")])
        self.assertTrue(any("positive integer" in x for x in errors))

    def test_short_quote_is_blocked(self):
        errors = validate_rows([annotated(evidence_quote="中标")])
        self.assertTrue(any("too short" in x for x in errors))

    def test_same_reviewer_requires_documented_blind_second_pass(self):
        errors = validate_rows([annotated(reviewer_2="reviewer-a", notes="same-reviewer; delayed blind second pass")])
        self.assertEqual(errors, [])

    def test_same_reviewer_without_protocol_is_blocked(self):
        errors = validate_rows([annotated(reviewer_2="reviewer-a")])
        self.assertTrue(any("same reviewer" in x for x in errors))

    def test_adjudication_must_be_controlled_and_match_final_label(self):
        bad_value = validate_rows([annotated(adjudication="APPROVED", notes="reviewed")])
        mismatch = validate_rows([annotated(adjudication="FORMAL_AWARD_NOTICE", notes="reviewed")])
        self.assertTrue(any("controlled semantic label" in x for x in bad_value))
        self.assertTrue(any("must match" in x for x in mismatch))

    def test_adjudication_requires_rationale(self):
        errors = validate_rows([annotated(notes="")])
        self.assertTrue(any("written rationale" in x for x in errors))

    def test_duplicate_event_identity_is_blocked(self):
        event = annotated(code="600728", announcement_id="1202358885")
        errors = validate_rows([event, dict(event)])
        self.assertTrue(any("duplicate code/announcement_id" in x for x in errors))

    def test_missing_second_reviewer_requires_same_reviewer_protocol(self):
        errors = validate_rows([annotated(reviewer_2="", notes="")])
        self.assertTrue(any("reviewer_2 required" in x for x in errors))


if __name__ == "__main__":
    unittest.main()
