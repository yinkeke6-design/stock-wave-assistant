#!/usr/bin/env python3
"""Validate the static 33-domain -> collector PR/entrypoint integration registry."""
from __future__ import annotations
import json
from pathlib import Path
from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS

REGISTRY = Path("data/research/33-domain-collector-integration-registry.json")

def validate_registry(path: Path = REGISTRY) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get("items")
    errors: list[str] = []
    if payload.get("schema") != "longxing.33-domain-collector-integration-registry.v1":
        errors.append("unsupported registry schema")
    if not isinstance(items, list):
        raise ValueError("registry items must be a list")
    ids = [item.get("dataset_id") for item in items if isinstance(item, dict)]
    if len(items) != 33 or len(ids) != 33 or len(set(ids)) != 33:
        errors.append(f"registry must contain 33 unique domains; got {len(set(ids))}")
    if set(ids) != set(DATASET_ACCEPTANCE_TIERS):
        errors.append("registry dataset IDs do not exactly match the fixed acceptance registry")
    expected_counts = {"T1_CORE_FACTS": 12, "T2_CORPORATE_CONTEXT": 15, "T3_MARKET_AUXILIARY": 6}
    counts = {tier: 0 for tier in expected_counts}
    pull_requests: set[int] = set()
    for item in items:
        dataset_id = item.get("dataset_id")
        tier = item.get("acceptance_tier")
        if tier != DATASET_ACCEPTANCE_TIERS.get(dataset_id):
            errors.append(f"{dataset_id}: tier mismatch")
        if tier in counts:
            counts[tier] += 1
        collectors = item.get("collectors")
        if not isinstance(collectors, list) or not collectors:
            errors.append(f"{dataset_id}: no collector binding")
            continue
        for collector in collectors:
            pr = collector.get("pull_request")
            entrypoint = collector.get("entrypoint")
            test = collector.get("test")
            if not isinstance(pr, int) or pr <= 0:
                errors.append(f"{dataset_id}: invalid collector PR")
            else:
                pull_requests.add(pr)
            if not isinstance(entrypoint, str) or not entrypoint.startswith("scripts/") or not entrypoint.endswith(".py"):
                errors.append(f"{dataset_id}: invalid collector entrypoint")
            if not isinstance(test, str) or not (test.startswith("tests/") or test.startswith("scripts/")) or not test.endswith(".py"):
                errors.append(f"{dataset_id}: invalid regression test path")
    if counts != expected_counts:
        errors.append(f"tier counts mismatch: {counts}")
    return {"ok": not errors, "domain_count": len(items), "tier_counts": counts,
            "collector_pull_requests": sorted(pull_requests), "errors": errors}

if __name__ == "__main__":
    result = validate_registry()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
