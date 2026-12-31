from scripts.verify_33_domain_collector_registry import validate_registry

def test_all_33_domains_are_bound_to_collector_entrypoints_and_tests():
    result = validate_registry()
    assert result["ok"], result["errors"]
    assert result["domain_count"] == 33
    assert result["tier_counts"] == {
        "T1_CORE_FACTS": 12,
        "T2_CORPORATE_CONTEXT": 15,
        "T3_MARKET_AUXILIARY": 6,
    }
    assert len(result["collector_pull_requests"]) == 29
