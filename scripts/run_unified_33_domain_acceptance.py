#!/usr/bin/env python3
"""Run one fail-closed acceptance pass over all 33 registered collector domains."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from scripts.validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, validate
except ModuleNotFoundError:  # direct execution: python scripts/run_unified_33_domain_acceptance.py
    from validate_collector_artifact import DATASET_ACCEPTANCE_TIERS, validate


def resolve_manifest_path(artifact_root: Path, dataset_id: str) -> Path | None:
    """Resolve one formal domain package across artifact layouts.

    A direct package is retained even when malformed so validation reports
    BLOCKED rather than hiding bad evidence. Nested packages are eligible only
    when they declare the formal CONTRACT-v2 schema. Multiple eligible packages
    are ambiguous and therefore fail closed.
    """
    direct = artifact_root / dataset_id / "manifest.json"
    candidates: list[Path] = []
    if direct.is_file():
        candidates.append(direct)
    if artifact_root.exists():
        for candidate in artifact_root.rglob("manifest.json"):
            if candidate == direct or candidate.parent.name != dataset_id:
                continue
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if (isinstance(payload, dict)
                    and payload.get("schema") == "longxing.collector-contract.v2"
                    and payload.get("dataset_id") == dataset_id):
                candidates.append(candidate)
    if len(candidates) == 1:
        return candidates[0]
    return None


def run_suite(artifact_root: Path, verify_github_runs: bool = False) -> dict:
    results = []
    for dataset_id, tier in sorted(DATASET_ACCEPTANCE_TIERS.items()):
        manifest_path = resolve_manifest_path(artifact_root, dataset_id)
        if manifest_path is None:
            direct = artifact_root / dataset_id / "manifest.json"
            nested_formal = []
            if artifact_root.exists():
                for candidate in artifact_root.rglob("manifest.json"):
                    if candidate.parent.name != dataset_id or candidate == direct:
                        continue
                    try:
                        payload = json.loads(candidate.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if (isinstance(payload, dict)
                            and payload.get("schema") == "longxing.collector-contract.v2"
                            and payload.get("dataset_id") == dataset_id):
                        nested_formal.append(candidate)
            ambiguous = direct.is_file() and bool(nested_formal) or len(nested_formal) > 1
            results.append({
                "dataset_id": dataset_id,
                "acceptance_tier": tier,
                "status": "BLOCKED" if ambiguous else "MISSING",
                "manifest": None,
                "errors": (["multiple formal CONTRACT-v2 packages found; resolve artifact collision"]
                           if ambiguous else
                           ["manifest.json not found; domain cannot pass without collector evidence"]),
            })
            continue
        result = validate(manifest_path, verify_github_runs=verify_github_runs, contract_version="v2")
        declared_dataset_id = result.get("dataset_id")
        declared_tier = result.get("acceptance_tier")
        result["manifest_dataset_id"] = declared_dataset_id
        result["dataset_id"] = dataset_id
        if declared_dataset_id != dataset_id:
            result = {
                **result,
                "status": "BLOCKED",
                "collection_status": "BLOCKED",
                "collection_errors": list(result.get("collection_errors", [])) + [
                    f"manifest dataset_id mismatch: expected {dataset_id}, got {declared_dataset_id!r}"
                ],
                "errors": list(result.get("errors", [])) + [
                    f"manifest dataset_id mismatch: expected {dataset_id}, got {declared_dataset_id!r}"
                ],
            }
        if declared_tier != tier:
            result = {
                **result,
                "status": "BLOCKED",
                "collection_status": "BLOCKED",
                "collection_errors": list(result.get("collection_errors", [])) + [
                    f"manifest acceptance_tier mismatch: registry requires {tier}, got {declared_tier!r}"
                ],
                "errors": list(result.get("errors", [])) + [
                    f"manifest acceptance_tier mismatch: registry requires {tier}, got {declared_tier!r}"
                ],
            }
        result["manifest"] = str(manifest_path)
        results.append(result)

    counts = {state: sum(item["status"] == state for item in results)
              for state in ("PASS", "PARTIAL", "BLOCKED", "MISSING")}
    collection_counts = {
        state: sum(item.get("collection_status", item["status"]) == state for item in results)
        for state in ("PASS", "PARTIAL", "BLOCKED", "MISSING")
    }
    pit_counts = {
        state: sum(item.get("pit_status") == state for item in results)
        for state in ("STRICT_READY", "LIMITED", "NOT_READY", "NOT_APPLICABLE")
    }
    all_collection_pass = collection_counts["PASS"] == len(DATASET_ACCEPTANCE_TIERS)
    pit_contract_ok = all(
        item.get("pit_status") == (
            "STRICT_READY" if item.get("acceptance_tier") == "T1_CORE_FACTS" else
            "LIMITED" if item.get("acceptance_tier") == "T2_CORPORATE_CONTEXT" else
            "NOT_APPLICABLE"
        )
        for item in results
    )
    all_contract_pass = all_collection_pass and pit_contract_ok
    return {
        "schema": "longxing.unified-33-domain-acceptance.v2",
        "contract_version": "v2.1-dual-axis",
        "registered_domains": len(DATASET_ACCEPTANCE_TIERS),
        "counts": counts,
        "collection_counts": collection_counts,
        "pit_counts": pit_counts,
        "all_collection_pass": all_collection_pass,
        "all_contract_pass": all_contract_pass,
        "all_pass": all_contract_pass,
        "results": results,
    }


def write_reports(report: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "33-domain-acceptance.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# 33域统一验收报告（CONTRACT-v2.1 双维度）", "",
        f"- 注册域数：{report['registered_domains']}",
        f"- 采集 PASS：{report['collection_counts']['PASS']}",
        f"- 采集 PARTIAL：{report['collection_counts']['PARTIAL']}",
        f"- 采集 BLOCKED：{report['collection_counts']['BLOCKED']}",
        f"- 采集 MISSING：{report['collection_counts']['MISSING']}",
        f"- 严格 PIT READY：{report['pit_counts']['STRICT_READY']}",
        f"- PIT LIMITED：{report['pit_counts']['LIMITED']}",
        f"- PIT NOT_READY：{report['pit_counts']['NOT_READY']}",
        f"- 33域采集完整：{'PASS' if report['all_collection_pass'] else 'BLOCKED'}",
        f"- 33域完整合同：{'PASS' if report['all_contract_pass'] else 'BLOCKED'}", "",
        "| 数据域 | 等级 | 采集状态 | PIT状态 | 详情 |",
        "|---|---|---|---|---|",
    ]
    for item in report["results"]:
        reason = "；".join(item.get("errors", [])) or "—"
        lines.append(
            f"| {item['dataset_id']} | {item.get('acceptance_tier', '—')} | "
            f"{item.get('collection_status', item['status'])} | {item.get('pit_status', '—')} | {reason.replace('|', '/')} |"
        )
    lines += ["", "本报告按CONTRACT-v2统一验收33域：按数据源能力核验历史范围与分片/分页完成、原始/标准化证据及哈希、持久检查点续采、重复主键和适用的PIT证据；不强制人为杀进程，不要求单页接口伪造第二页，不把采集时间冒充首次公开时间。缺失正式历史证据为MISSING，有界样本不能通过。"]
    (output_dir / "33-domain-acceptance.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, default=Path("artifacts/collectors"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/33-domain-acceptance"))
    parser.add_argument("--verify-github-runs", action="store_true")
    args = parser.parse_args()
    try:
        report = run_suite(args.artifact_root, verify_github_runs=args.verify_github_runs)
    except Exception as exc:
        error = f"unified acceptance runner exception: {type(exc).__name__}: {exc}"
        report = {
            "schema": "longxing.unified-33-domain-acceptance.v2",
            "contract_version": "v2.1-dual-axis",
            "registered_domains": len(DATASET_ACCEPTANCE_TIERS),
            "counts": {"PASS": 0, "PARTIAL": 0, "BLOCKED": len(DATASET_ACCEPTANCE_TIERS), "MISSING": 0},
            "collection_counts": {"PASS": 0, "PARTIAL": 0, "BLOCKED": len(DATASET_ACCEPTANCE_TIERS), "MISSING": 0},
            "pit_counts": {"STRICT_READY": 0, "LIMITED": 0, "NOT_READY": 0, "NOT_APPLICABLE": 0},
            "all_collection_pass": False,
            "all_contract_pass": False,
            "all_pass": False,
            "results": [
                {"dataset_id": dataset_id, "acceptance_tier": tier, "status": "BLOCKED",
                 "errors": [error]}
                for dataset_id, tier in sorted(DATASET_ACCEPTANCE_TIERS.items())
            ],
        }
    write_reports(report, args.output_dir)
    print(json.dumps({k: report[k] for k in ("registered_domains", "collection_counts", "pit_counts", "all_collection_pass", "all_contract_pass")},
                     ensure_ascii=False, indent=2))
    return 0 if report["all_contract_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
