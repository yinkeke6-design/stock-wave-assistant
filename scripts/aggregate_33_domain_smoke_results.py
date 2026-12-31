#!/usr/bin/env python3
"""Roll up per-collector bounded source smoke evidence to all 33 dataset IDs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ACQUIRED = {"ACQUIRED_BOUNDED_SAMPLE"}
PARTIAL = {"BOUNDED_PARTIAL"}
SUPERSEDED = {"SKIPPED_SUPERSEDED"}
SMOKE_STATUSES = ACQUIRED | PARTIAL | SUPERSEDED | {
    "EMPTY_UNVERIFIED",
    "SKIPPED_NO_BOUNDED_ADAPTER",
    "SOURCE_OR_COLLECTOR_BLOCKED",
    "SOURCE_ERROR",
    "TIMEOUT",
    "HARNESS_ERROR",
    "NO_MANIFEST_CREATED",
    "NO_ROWS_OR_UNKNOWN",
}


def _dataset_ids(payload: dict) -> set[str]:
    values = payload.get("dataset_ids")
    if values is None and payload.get("dataset_id"):
        values = [payload["dataset_id"]]
    if not isinstance(values, list):
        return set()
    return {value for value in values if isinstance(value, str) and value}


def _is_smoke_result(payload: object) -> bool:
    """Exclude raw collector rows/manifests; only the harness result is smoke evidence."""
    return (
        isinstance(payload, dict)
        and payload.get("schema") == "longxing.bounded-source-smoke.v1"
        and payload.get("evidence_type") == "bounded_source_smoke_only"
        and isinstance(payload.get("pull_request"), int)
        and not isinstance(payload.get("pull_request"), bool)
        and payload.get("status") in SMOKE_STATUSES
        and bool(_dataset_ids(payload))
    )


def aggregate(registry_path: Path, results_root: Path) -> dict:
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    results = []
    # The artifact tree contains thousands of raw rows and manifests as well as
    # one smoke-result.json per collector PR. Never mistake a data row for a
    # probe result merely because it contains dataset_id or status-like fields.
    for path in sorted(results_root.rglob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not _is_smoke_result(payload):
            continue
        payload["result_file"] = str(path)
        results.append(payload)

    by_domain = []
    for item in registry["items"]:
        dataset_id = item["dataset_id"]
        collector_prs = {c["pull_request"] for c in item["collectors"]}
        relevant = [
            r for r in results
            if dataset_id in _dataset_ids(r)
            and r.get("pull_request") in collector_prs
            and r.get("status") not in SUPERSEDED
        ]
        acquired = [r for r in relevant if r.get("status") in ACQUIRED]
        partial = [r for r in relevant if r.get("status") in PARTIAL]
        blocked = [r for r in relevant
                   if r.get("status") not in ACQUIRED and r.get("status") not in PARTIAL]
        if partial or (acquired and blocked):
            state = "BOUNDED_PARTIAL"
        elif acquired:
            state = "ACQUIRED_BOUNDED_SAMPLE"
        elif any(r.get("status") == "SKIPPED_NO_BOUNDED_ADAPTER" for r in relevant):
            state = "NO_BOUNDED_ADAPTER"
        elif any(r.get("status") == "EMPTY_UNVERIFIED" for r in relevant):
            state = "EMPTY_UNVERIFIED"
        elif relevant:
            state = "SOURCE_OR_COLLECTOR_BLOCKED"
        else:
            state = "MISSING_SMOKE_EVIDENCE"
        row_counts = [
            r.get("sample_row_count", 0) for r in acquired + partial
            if isinstance(r.get("sample_row_count", 0), int)
            and not isinstance(r.get("sample_row_count", 0), bool)
        ]
        by_domain.append({
            "dataset_id": dataset_id,
            "acceptance_tier": item["acceptance_tier"],
            "smoke_status": state,
            "collector_prs": sorted(collector_prs),
            "evidence_prs": sorted({r["pull_request"] for r in relevant}),
            "sample_rows": max(row_counts or [0]),
            "evidence_files": [r.get("result_file") for r in relevant],
            "blocked_evidence_count": len(blocked),
        })
    states = (
        "ACQUIRED_BOUNDED_SAMPLE", "BOUNDED_PARTIAL", "EMPTY_UNVERIFIED",
        "NO_BOUNDED_ADAPTER", "SOURCE_OR_COLLECTOR_BLOCKED", "MISSING_SMOKE_EVIDENCE",
    )
    counts = {state: sum(x["smoke_status"] == state for x in by_domain) for state in states}
    return {
        "schema": "longxing.33-domain-bounded-smoke-rollup.v4",
        "registered_domains": len(by_domain),
        "collector_pr_count": len({c["pull_request"] for x in registry["items"] for c in x["collectors"]}),
        "smoke_result_count": len(results),
        "counts": counts,
        "all_33_have_bounded_sample": len(by_domain) == 33 and all(
            x["sample_rows"] > 0 and x["smoke_status"] in (ACQUIRED | PARTIAL)
            for x in by_domain
        ),
        "contract_pass_count": 0,
        "contract_note": "Bounded source smoke never counts as CONTRACT-v2 domain acceptance.",
        "results": by_domain,
        "raw_smoke_results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=Path("data/research/33-domain-collector-integration-registry.json"))
    parser.add_argument("--results-root", type=Path, default=Path("reports/bounded-smoke"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/33-domain-bounded-smoke"))
    args = parser.parse_args()
    report = aggregate(args.registry, args.results_root)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "33-domain-bounded-smoke.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 33域有界真实源探针汇总", "",
        f"- 注册域：{report['registered_domains']}",
        f"- 采集器PR：{report['collector_pr_count']}",
        f"- 探针结果：{report['smoke_result_count']}",
        f"- 有界样本已获取：{report['counts']['ACQUIRED_BOUNDED_SAMPLE']}",
        f"- 33域均取得有界样本：{'是' if report['all_33_have_bounded_sample'] else '否'}",
        f"- 有界样本部分完成：{report['counts']['BOUNDED_PARTIAL']}",
        f"- 空响应未核实：{report['counts']['EMPTY_UNVERIFIED']}",
        f"- 缺少有界适配器：{report['counts']['NO_BOUNDED_ADAPTER']}",
        f"- 来源/采集器阻断：{report['counts']['SOURCE_OR_COLLECTOR_BLOCKED']}",
        f"- 缺少探针证据：{report['counts']['MISSING_SMOKE_EVIDENCE']}",
        "- CONTRACT-v2通过数：0（有界探针不计域合同通过）", "",
        "| 数据域 | 等级 | 有界探针状态 | 样本行数 | 证据PR |",
        "|---|---|---|---:|---|",
    ]
    for item in report["results"]:
        lines.append(
            f"| {item['dataset_id']} | {item['acceptance_tier']} | {item['smoke_status']} | "
            f"{item['sample_rows']} | {', '.join(map(str,item['evidence_prs'])) or '—'} |"
        )
    (args.output_dir / "33-domain-bounded-smoke.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(
        {k: report[k] for k in (
            "registered_domains", "collector_pr_count", "smoke_result_count",
            "counts", "all_33_have_bounded_sample", "contract_pass_count"
        )},
        ensure_ascii=False, indent=2
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
