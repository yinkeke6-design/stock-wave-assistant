import re
from pathlib import Path

from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "docs" / "33-COLLECTOR-ACCEPTANCE-CONTRACT.md"


def test_fixed_registry_contains_exactly_33_unique_domains():
    assert len(DATASET_ACCEPTANCE_TIERS) == 33
    assert len(set(DATASET_ACCEPTANCE_TIERS)) == 33
    assert set(DATASET_ACCEPTANCE_TIERS.values()) == {
        "T1_CORE_FACTS",
        "T2_CORPORATE_CONTEXT",
        "T3_MARKET_AUXILIARY",
    }


def test_fixed_registry_tier_counts_match_contract():
    counts = {
        tier: sum(1 for value in DATASET_ACCEPTANCE_TIERS.values() if value == tier)
        for tier in set(DATASET_ACCEPTANCE_TIERS.values())
    }
    assert counts == {
        "T1_CORE_FACTS": 12,
        "T2_CORPORATE_CONTEXT": 15,
        "T3_MARKET_AUXILIARY": 6,
    }


def test_contract_document_lists_every_registered_domain_once():
    document = CONTRACT.read_text(encoding="utf-8")
    documented = re.findall(r"(?m)^- ([a-z][a-z0-9_]+)$", document)
    assert len(documented) == 33
    assert len(set(documented)) == 33
    assert set(documented) == set(DATASET_ACCEPTANCE_TIERS)
