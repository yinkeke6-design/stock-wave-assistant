#!/usr/bin/env python3
"""Run one fail-closed acceptance pass over all 33 registered collector domains."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, validate


def run_suite(artifact_root: Path, verify_github_runs: bool = False) -> dict:
    results = []
    for dataset_id, tier in sorted(DATASET_ACCEPTANCE_TIERS.items()):
        manifest_path = artifact_root / dataset_id / "manifest.json"
        if not manifest_path.is_file():
            results.append({
                "dataset_id": dataset_id,
                "acceptance_tier": tier,
                "status": "MISSING",
                "manifest": str(manifest_path),
                "errors": ["manifest.json not found; domain cannot pass without collector evidence"],
            })
            continue
        result = validate(manifest_path, verify_github_runs=verify_github_runs)
        # Keep the registry key stable in the report even when the manifest lies.
        declared_dataset_id = result.get("dataset_id")
        result["manifest_dataset_id"] = declared_dataset_id
        result["dataset_id"] = dataset_id
        # A directory cannot provide evidence for a different registered domain.
        if declared_dataset_id != dataset_id:
            result = {
                **result,
                "status": "BLOCKED",
                "errors": list(result.get("errors", [])) + [
                    f"manifest dataset_id mismatch: expected {dataset_id}, got {result.get('dataset_id')!r}"
                ],
            }
        if result.get("acceptance_tier") != tier:
            result = {
                **result,
                "status": "BLOCKED",
                "errors": list(result.get("errors", [])) + [
                    f"manifest acceptance_tier mismatch: registry requires {tier}"
                ],
            }
        result["manifest"] = str(manifest_path)
        results.append(result)

    counts = {state: sum(item["status"] == state for item in results)
              for state in ("PASS", "BLOCKED", "MISSING")}
    return {
        "schema": "longxing.unified-33-domain-acceptance.v1",
        "registered_domains": len(DATASET_ACCEPTANCE_TIERS),
        "counts": counts,
        "all_pass": counts["PASS"] == len(DATASET_ACCEPTANCE_TIERS),
        "results": results,
    }


def write_reports(report: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "33-domain-acceptance.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 33域统一验收报告", "",
        f"- 注册域数：{report['registered_domains']}",
        f"- PASS：{report['counts']['PASS']}",
        f"- BLOCKED：{report['counts']['BLOCKED']}",
        f"- MISSING：{report['counts']['MISSING']}",
        f"- 总门禁：{'PASS' if report['all_pass'] else 'BLOCKED'}", "",
        "| 数据域 | 等级 | 状态 | 阻断原因 |",
        "|---|---|---|---|",
    ]
    for item in report["results"]:
        reason = "；".join(item.get("errors", [])) or "—"
        lines.append(
            f"| {item['dataset_id']} | {item.get('acceptance_tier', '—')} | "
            f"{item['status']} | {reason.replace('|', '/')} |"
        )
    lines += ["", "本报告只验收已存在的本地manifest证据；缺失证据一律MISSING，不会伪造采集成功。"]
    (output_dir / "33-domain-acceptance.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, default=Path("artifacts/collectors"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/33-domain-acceptance"))
    parser.add_argument("--verify-github-runs", action="store_true")
    args = parser.parse_args()
    report = run_suite(args.artifact_root, verify_github_runs=args.verify_github_runs)
    write_reports(report, args.output_dir)
    print(json.dumps({k: report[k] for k in ("registered_domains", "counts", "all_pass")},
                     ensure_ascii=False, indent=2))
    return 0 if report["all_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
