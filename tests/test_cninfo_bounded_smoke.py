import json
from pathlib import Path
from scripts.cninfo_bounded_smoke import CANDIDATE_TERMS


def test_candidate_terms_are_event_evidence_not_publish_time_semantics():
    assert "停牌" in CANDIDATE_TERMS
    assert "复牌" in CANDIDATE_TERMS
    # The live smoke manifest must keep strict PIT disabled; title keywords alone
    # cannot establish an event date or first-publication timestamp.
