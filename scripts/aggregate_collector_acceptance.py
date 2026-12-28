#!/usr/bin/env python3
"""Aggregate per-domain CONTRACT-v2 manifests into a fail-closed 33-domain report.

Expected layout: <artifact-root>/<dataset_id>/manifest.json. The validator remains
read-only; missing domains are NOT_RUN and malformed/duplicate domains are BLOCKED.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

try:  # support both direct script execution and package-style test imports\n    from .validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, validate\nexcept ImportError:  # pragma: no cover - exercised by the CLI entrypoint\n    from validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, validate


def aggregate(root: Path, *, verify_github_runs: bool = True,
              repository: str | None = None, token: str | None = None) -> dict[str, Any]:
    root = root.resolve()
    manifests = sorted(root.rglob("manifest.json")) if root.exists() else []
    found: dict[str, list[Path]] = {}
    unknown: list[str] = []
    for path in manifests:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # Keep unreadable manifests visible in the report.
            unknown.append(str(path.relative_to(root)))
            continue
        dataset_id = payload.get("dataset_id") if isinstance(payload, dict) else None
        if not isinstance(dataset_id, str) or dataset_id not in DATASET_ACCEPTANCE_TIERS:
            unknown.append(str(path.relative_to(root)))
            continue
        found.setdefault(dataset_id, []).append(path)

    domains = []
    for dataset_id, tier in DATASET_ACCEPTANCE_TIERS.items():
        paths = found.get(dataset_id, [])
        if not paths:
            domains.append({"dataset_id": dataset_id, "acceptance_tier": tier,
                            "status": "NOT_RUN", "manifest_count": 0,
                            "errors": ["no manifest.json found for this registered domain"]})
        elif len(paths) > 1:
            domains.append({"dataset_id": dataset_id, "acceptance_tier": tier,
                            "status": "BLOCKED", "manifest_count": len(paths),
                            "errors": ["multiple manifests found for the same dataset_id; select one authoritative run"]})
        else:
            result = validate(paths[0], verify_github_runs=verify_github_runs,
                              repository=repository, token=token)
            domains.append({"dataset_id": dataset_id, "acceptance_tier": tier,
                            "status": result.get("status", "BLOCKED"),
                            "manifest": str(paths[0].relative_to(root)),
                            "manifest_count": 1, "errors": result.get("errors", [])})

    if unknown:
        domains.append({"dataset_id": "__UNREGISTERED_OR_UNREADABLE_MANIFESTS__",
                        "acceptance_tier": None, "status": "BLOCKED",
                        "manifest_count": len(unknown), "manifests": unknown,
                        "errors": ["manifest is unreadable or dataset_id is not in the fixed 33-domain registry"]})

    counts = {status: sum(1 for item in domains if item["status"] == status)
              for status in ("PASS", "BLOCKED", "NOT_RUN")}
    return {"schema": "longxing.collector-acceptance-summary.v1",
            "registered_domain_count": len(DATASET_ACCEPTANCE_TIERS),
            "reported_domain_count": len(domains),
            "counts": counts, "all_registered_domains_pass": counts["PASS"] == 33
            and counts["BLOCKED"] == 0 and counts["NOT_RUN"] == 0
            and not unknown, "domains": domains}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact_root", type=Path)
    parser.add_argument("--skip-github-run-verification", action="store_true",
                        help="offline/local diagnostics only; not an acceptance result")
    args = parser.parse_args()
    result = aggregate(args.artifact_root,
                       verify_github_runs=not args.skip_github_run_verification)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["all_registered_domains_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
