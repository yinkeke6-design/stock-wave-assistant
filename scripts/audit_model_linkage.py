#!/usr/bin/env python3
"""Evidence-driven audit of the Main-Wave linkage pipeline.

This report deliberately separates code presence, data presence, and executed
verification. It never promotes a layer to PASSED merely because a file exists.
"""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RESEARCH = DATA / "research"
SCRIPTS = ROOT / "scripts"
MAINWAVE = SCRIPTS / "mainwave"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _module_layer(name: str, paths: list[str], limitation: str) -> dict[str, Any]:
    found = [p for p in paths if (ROOT / p).is_file()]
    return {
        "status": "PARTIAL" if found else "NOT_AVAILABLE",
        "code_files_found": found,
        "code_files_expected": paths,
        "data_verified": False,
        "limitation": limitation,
    }


def audit_pipeline() -> dict[str, Any]:
    layers: dict[str, dict[str, Any]] = {}

    # 1. Policy/news: inspect archived snapshots, but do not confuse a recent
    # snapshot with a complete historical news archive.
    news_dir = DATA / "market-news-archive"
    news_files = sorted(news_dir.glob("*.json.gz")) if news_dir.exists() else []
    item_count = 0
    source_names: set[str] = set()
    dates: list[str] = []
    malformed = 0
    for path in news_files:
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                snapshot = json.load(handle)
            for source, payload in (snapshot.get("sources") or {}).items():
                source_names.add(str(source))
                items = ((payload or {}).get("payload") or {}).get("items") or []
                if isinstance(items, list):
                    item_count += len(items)
                    for item in items:
                        if isinstance(item, dict):
                            raw = item.get("publishedAt") or item.get("date")
                            if raw:
                                dates.append(str(raw)[:10])
        except (OSError, EOFError, ValueError, TypeError):
            malformed += 1
    layers["policy_news"] = {
        "status": "PARTIAL" if news_files and not malformed else ("NOT_AVAILABLE" if not news_files else "UNVERIFIED"),
        "archive_files": len(news_files),
        "items_parsed": item_count,
        "sources": sorted(source_names),
        "observed_date_range": [min(dates), max(dates)] if dates else None,
        "malformed_archives": malformed,
        "historical_completeness_verified": False,
        "limitation": "Snapshot archives prove only the dates and records actually present; they do not prove a complete historical news archive.",
    }

    # 2. PIT industry: file presence and row counts are not a full PIT audit.
    industry_dir = DATA / "industry-shards"
    industry_files = sorted(industry_dir.glob("*.csv.gz")) if industry_dir.exists() else []
    industry_summary = _read_json(DATA / "industry-history-summary.json")
    industry_rows = sum(int(x.get("rows", 0) or 0) for x in industry_summary.get("snapshots", []) if isinstance(x, dict))
    layers["pit_industry"] = {
        "status": "PARTIAL" if industry_files or industry_rows else "NOT_AVAILABLE",
        "shard_files": [str(p.relative_to(ROOT)) for p in industry_files],
        "summary_rows": industry_rows,
        "summary_snapshots": len(industry_summary.get("snapshots", [])),
        "pit_no_future_snapshot_test_present": (SCRIPTS / "test_mainwave_pipeline.py").is_file(),
        "full_historical_coverage_verified": False,
        "limitation": "Presence of PIT shards and tests does not independently establish complete historical security/industry coverage.",
    }

    # 3. Beneficiary: require source code, while keeping real issuer exposure
    # evidence separate from industry proxies.
    layers["beneficiary_evidence"] = _module_layer(
        "beneficiary_evidence",
        ["scripts/mainwave/beneficiary_evidence.py", "scripts/mainwave/pit_industry.py"],
        "Module presence is not proof that each issuer has verified product, customer, order, capacity, revenue and cash-flow evidence at the as-of date.",
    )

    # 4. PIT financials: report source and tests separately from availability.
    layers["pit_financials"] = _module_layer(
        "pit_financials",
        ["scripts/mainwave/pit_financials.py", "scripts/mainwave/baostock_financial_pit.py"],
        "A PIT filter implementation does not prove every financial table has reliable publication and restatement timestamps for every historical date.",
    )
    layers["pit_financials"]["strict_pit_test_present"] = (SCRIPTS / "test_mainwave_pipeline.py").is_file()

    # 5. Institutional evidence: explicitly preserve PARTIAL; OHLCV proxies are
    # not institutional flow.
    layers["institutional_evidence"] = _module_layer(
        "institutional_evidence",
        ["scripts/mainwave/institutional_flow.py"],
        "Shareholder snapshots and Dragon-Tiger records are not a continuous daily institutional net-flow series; proxy measures must not be relabelled as actual institutional flow.",
    )
    if layers["institutional_evidence"]["status"] != "NOT_AVAILABLE":
        layers["institutional_evidence"]["status"] = "PARTIAL"

    # 6. Market coverage: require the actual full dataset files and a separate
    # dataset audit. A code path or cached sample is not full-market coverage.
    market_dir = Path(__import__("os").environ.get("BAOSTOCK_DATA_DIR", str(ROOT / "merged-dataset")))
    required_market_files = ["daily_all.csv.gz", "adjust_factors_all.csv.gz", "securities.csv"]
    present_market_files = [name for name in required_market_files if (market_dir / name).is_file()]
    dataset_audit = _read_json(RESEARCH / "DATASET-INTEGRITY-AUDIT.json")
    market_status = "NOT_AVAILABLE"
    if present_market_files:
        market_status = "PARTIAL"
    if dataset_audit and dataset_audit.get("overall_status") in ("PASSED", "PASS", "COMPLETE"):
        # An upstream report is evidence to inspect, not sufficient by itself
        # to certify breadth/calendar coverage.
        market_status = "PARTIAL"
    layers["full_market_coverage"] = {
        "status": market_status,
        "dataset_dir": str(market_dir),
        "required_files": required_market_files,
        "present_files": present_market_files,
        "dataset_audit_present": bool(dataset_audit),
        "breadth_coverage_verified": False,
        "limitation": "Full-market coverage remains unverified until universe, delisted securities, trading calendar, missing bars and historical breadth are independently reconciled.",
    }

    # 7. Integration: source tests and workflow definitions are not a successful
    # run. The run must be checked in GitHub Actions separately.
    workflow = ROOT / ".github" / "workflows" / "mainwave-full-chain-ci.yml"
    test_file = SCRIPTS / "test_mainwave_pipeline.py"
    report_file = RESEARCH / "FULL-CHAIN-ACCEPTANCE-REPORT.json"
    layers["integration"] = {
        "status": "NOT_RUN",
        "workflow_present": workflow.is_file(),
        "acceptance_test_file_present": test_file.is_file(),
        "prior_acceptance_report_present": report_file.is_file(),
        "latest_ci_run_verified": False,
        "limitation": "This local audit does not query GitHub Actions; a successful current run and its artifact must be checked independently.",
    }

    statuses = [layer.get("status", "NOT_AVAILABLE") for layer in layers.values()]
    overall = "COMPLETE" if statuses and all(s == "PASSED" for s in statuses) else "PARTIAL_WITH_EXPLICIT_GAPS"
    return {
        "schema_version": 2,
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository_root": str(ROOT),
        "branch": "research/vcp-stage2-mainwave-v1",
        "overall_status": overall,
        "passed_layers": sum(s == "PASSED" for s in statuses),
        "partial_layers": sum(s == "PARTIAL" for s in statuses),
        "not_available_or_not_run_layers": sum(s in ("NOT_AVAILABLE", "NOT_RUN", "UNVERIFIED") for s in statuses),
        "rule": "A layer is never PASSED solely because its source file, cache, report, or workflow exists. Missing evidence remains explicit.",
        "layers": layers,
    }


def main() -> None:
    report = audit_pipeline()
    RESEARCH.mkdir(parents=True, exist_ok=True)
    json_path = RESEARCH / "MODEL-LINKAGE-AUDIT-REPORT.json"
    md_path = RESEARCH / "MODEL-LINKAGE-AUDIT-REPORT.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    lines = [
        "# 龙行天下模型全链路证据审计",
        "",
        f"- 审计时间：{report['audited_at_utc']}",
        f"- 总状态：**{report['overall_status']}**",
        f"- 通过：{report['passed_layers']}；部分：{report['partial_layers']}；不可用/未运行：{report['not_available_or_not_run_layers']}",
        "",
        "> 只有实际验证证据才能产生 PASSED。代码存在、缓存存在或旧报告存在均不等于模块验收通过。",
        "",
        "| 链路 | 状态 | 关键限制 |",
        "|---|---|---|",
    ]
    for name, layer in report["layers"].items():
        lines.append(f"| {name} | {layer['status']} | {layer.get('limitation', '')} |")
    md_path.write_text("\\n".join(lines) + "\\n", encoding="utf-8")
    print(f"Evidence audit written: {json_path}")
    print(f"Overall status: {report['overall_status']}")


if __name__ == "__main__":
    main()
