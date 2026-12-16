#!/usr/bin/env python3
"""Verify both workflows consume the exact pinned historical data artifacts."""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def fetch_artifact(repo: str, run_id: str, name: str, token: str) -> dict:
    url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "stock-wave-assistant-dataset-manifest",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"GitHub artifact metadata request failed: HTTP {exc.code}") from exc
    matches = [item for item in payload.get("artifacts", []) if item.get("name") == name]
    if len(matches) != 1:
        raise SystemExit(f"Expected exactly one artifact named {name!r} in run {run_id}; found {len(matches)}")
    item = matches[0]
    if item.get("expired"):
        raise SystemExit(f"Pinned artifact {name!r} in run {run_id} has expired")
    return item


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--market-run-id", required=True)
    parser.add_argument("--industry-run-id", required=True)
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        raise SystemExit("GITHUB_TOKEN/GH_TOKEN and GITHUB_REPOSITORY are required")

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    expected = (
        ("market", args.market_run_id, "baostock-full-dataset"),
        ("industry", args.industry_run_id, "baostock-industry-history"),
    )
    verified = {}
    for key, run_id, artifact_name in expected:
        pinned = manifest[key]
        if str(pinned["source_workflow_run_id"]) != str(run_id):
            raise SystemExit(
                f"{key} source run mismatch: workflow requested {run_id}, "
                f"manifest pins {pinned['source_workflow_run_id']}"
            )
        item = fetch_artifact(repo, str(run_id), artifact_name, token)
        actual = {
            "artifact_id": str(item["id"]),
            "archive_sha256": str(item.get("digest") or "").removeprefix("sha256:"),
            "size_bytes": int(item["size_in_bytes"]),
        }
        for field in ("artifact_id", "archive_sha256", "size_bytes"):
            if str(actual[field]) != str(pinned[field]):
                raise SystemExit(
                    f"{key} artifact {field} mismatch: actual={actual[field]!r}, "
                    f"manifest={pinned[field]!r}"
                )
        verified[key] = actual

    print(json.dumps({
        "status": "PINNED_SOURCE_ARTIFACTS_VERIFIED",
        "manifest": str(args.manifest),
        "market": verified["market"],
        "industry": verified["industry"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
