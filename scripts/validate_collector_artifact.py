#!/usr/bin/env python3
"""Read-only CONTRACT-v1 validator for the 33 core data collector artifacts."""
from __future__ import annotations

import argparse
import ast
import os
import hashlib
import ipaddress
import json
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from typing import Any

GOOD_STATUSES = {"acquired", "completed"}
CONTEXT_STATUSES = GOOD_STATUSES | {"candidate_rows_acquired", "acquired_unverified", "empty_unverified", "empty_response_acquired", "skipped_completed"}
PIT_FIELDS = ("report_period", "source_public_at", "known_at", "captured_at")
TRUSTED_SOURCE_HOSTS = {"sse.com.cn", "szse.cn", "bse.cn", "cninfo.com.cn", "csrc.gov.cn", "pbc.gov.cn", "gov.cn"}
# Third-party providers are acceptable evidence sources for T2/T3 market and
# context domains, but never substitute for official authorities on T1 facts.
TRUSTED_PROVIDER_HOSTS = {"eastmoney.com", "eastmoney.com.cn", "akfamily.xyz", "tushare.pro", "baostock.com", "10jqka.com.cn", "jqka.com.cn", "sina.com.cn"}
ACCEPTANCE_TIERS = {"T1_CORE_FACTS", "T2_CORPORATE_CONTEXT", "T3_MARKET_AUXILIARY"}
DATASET_ACCEPTANCE_TIERS = {
    "shareholders_institutions_funds": "T2_CORPORATE_CONTEXT",
    "company_products_technology_patents": "T1_CORE_FACTS",
    "customers_suppliers_orders_capacity_yield": "T1_CORE_FACTS",
    "industry_supply_demand_profit_chain": "T2_CORPORATE_CONTEXT",
    "historical_suspension_resumption": "T2_CORPORATE_CONTEXT",
    "historical_price_limit_rules": "T2_CORPORATE_CONTEXT",
    "historical_st_board_rules": "T2_CORPORATE_CONTEXT",
    "announcement_fulltext_pdf_archive": "T1_CORE_FACTS",
    "announcement_correction_version_history": "T1_CORE_FACTS",
    "shareholder_top10_and_control_changes": "T2_CORPORATE_CONTEXT",
    "institutional_fund_holdings": "T2_CORPORATE_CONTEXT",
    "research_visits_history": "T2_CORPORATE_CONTEXT",
    "pledge_reduction_unlocks_history": "T2_CORPORATE_CONTEXT",
    "lhb_institutional_trading_history": "T3_MARKET_AUXILIARY",
    "company_product_patent_certification_history": "T1_CORE_FACTS",
    "company_customer_supplier_order_history": "T1_CORE_FACTS",
    "production_capacity_mass_production_yield_history": "T1_CORE_FACTS",
    "industry_price_inventory_capacity_history": "T2_CORPORATE_CONTEXT",
    "industry_supply_demand_profit_pool_history": "T2_CORPORATE_CONTEXT",
    "policy_news_original_source_archive": "T1_CORE_FACTS",
    "financial_statement_restatement_versions": "T1_CORE_FACTS",
    "corporate_action_event_history": "T2_CORPORATE_CONTEXT",
    "issuer_legal_entity_control_asset_history": "T1_CORE_FACTS",
    "security_listing_delisting_name_change_history": "T1_CORE_FACTS",
    "security_identifier_crosswalk_history": "T1_CORE_FACTS",
    "security_board_st_risk_status_history": "T2_CORPORATE_CONTEXT",
    "macro_industry_market_time_series": "T2_CORPORATE_CONTEXT",
    "historical_index_constituents_weights": "T3_MARKET_AUXILIARY",
    "margin_financing_short_selling_history": "T3_MARKET_AUXILIARY",
    "block_trade_history": "T3_MARKET_AUXILIARY",
    "share_capital_free_float_history": "T3_MARKET_AUXILIARY",
    "insider_management_share_trade_history": "T2_CORPORATE_CONTEXT",
    "market_daily_breadth_turnover_sentiment_history": "T3_MARKET_AUXILIARY",
}

def parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)

def parse_raw_source_timestamp(value: Any) -> datetime | None:
    """Parse an exact ISO timestamp or a documented Unix epoch-millisecond source field."""
    if isinstance(value, int) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc) if abs(value) >= 10**12 else None
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip().isdigit() and len(value.strip()) == 13:
        try:
            return datetime.fromtimestamp(int(value.strip()) / 1000, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    return parse_timestamp(value)


def trusted_source_host(host: str) -> bool:
    host = host.rstrip(".").lower()
    return any(host == domain or host.endswith("." + domain) for domain in TRUSTED_SOURCE_HOSTS)

def trusted_provider_host(host: str) -> bool:
    host = host.rstrip(".").lower()
    return any(host == domain or host.endswith("." + domain) for domain in TRUSTED_PROVIDER_HOSTS)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def contained_file(root: Path, value: Any, label: str, errors: list[str]) -> Path | None:
    if not isinstance(value, dict) or not isinstance(value.get("path"), str) or not value["path"]:
        errors.append(f"{label} must provide a relative path and sha256")
        return None
    target = (root / value["path"]).resolve()
    if root not in target.parents:
        errors.append(f"{label} path must remain inside the manifest directory")
        return None
    if not target.is_file():
        errors.append(f"{label} file missing: {value['path']}")
        return None
    expected = value.get("sha256")
    if not isinstance(expected, str) or sha256(target) != expected:
        errors.append(f"{label} SHA-256 mismatch")
        return None
    return target


def load_raw_record_hashes(path: Path, errors: list[str]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Index immutable raw JSONL records by source_record_id and exact line hash."""
    records: dict[str, tuple[str, dict[str, Any]]] = {}
    try:
        with path.open("rb") as stream:
            for line_no, raw_line in enumerate(stream, 1):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    errors.append(f"raw row {line_no} is not valid JSON")
                    continue
                if not isinstance(row, dict):
                    errors.append(f"raw row {line_no} must be an object")
                    continue
                record_id = row.get("source_record_id")
                if not isinstance(record_id, str) or not record_id.strip():
                    errors.append(f"raw row {line_no} missing source_record_id")
                    continue
                if record_id in records:
                    errors.append(f"duplicate raw source_record_id: {record_id}")
                    continue
                records[record_id] = (hashlib.sha256(raw_line).hexdigest(), row)
    except OSError as exc:
        errors.append(f"raw file unreadable: {exc}")
    return records


def validate_row_provenance(
    root: Path, evidence: Any, label: str, source_record_id: Any,
    expected_timestamp: Any, raw_hashes: dict[str, tuple[str, dict[str, Any]]], errors: list[str],
) -> None:
    if not isinstance(evidence, dict):
        errors.append(f"{label} must reference a hashed evidence file")
        return
    evidence_path = contained_file(root, evidence, label, errors)
    if evidence_path is None:
        return
    try:
        payload = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{label} evidence is not readable JSON: {exc}")
        return
    if not isinstance(payload, dict):
        errors.append(f"{label} evidence must be a JSON object")
        return

    # The hashed evidence payload is authoritative for duplicated reference
    # metadata. Older collectors store only {path, sha256} in the normalized
    # row; accept that compact reference only after validating the payload.
    payload_source_url = payload.get("source_url")
    payload_record_id = payload.get("source_record_id")
    source_url = evidence.get("source_url") or payload_source_url
    record_id = evidence.get("source_record_id") or payload_record_id
    if evidence.get("source_url") and evidence.get("source_url") != payload_source_url:
        errors.append(f"{label} evidence payload does not match manifest reference")
    if evidence.get("source_record_id") and evidence.get("source_record_id") != payload_record_id:
        errors.append(f"{label} evidence payload does not match manifest reference")

    if not isinstance(source_url, str):
        errors.append(f"{label} source_url must be an HTTPS URL")
    else:
        try:
            parsed = urlsplit(source_url)
            host = parsed.hostname
            if (parsed.scheme != "https" or not host or parsed.username or parsed.password
                    or parsed.fragment or parsed.port not in (None, 443)):
                errors.append(f"{label} source_url must be a canonical HTTPS URL without credentials, fragment, or nonstandard port")
            else:
                try:
                    address = ipaddress.ip_address(host)
                except ValueError:
                    address = None
                if address is not None and (not address.is_global or address.is_multicast):
                    errors.append(f"{label} source_url must not target a private, loopback, link-local, or reserved IP")
                elif host.lower().endswith((".example", ".invalid", ".test", ".localhost")):
                    errors.append(f"{label} source_url uses a reserved/example hostname")
                elif not trusted_source_host(host):
                    errors.append(f"{label} source_url host is not in the validator trusted authority allowlist")
        except ValueError:
            errors.append(f"{label} source_url is malformed")
    if not isinstance(record_id, str) or not record_id.strip():
        errors.append(f"{label} source_record_id must be non-empty")
    if not isinstance(source_record_id, str) or record_id != source_record_id:
        errors.append(f"{label} source_record_id does not match normalized row")
    if payload_source_url != source_url or payload_record_id != record_id:
        errors.append(f"{label} evidence payload does not match manifest reference")

    timestamp_field = "source_public_at" if "source_public_at" in label else "known_at"
    evidence_timestamp = parse_timestamp(payload.get(timestamp_field))
    expected_timestamp = parse_timestamp(expected_timestamp)
    if evidence_timestamp is None or expected_timestamp is None or evidence_timestamp != expected_timestamp:
        errors.append(f"{label} {timestamp_field} evidence timestamp missing, invalid, or mismatched")
    raw_entry = raw_hashes.get(record_id) if isinstance(record_id, str) else None
    expected_raw_hash = raw_entry[0] if raw_entry else None
    raw_record = raw_entry[1] if raw_entry else None
    if not expected_raw_hash or payload.get("raw_record_sha256") != expected_raw_hash:
        errors.append(f"{label} evidence is not cryptographically bound to a raw source record")
    if timestamp_field == "source_public_at" and raw_record is not None:
        raw_timestamp_field = payload.get("raw_timestamp_field")
        if not isinstance(raw_timestamp_field, str) or not raw_timestamp_field.strip():
            errors.append(f"{label} source_public_at evidence must name raw_timestamp_field")
        else:
            raw_timestamp_value = raw_record.get(raw_timestamp_field)
            if raw_timestamp_value is None and isinstance(raw_record.get("source_record"), dict):
                raw_timestamp_value = raw_record["source_record"].get(raw_timestamp_field)
            raw_timestamp = parse_raw_source_timestamp(raw_timestamp_value)
            if raw_timestamp is None or evidence_timestamp is None or raw_timestamp != evidence_timestamp:
                errors.append(f"{label} raw source timestamp does not match source_public_at evidence")



def load_json_evidence(root: Path, reference: Any, label: str, errors: list[str]) -> dict[str, Any] | None:
    path = contained_file(root, reference, label, errors)
    if path is None:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{label} must be readable JSON evidence: {exc}")
        return None
    if not isinstance(payload, dict):
        errors.append(f"{label} must contain a JSON object")
        return None
    return payload


def validate_coverage_evidence(
    root: Path, reference: Any, window: Any, pagination: Any,
    label: str, errors: list[str], tier: str,
) -> None:
    """Validate source-appropriate reconciliation without artificial sampling rules."""
    payload = load_json_evidence(root, reference, label, errors)
    if payload is None:
        return
    required = ("coverage_schema", "method", "requested_start", "requested_end", "source_url")
    for field in required:
        if field not in payload:
            errors.append(f"{label} missing coverage reconciliation evidence field: {field}")
    if payload.get("coverage_schema") != "longxing.coverage-reconciliation.v1":
        errors.append(f"{label} unsupported coverage reconciliation evidence schema")
    if not isinstance(window, dict) or (
        payload.get("requested_start") != window.get("start")
        or payload.get("requested_end") != window.get("end")
    ):
        errors.append(f"{label} requested range does not match manifest time_window")
    method = payload.get("method")
    durable_unit_mode = (
        isinstance(method, str) and method.startswith("per-")
        and method.endswith("durable checkpoint")
    )
    if method not in {"cursor", "full_dump", "date_window", "snapshot"} and not durable_unit_mode:
        errors.append(f"{label} method must match a supported pagination mode")

    # Provider totals are useful when supplied, but many legitimate official
    # interfaces expose only terminal-page/date-window completion. Do not invent
    # expected row counts or reject a completed source query for lacking totals.
    count_fields = ("expected_units", "observed_units", "missing_units")
    present_counts = [field in payload for field in count_fields]
    expected = observed = missing = None
    if any(present_counts) and not all(present_counts):
        errors.append(f"{label} count reconciliation fields must be supplied together")
    elif all(present_counts):
        expected, observed, missing = (payload.get(field) for field in count_fields)
        for field, value in (("expected_units", expected), ("observed_units", observed), ("missing_units", missing)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                errors.append(f"{label} {field} must be a non-negative integer")
        if isinstance(expected, int) and isinstance(observed, int) and observed != expected:
            errors.append(f"{label} observed_units does not reconcile to expected_units")
        if missing != 0:
            errors.append(f"{label} missing_units must be zero")
        if expected == 0 and payload.get("empty_result_confirmed") is not True:
            errors.append(f"{label} zero expected_units requires explicit source-confirmed empty result")
    else:
        signal = payload.get("completion_signal")
        expected_signal = {
            "cursor": "cursor_exhausted",
            "full_dump": "full_dump_complete",
            "date_window": "date_window_complete",
            "snapshot": "snapshot_complete",
        }.get(method, "durable_units_complete" if durable_unit_mode else None)
        if (not isinstance(signal, dict) or signal.get("confirmed") is not True
                or signal.get("type") != expected_signal):
            errors.append(
                f"{label} without provider totals requires a confirmed source-appropriate completion_signal"
            )

    # Expected/observed ledgers are optional when the source's own immutable
    # total, complete dump, or terminal cursor is the authoritative evidence.
    expected_ref, observed_ref = payload.get("expected_units_file"), payload.get("observed_units_file")
    if bool(expected_ref) != bool(observed_ref):
        errors.append(f"{label} expected_units_file and observed_units_file must be supplied together")
    expected_path = observed_path = None
    if expected_ref and observed_ref:
        expected_path = contained_file(root, expected_ref, f"{label}.expected_units_file", errors)
        observed_path = contained_file(root, observed_ref, f"{label}.observed_units_file", errors)

    def read_units(path: Path | None, field_name: str) -> set[str]:
        units: set[str] = set()
        if path is None:
            return units
        try:
            with path.open(encoding="utf-8") as stream:
                for line_no, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        errors.append(f"{label}.{field_name} row {line_no} is invalid JSON")
                        continue
                    if not isinstance(row, dict):
                        errors.append(f"{label}.{field_name} row {line_no} must be an object")
                        continue
                    unit_id = row.get("unit_id")
                    if not isinstance(unit_id, str) or not unit_id.strip():
                        errors.append(f"{label}.{field_name} row {line_no} missing unit_id")
                        continue
                    if unit_id in units:
                        errors.append(f"{label}.{field_name} contains duplicate unit_id: {unit_id}")
                        continue
                    units.add(unit_id)
        except OSError as exc:
            errors.append(f"{label}.{field_name} unreadable: {exc}")
        return units

    if expected_path is not None and observed_path is not None:
        expected_ids = read_units(expected_path, "expected_units_file")
        observed_ids = read_units(observed_path, "observed_units_file")
        if isinstance(expected, int) and len(expected_ids) != expected:
            errors.append(f"{label} expected_units count does not match expected_units_file")
        if isinstance(observed, int) and len(observed_ids) != observed:
            errors.append(f"{label} observed_units count does not match observed_units_file")
        missing_ids = expected_ids - observed_ids
        unexpected_ids = observed_ids - expected_ids
        if missing_ids or unexpected_ids:
            errors.append(
                f"{label} expected/observed unit reconciliation mismatch: "
                f"missing={len(missing_ids)}, unexpected={len(unexpected_ids)}"
            )

    source_url = payload.get("source_url")
    try:
        parsed = urlsplit(source_url) if isinstance(source_url, str) else None
        if (parsed is None or parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password or parsed.fragment
                or parsed.port not in (None, 443)
                or not (
                    trusted_source_host(parsed.hostname)
                    or (tier != "T1_CORE_FACTS" and trusted_provider_host(parsed.hostname))
                )):
            errors.append(f"{label} source_url host is not allowlisted for acceptance tier {tier}")
    except ValueError:
        errors.append(f"{label} source_url is malformed")
    if isinstance(pagination, dict):
        if method != pagination.get("mode"):
            errors.append(f"{label} method does not match pagination.mode")
        pages = pagination.get("pages_fetched")
        if durable_unit_mode:
            pages = pagination.get("units_fetched", pages)
        if not isinstance(pages, int) or isinstance(pages, bool) or pages < 1:
            errors.append(f"{label} pagination requires a positive fetched-page or fetched-unit count")
        if method == "cursor" and pagination.get("end_of_stream") is not True:
            errors.append(f"{label} cursor coverage has no end-of-stream proof")
        if method == "full_dump" and pagination.get("dump_complete") is not True:
            errors.append(f"{label} full_dump has no completion proof")

def verify_github_action_run(
    run_id: str, repository: str, token: str, label: str,
    errors: list[str], urlopen_fn: Any = None,
) -> None:
    opener = urlopen_fn or urlopen
    url = f"https://api.github.com/repos/{repository}/actions/runs/{run_id}"
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "longxing-contract-validator/1.0",
    })
    try:
        with opener(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        errors.append(f"{label} GitHub Actions run verification failed: {exc}")
        return
    if not isinstance(payload, dict):
        errors.append(f"{label} GitHub Actions run response is not an object")
        return
    if payload.get("id") != int(run_id):
        errors.append(f"{label} GitHub Actions API returned a different run id")
    if payload.get("status") != "completed" or payload.get("conclusion") != "success":
        errors.append(f"{label} GitHub Actions run is not completed with success conclusion")
    if payload.get("html_url") != f"https://github.com/{repository}/actions/runs/{run_id}":
        errors.append(f"{label} GitHub Actions run URL does not match repository and run id")
    repo_data = payload.get("repository")
    if not isinstance(repo_data, dict) or repo_data.get("full_name", "").lower() != repository.lower():
        errors.append(f"{label} GitHub Actions run belongs to a different repository")
    head_sha = payload.get("head_sha")
    if not isinstance(head_sha, str) or len(head_sha) != 40 or any(ch not in "0123456789abcdef" for ch in head_sha.lower()):
        errors.append(f"{label} GitHub Actions run has invalid head_sha")


def validate(
    manifest_path: Path, *, verify_github_runs: bool = True,
    repository: str | None = None, token: str | None = None,
    urlopen_fn: Any = None, contract_version: str = "v1",
) -> dict[str, Any]:
    errors: list[str] = []
    manifest_path = manifest_path.resolve()
    root = manifest_path.parent
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "BLOCKED", "errors": [f"manifest unreadable: {exc}"]}

    if contract_version not in {"v1", "v2"}:
        return {"status": "BLOCKED", "errors": [f"unsupported contract_version: {contract_version}"]}

    # Select a tier from the immutable 33-domain registry; a manifest cannot downgrade itself.
    dataset_id = manifest.get("dataset_id")
    tier = manifest.get("acceptance_tier", "T1_CORE_FACTS")
    expected_tier = DATASET_ACCEPTANCE_TIERS.get(dataset_id) if isinstance(dataset_id, str) else None
    if expected_tier is None:
        errors.append(f"dataset_id is not registered in the fixed 33-domain acceptance registry: {dataset_id!r}")
    if tier not in ACCEPTANCE_TIERS:
        errors.append(f"acceptance_tier must be one of {sorted(ACCEPTANCE_TIERS)}")
        tier = "T1_CORE_FACTS"
    if expected_tier and tier != expected_tier:
        errors.append(f"dataset {dataset_id} is assigned {expected_tier}, not {tier}")
    # Keep PIT requirements aligned with the registered domain tier. T1 core
    # facts require strict row-level PIT provenance; T2 preserves source-provided
    # publication/known-at values when available and explicitly records UNKNOWN
    # when the source does not expose them. T3 requires observed/captured time.
    # CONTRACT-v2 adds common coverage/checkpoint/resume controls, not invented
    # publication timestamps or duplicate per-row evidence files for T2/T3.
    strict_tier = tier == "T1_CORE_FACTS"
    context_tier = tier == "T2_CORPORATE_CONTEXT"
    auxiliary_tier = tier == "T3_MARKET_AUXILIARY"

    # For durable business-unit pagination, task records are the auditable
    # fetched-unit count. Derive this before validating coverage evidence.
    pagination = manifest.get("pagination")
    mode = pagination.get("mode") if isinstance(pagination, dict) else None
    if (isinstance(pagination, dict) and isinstance(mode, str)
            and mode.startswith("per-") and mode.endswith("durable checkpoint")):
        tasks_for_count = manifest.get("tasks")
        if isinstance(tasks_for_count, list) and tasks_for_count:
            pagination.setdefault("units_fetched", len(tasks_for_count))

    # C1 + C5: common provenance. Strict coverage/PIT fields are tier-specific below.
    required_fields = ["dataset_id", "run_id", "collector_entrypoint", "created_at",
                       "source", "parameters", "time_window", "tasks", "counts",
                       "files", "tests", "acceptance_tier", "strict_pit_ready"]
    if not auxiliary_tier or contract_version == "v2":
        required_fields.extend(["coverage", "pagination"])
    else:
        required_fields.append("coverage")
    for field in required_fields:
        if field not in manifest:
            errors.append(f"missing required manifest field: {field}")
    if not isinstance(manifest.get("dataset_id"), str) or not manifest.get("dataset_id", "").strip():
        errors.append("dataset_id must be a non-empty string")
    entrypoint_path = contained_file(root, manifest.get("collector_entrypoint"), "collector_entrypoint", errors)
    if entrypoint_path is not None:
        if entrypoint_path.suffix != ".py":
            errors.append("collector_entrypoint must reference a Python source file")
        else:
            try:
                source_text = entrypoint_path.read_text(encoding="utf-8")
                parsed_source = ast.parse(source_text, filename=str(entrypoint_path))
                if not parsed_source.body:
                    errors.append("collector_entrypoint source file is empty")
            except (OSError, SyntaxError, UnicodeDecodeError) as exc:
                errors.append(f"collector_entrypoint source is not runnable Python: {exc}")
    if not isinstance(manifest.get("parameters"), dict) or not manifest.get("parameters"):
        errors.append("parameters must be a non-empty object")
    if not isinstance(manifest.get("source"), dict) or not manifest.get("source", {}).get("name"):
        errors.append("source.name must identify the actual source")
    window = manifest.get("time_window")
    if not isinstance(window, dict) or not window.get("start") or not window.get("end"):
        errors.append("time_window must include start and end")

    tasks = manifest.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append("tasks must be a non-empty list")
        tasks = []
    allowed_task_statuses = GOOD_STATUSES if strict_tier else CONTEXT_STATUSES
    bad_tasks = [
        {"index": i, "status": task.get("status", "missing") if isinstance(task, dict) else "invalid"}
        for i, task in enumerate(tasks)
        if not isinstance(task, dict) or task.get("status") not in allowed_task_statuses
    ]
    if bad_tasks:
        errors.append(f"tasks not positively acquired: {bad_tasks[:20]}")
    for index, task in enumerate(tasks):
        if isinstance(task, dict):
            contained_file(root, task.get("evidence"), f"tasks[{index}].evidence", errors)

    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        errors.append("counts must be an object")
    else:
        for key in ("failed", "empty_unverified", "duplicate_primary_keys"):
            value = counts.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                errors.append(f"counts.{key} must be a non-negative integer")
            elif key in {"failed", "duplicate_primary_keys"} and value != 0:
                errors.append(f"counts.{key} must be zero, got {value}")
            elif key == "empty_unverified" and strict_tier and value != 0:
                errors.append(f"counts.{key} must be zero for T1, got {value}")

    # C2: T1 proves full coverage; T2/T3 may declare honest scope limits without
    # pretending a sampled window is a continuous historical archive.
    coverage = manifest.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("coverage must be an object")
    elif strict_tier:
        # T1 core facts must prove complete universe/history reconciliation.
        if coverage.get("complete") is not True:
            errors.append("coverage.complete is not true; T1 core facts require reconciled full-history coverage")
        if not coverage.get("universe"):
            errors.append("coverage must identify the covered universe")
        if not isinstance(coverage.get("evidence"), list) or not coverage["evidence"]:
            errors.append("coverage.evidence must contain hashed reconciliation evidence files")
        else:
            for index, evidence in enumerate(coverage["evidence"]):
                validate_coverage_evidence(
                    root, evidence, manifest.get("time_window"), manifest.get("pagination"),
                    f"coverage.evidence[{index}]", errors, tier,
                )
    elif contract_version == "v2":
        # T2/T3 collection acceptance is independent from event-level and PIT
        # certification. A provider-native, fully enumerated date-window run
        # may be collection PASS even when the provider cannot prove that an
        # empty response means zero events. Require exact request reconciliation;
        # never infer zero events or strict PIT readiness from request success.
        request_complete = coverage.get("request_execution_complete") is True
        requested = coverage.get("calendar_dates_enumerated")
        completed = coverage.get("date_requests_completed")
        request_reconciled = (
            request_complete
            and isinstance(requested, int) and not isinstance(requested, bool)
            and requested > 0 and completed == requested
        )
        if coverage.get("complete") is True:
            if not coverage.get("universe"):
                errors.append("complete coverage must identify the covered universe")
            if not isinstance(coverage.get("evidence"), list) or not coverage["evidence"]:
                errors.append("complete coverage requires hashed reconciliation evidence files")
            else:
                for index, evidence in enumerate(coverage["evidence"]):
                    validate_coverage_evidence(
                        root, evidence, manifest.get("time_window"), manifest.get("pagination"),
                        f"coverage.evidence[{index}]", errors, tier,
                    )
        elif not request_reconciled:
            errors.append(
                "T2/T3 collection requires either reconciled complete coverage or "
                "request_execution_complete with date_requests_completed == calendar_dates_enumerated"
            )
    else:
        limitations = coverage.get("limitations")
        # A fully reconciled source range needs no artificial limitation text.
        # Require limitations only when the collector honestly declares partial scope.
        if coverage.get("complete") is not True and (
            not isinstance(limitations, list)
            or not limitations
            or any(not isinstance(x, str) or not x.strip() for x in limitations)
        ):
            errors.append(f"{tier} partial coverage requires explicit coverage.limitations")
        if coverage.get("complete") is True:
            evidence_items = coverage.get("evidence")
            if not isinstance(evidence_items, list) or not evidence_items:
                errors.append(f"{tier} cannot claim complete coverage without reconciliation evidence")
            else:
                # CONTRACT-v2 must verify the actual reconciliation payload for
                # every tier. Merely checking that an evidence list is non-empty
                # lets T2/T3 claim full-history completion with forged/empty refs.
                for index, evidence in enumerate(evidence_items):
                    validate_coverage_evidence(
                        root, evidence, manifest.get("time_window"), manifest.get("pagination"),
                        f"coverage.evidence[{index}]", errors, tier,
                    )

    pagination = manifest.get("pagination")
    if strict_tier or context_tier:
        if not isinstance(pagination, dict):
            errors.append("pagination must be an object")
        else:
            # Historical date-window APIs are valid for T1 when the collector
            # reconciles the complete source-appropriate interval and preserves
            # strict row-level PIT provenance. A cursor is not a universal API
            # capability and must not be required where the source has none.
            # Snapshot remains limited to non-T1 tiers.
            allowed_modes = (
                {"cursor", "full_dump", "date_window"}
                if tier == "T1_CORE_FACTS"
                else {"cursor", "full_dump", "date_window", "snapshot"}
            )
            mode = pagination.get("mode")
            durable_unit_mode = (
                isinstance(mode, str)
                and mode.startswith("per-")
                and mode.endswith("durable checkpoint")
            )
            if mode not in allowed_modes and not durable_unit_mode:
                errors.append(f"{tier} pagination.mode is unsupported")
            if durable_unit_mode:
                tasks = manifest.get("tasks")
                if isinstance(tasks, list) and tasks:
                    pagination.setdefault("units_fetched", len(tasks))
            if pagination.get("resume_verified") is not True or pagination.get("resumed") is not True:
                errors.append(f"{tier} checkpoint resume / durable continuation has not been verified")
            contained_file(root, pagination.get("checkpoint"), "checkpoint", errors)

    # C4: retain immutable source payload and a separately normalized dataset.
    files = manifest.get("files")
    raw_path = normalized_path = None
    if not isinstance(files, dict):
        errors.append("files must contain raw and normalized entries")
    else:
        raw_path = contained_file(root, files.get("raw"), "raw", errors)
        normalized_path = contained_file(root, files.get("normalized"), "normalized", errors)

    # C6: PIT strictness follows the registered domain tier.
    raw_hashes = load_raw_record_hashes(raw_path, errors) if raw_path is not None and strict_tier else {}
    primary_key_fields = manifest.get("primary_key_fields")
    if (not isinstance(primary_key_fields, list) or not primary_key_fields
            or any(not isinstance(field, str) or not field.strip() for field in primary_key_fields)):
        errors.append("primary_key_fields must declare the normalized dataset's natural primary key")
        primary_key_fields = []
    timestamp_limitations = manifest.get("timestamp_limitations", [])
    if context_tier and (not isinstance(timestamp_limitations, list) or not timestamp_limitations):
        errors.append("T2 requires timestamp_limitations when source_public_at/known_at are not guaranteed")
    if normalized_path is not None:
        try:
            with normalized_path.open(encoding="utf-8") as stream:
                row_count = 0
                seen_primary_keys: set[tuple[str, ...]] = set()
                for line_no, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    row_count += 1
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        errors.append(f"normalized row {line_no} is not valid JSON")
                        continue
                    if not isinstance(row, dict):
                        errors.append(f"normalized row {line_no} must be an object")
                        continue
                    if primary_key_fields:
                        key_values = tuple(str(row.get(field, "")) for field in primary_key_fields)
                        if any(not value for value in key_values):
                            errors.append(f"normalized row {line_no} missing one or more primary key fields: {primary_key_fields}")
                        elif key_values in seen_primary_keys:
                            errors.append(f"duplicate normalized primary key at row {line_no}: {key_values}")
                        else:
                            seen_primary_keys.add(key_values)

                    if strict_tier:
                        for field in PIT_FIELDS:
                            if field not in row:
                                errors.append(f"normalized row {line_no} missing PIT field: {field}")
                        for field in ("source_public_at", "known_at", "captured_at"):
                            value = row.get(field)
                            if not isinstance(value, str) or not value.strip() or value.upper() in {"UNKNOWN", "UNAVAILABLE", "NULL"}:
                                errors.append(f"normalized row {line_no} has no evidenced {field}")
                        source_record_id = row.get("source_record_id")
                        public_at = parse_timestamp(row.get("source_public_at"))
                        known_at = parse_timestamp(row.get("known_at"))
                        captured_at = parse_timestamp(row.get("captured_at"))
                        if public_at is None or known_at is None or captured_at is None:
                            errors.append(f"normalized row {line_no} PIT timestamps must be timezone-aware ISO-8601")
                        if public_at and known_at and known_at < public_at:
                            errors.append(f"normalized row {line_no} known_at precedes source_public_at")
                        if known_at and captured_at and captured_at < known_at:
                            errors.append(f"normalized row {line_no} captured_at precedes known_at")
                        for field in ("source_public_at_evidence", "known_at_evidence"):
                            expected_timestamp = row.get("source_public_at" if field == "source_public_at_evidence" else "known_at")
                            # Row-level evidence files are optional for collection
                            # acceptance. The source-native value remains in raw
                            # and normalized data; without a dedicated PIT lineage
                            # package the row is simply not STRICT_READY.
                            if row.get(field) is None:
                                errors.append(
                                    f"normalized row {line_no} row-level {field} evidence unavailable; "
                                    "source-native timestamp is retained but strict PIT is NOT_READY"
                                )
                                continue
                            validate_row_provenance(
                                root, row.get(field), f"normalized row {line_no} {field}",
                                source_record_id, expected_timestamp, raw_hashes, errors,
                            )
                    elif context_tier:
                        for field in PIT_FIELDS:
                            if field not in row:
                                errors.append(f"T2 normalized row {line_no} missing timestamp field: {field}")
                        for field in ("source_public_at", "known_at"):
                            value = row.get(field)
                            if not isinstance(value, str) or not value.strip():
                                errors.append(f"T2 normalized row {line_no} must explicitly state {field} or UNKNOWN")
                            elif value.strip().upper() not in {"UNKNOWN", "UNAVAILABLE", "NULL"} and parse_timestamp(value) is None:
                                errors.append(
                                    f"T2 normalized row {line_no} {field} must be UNKNOWN or a timezone-aware ISO-8601 timestamp"
                                )
                        observed = row.get("observed_at", row.get("captured_at"))
                        if parse_timestamp(observed) is None:
                            errors.append(f"T2 normalized row {line_no} requires timezone-aware observed_at/captured_at")
                        if parse_timestamp(row.get("captured_at")) is None:
                            errors.append(f"T2 normalized row {line_no} requires timezone-aware captured_at")
                        public_at = parse_timestamp(row.get("source_public_at"))
                        known_at = parse_timestamp(row.get("known_at"))
                        captured_at = parse_timestamp(row.get("captured_at"))
                        if public_at and known_at and known_at < public_at:
                            errors.append(f"T2 normalized row {line_no} known_at precedes source_public_at")
                        if known_at and captured_at and captured_at < known_at:
                            errors.append(f"T2 normalized row {line_no} captured_at precedes known_at")
                    else:
                        observed = row.get("observed_at", row.get("captured_at"))
                        if parse_timestamp(observed) is None:
                            errors.append(f"T3 normalized row {line_no} requires timezone-aware observed_at/captured_at")
                if row_count == 0:
                    # A genuinely empty T2/T3 acquisition is valid only when
                    # every task explicitly records an acquired empty payload.
                    # Empty files without that task-level evidence remain blocked.
                    all_tasks_empty_acquired = bool(tasks) and all(
                        task.get("status") == "empty_response_acquired"
                        or (
                            task.get("status") == "skipped_completed"
                            and task.get("completed_status") == "empty_response_acquired"
                        )
                        for task in tasks if isinstance(task, dict)
                    ) and all(isinstance(task, dict) for task in tasks)
                    if strict_tier or not all_tasks_empty_acquired:
                        errors.append(
                            "normalized data contains no rows without fully acquired empty-response tasks"
                        )
        except OSError as exc:
            errors.append(f"normalized file unreadable: {exc}")

    if strict_tier and manifest.get("strict_pit_ready") is not True:
        errors.append("strict_pit_ready is not true for T1_CORE_FACTS")
    if not strict_tier and manifest.get("strict_pit_ready") is not False:
        errors.append(f"{tier} must declare strict_pit_ready=false; source timestamps remain preserved without claiming strict PIT certification")

    # C7: source smoke and durable checkpoint continuation are required.
    # An artificial forced process kill is not a universal provider capability.
    tests = manifest.get("tests")
    if not isinstance(tests, dict):
        errors.append("tests must be an object")
    else:
        required_test_flags = ["unit_tests_passed", "live_api_passed"]
        required_run_ids = ["unit_test_run_id", "live_run_id"]
        for key in required_test_flags:
            if tests.get(key) is not True:
                errors.append(f"tests.{key} is not true")
        for key in required_run_ids:
            value = tests.get(key)
            if not isinstance(value, str) or not value.isdigit():
                errors.append(f"tests.{key} must be a numeric GitHub Actions run id")
        if verify_github_runs:
            repository = repository or os.environ.get("GITHUB_REPOSITORY")
            token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            if not repository or not token:
                errors.append("GitHub Actions run authenticity requires GITHUB_REPOSITORY and GITHUB_TOKEN (actions:read)")
            else:
                for key in required_run_ids:
                    value = tests.get(key)
                    if isinstance(value, str) and value.isdigit():
                        verify_github_action_run(value, repository, token, f"tests.{key}", errors, urlopen_fn)

    # Report acquisition integrity separately from point-in-time suitability.
    # T3 is an auxiliary observation feed and is not certified for strict PIT;
    # T2 may be usable with explicit timestamp limitations but remains LIMITED.
    pit_markers = (
        "PIT", "source_public_at", "known_at", "captured_at",
        "observed_at", "timestamp", "strict_pit_ready",
    )
    pit_errors = [item for item in errors if any(marker in item for marker in pit_markers)]
    collection_errors = [item for item in errors if item not in pit_errors]
    coverage_complete = isinstance(coverage, dict) and coverage.get("complete") is True
    request_execution_complete = (
        isinstance(coverage, dict)
        and coverage.get("request_execution_complete") is True
        and isinstance(coverage.get("calendar_dates_enumerated"), int)
        and not isinstance(coverage.get("calendar_dates_enumerated"), bool)
        and coverage.get("calendar_dates_enumerated", 0) > 0
        and coverage.get("date_requests_completed") == coverage.get("calendar_dates_enumerated")
    )
    if collection_errors:
        collection_status = "BLOCKED"
    elif not coverage_complete and not (contract_version == "v2" and not strict_tier and request_execution_complete):
        collection_status = "PARTIAL"
    else:
        collection_status = "PASS"
    if auxiliary_tier:
        pit_status = "NOT_APPLICABLE"
    elif strict_tier:
        pit_status = "STRICT_READY" if not pit_errors and manifest.get("strict_pit_ready") is True else "NOT_READY"
    else:
        pit_status = "LIMITED" if not pit_errors else "NOT_READY"

    return {
        "dataset_id": manifest.get("dataset_id"),
        "acceptance_tier": tier,
        "contract_version": contract_version,
        # CONTRACT-v2.1 separates acquisition acceptance from PIT suitability.
        # A domain may have a complete, auditable collection while remaining
        # unavailable for strict PIT use; PIT-only errors must not erase the
        # independently valid collection result.
        "status": (
            "PASS" if collection_status == "PASS" else
            "PARTIAL" if collection_status == "PARTIAL" else
            "BLOCKED"
        ) if contract_version == "v2" else ("PASS" if not errors else "BLOCKED"),
        "collection_status": collection_status,
        "pit_status": pit_status,
        "collection_errors": collection_errors,
        "pit_errors": pit_errors,
        "task_count": len(tasks),
        "raw_file_verified": raw_path is not None,
        "normalized_file_verified": normalized_path is not None,
        "strict_pit_ready": pit_status == "STRICT_READY",
        "coverage_complete": coverage_complete,
        "request_execution_complete": request_execution_complete,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="path to manifest.json")
    args = parser.parse_args()
    result = validate(args.manifest)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
