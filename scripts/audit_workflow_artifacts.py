#!/usr/bin/env python3
"""Inventory historical data workflow runs and artifacts without claiming coverage.

The report deliberately separates workflow job completion, artifact presence, and
shard-artifact counts. It never upgrades a dataset to complete or PIT-ready.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_TERMS = (
    "announcement", "cninfo", "baostock", "financial", "industry",
    "classification", "event candidate", "d4-d8", "historical data",
)
SHARD_PATTERNS = {
    "announcements": re.compile(r"company-announcements-shard-\d+"),
    "market": re.compile(r"baostock-audit-shard-\d+"),
    "financial": re.compile(r"(?:financial-statements|dossier-d2-financial)-shard-\d+"),
    "domain_event_candidates": re.compile(r"domain-event-candidates-shard-\d+"),
    "industry": re.compile(r"baostock-industry-shard-\d+"),
}
EXPECTED_SHARDS = {
    "announcements": 20,
    "market": 20,
    "financial": 8,
    "domain_event_candidates": 8,
    "industry": 4,
}


def api_get(base: str, path: str, token: str, retries: int = 3):
    url = base.rstrip("/") + path
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "longxing-artifact-inventory",
    }
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=45) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429, 500, 502, 503, 504) and attempt + 1 < retries:
                time.sleep(2 ** attempt)
                continue
            raise


def paginate(base: str, path: str, token: str, max_pages: int = 100):
    rows = []
    truncated = False
    for page in range(1, max_pages + 1):
        sep = "&" if "?" in path else "?"
        batch = api_get(base, f"{path}{sep}per_page=100&page={page}", token)
        if isinstance(batch, dict):
            batch = batch.get("workflow_runs", batch.get("artifacts", batch.get("jobs", [])))
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < 100:
            break
        if page == max_pages:
            truncated = True
    return rows, truncated


def family_for(run: dict, artifact_names: list[str]) -> list[str]:
    haystack = " ".join([
        str(run.get("name", "")),
        str(run.get("display_title", "")),
        *artifact_names,
    ]).lower()
    families = []
    if "announcement" in haystack or "cninfo" in haystack:
        families.append("announcements")
    if "baostock" in haystack or "historical a-share data" in haystack:
        families.append("market")
    if "financial" in haystack or "d2" in haystack:
        families.append("financial")
    if "domain-event" in haystack or "event candidate" in haystack or "d4-d8" in haystack:
        families.append("domain_event_candidates")
    if "industry" in haystack or "classification" in haystack:
        families.append("industry")
    return sorted(set(families))


def build_inventory(runs: list[dict], artifacts: list[dict], generated_at: str):
    run_by_id = {str(r.get("id")): r for r in runs}
    artifact_groups = defaultdict(list)
    for artifact in artifacts:
        run_id = artifact.get("workflow_run", {}).get("id")
        if run_id is not None:
            artifact_groups[str(run_id)].append(artifact)

    rows = []
    findings = []
    for run_id, run in run_by_id.items():
        related_artifacts = artifact_groups.get(run_id, [])
        names = sorted(a.get("name", "") for a in related_artifacts)
        live_names = sorted(a.get("name", "") for a in related_artifacts if not a.get("expired", False))
        families = family_for(run, names)
        if not families:
            continue
        shard_counts = {}
        for family, pattern in SHARD_PATTERNS.items():
            if family not in families:
                continue
            shard_ids = set()
            for name in live_names:
                match = pattern.search(name)
                if match:
                    shard_ids.add(match.group(0))
            shard_counts[family] = len(shard_ids)
        row = {
            "run_id": int(run_id),
            "workflow": run.get("name"),
            "display_title": run.get("display_title"),
            "event": run.get("event"),
            "branch": run.get("head_branch"),
            "head_sha": run.get("head_sha"),
            "status": run.get("status"),
            "conclusion": run.get("conclusion"),
            "created_at": run.get("created_at"),
            "html_url": run.get("html_url"),
            "families": families,
            "artifact_count": len(related_artifacts),
            "unexpired_artifact_count": sum(not a.get("expired", False) for a in related_artifacts),
            "expired_artifact_count": sum(bool(a.get("expired", False)) for a in related_artifacts),
            "artifact_bytes": sum(int(a.get("size_in_bytes", 0) or 0) for a in related_artifacts),
            "shard_artifact_counts": shard_counts,
            "artifact_names": names,
            "job_counts": None,
        }
        rows.append(row)
        if run.get("status") == "completed" and run.get("conclusion") != "success":
            findings.append({
                "severity": "warning", "kind": "data_workflow_non_success",
                "run_id": int(run_id), "conclusion": run.get("conclusion"),
                "artifact_count": len(related_artifacts),
            })
        if run.get("event") != "pull_request" and run.get("status") == "completed" and not related_artifacts:
            findings.append({
                "severity": "warning", "kind": "completed_data_run_without_artifacts",
                "run_id": int(run_id), "workflow": run.get("name"),
            })
        for family, count in shard_counts.items():
            expected = EXPECTED_SHARDS.get(family)
            if run.get("event") != "pull_request" and run.get("status") == "completed" and expected and count < expected and "smoke" not in str(run.get("display_title", "")).lower():
                findings.append({
                    "severity": "warning", "kind": "shard_artifact_set_incomplete",
                    "run_id": int(run_id), "family": family,
                    "observed_shard_artifacts": count, "expected_shards": expected,
                })
    rows.sort(key=lambda x: (x.get("created_at") or "", x["run_id"]), reverse=True)
    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "repository": os.environ.get("GH_REPOSITORY"),
        "policy": {
            "artifact_presence_is_not_coverage_proof": True,
            "successful_workflow_is_not_pit_proof": True,
            "no_dataset_or_strategy_is_auto_approved": True,
        },
        "pagination": {"runs_truncated": False, "artifacts_truncated": False},
        "summary": {
            "data_related_run_count": len(rows),
            "runs_with_artifacts": sum(r["artifact_count"] > 0 for r in rows),
            "artifact_count": sum(r["artifact_count"] for r in rows),
            "non_success_completed_runs": sum(r["status"] == "completed" and r["conclusion"] not in ("success", "skipped") for r in rows),
            "warning_count": len(findings),
            "coverage_claimed_complete": False,
            "strategy_live_approval": False,
        },
        "runs": rows,
        "findings": findings,
    }


def main():
    repo = os.environ["GH_REPOSITORY"]
    token = os.environ["GH_TOKEN"]
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com") + f"/repos/{repo}"
    runs, runs_truncated = paginate(base, "/actions/runs", token)
    artifacts, artifacts_truncated = paginate(base, "/actions/artifacts", token)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=90)
    runs = [
        r for r in runs
        if r.get("created_at") and datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= cutoff
    ]
    report = build_inventory(runs, artifacts, now.isoformat())
    report["pagination"] = {
        "runs_truncated": runs_truncated,
        "artifacts_truncated": artifacts_truncated,
    }
    for row in report["runs"]:
        jobs, jobs_truncated = paginate(
            base, f"/actions/runs/{row['run_id']}/jobs", token, max_pages=5
        )
        status_counts = Counter(job.get("status", "unknown") for job in jobs)
        conclusion_counts = Counter(
            job.get("conclusion") or "none" for job in jobs
        )
        row["job_counts"] = {
            "total": len(jobs),
            "status": dict(status_counts),
            "conclusion": dict(conclusion_counts),
            "pagination_truncated": jobs_truncated,
        }
        if jobs_truncated:
            report["findings"].append({
                "severity": "error", "kind": "job_pagination_truncated",
                "run_id": row["run_id"],
                "message": "Job list exceeded the audit pagination limit.",
            })
    if runs_truncated or artifacts_truncated:
        report["findings"].append({
            "severity": "error", "kind": "inventory_pagination_truncated",
            "message": "The API page limit was reached; inventory is incomplete and must not be treated as exhaustive.",
        })
        report["summary"]["warning_count"] = len(report["findings"])
    out = Path(os.environ.get("ARTIFACT_INVENTORY_OUTPUT", "nightly-audit/artifact-inventory.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(f"Artifact inventory written to {out}")


if __name__ == "__main__":
    main()
