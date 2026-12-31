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
    payload = load_json_evidence(root, reference, label, errors)
    if payload is None:
        return
    required = (
        "coverage_schema", "method", "requested_start", "requested_end",
        "expected_units", "observed_units", "missing_units",
        "expected_units_file", "observed_units_file", "source_url",
        "universe_source_snapshot",
    )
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
        isinstance(method, str)
        and method.startswith("per-")
        and method.endswith("durable checkpoint")
    )
    if method not in {"cursor", "full_dump", "date_window", "snapshot"} and not durable_unit_mode:
        errors.append(f"{label} method must match a supported pagination mode")
    expected = payload.get("expected_units")
    observed = payload.get("observed_units")
    missing = payload.get("missing_units")
    for field, value in (("expected_units", expected), ("observed_units", observed), ("missing_units", missing)):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"{label} {field} must be a non-negative integer")
    if expected == 0:
        errors.append(f"{label} expected_units must be positive")
    if isinstance(expected, int) and isinstance(observed, int) and observed != expected:
        errors.append(f"{label} observed_units does not reconcile to expected_units")
    if missing != 0:
        errors.append(f"{label} missing_units must be zero")
    expected_path = contained_file(root, payload.get("expected_units_file"), f"{label}.expected_units_file", errors)
    observed_path = contained_file(root, payload.get("observed_units_file"), f"{label}.observed_units_file", errors)

    def read_units(path: Path | None, field_name: str) -> dict[str, tuple[int, str]]:
        units: dict[str, tuple[int, str]] = {}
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
                    unit_id, year, entity_id = row.get("unit_id"), row.get("year"), row.get("entity_id")
                    if not isinstance(unit_id, str) or not unit_id.strip():
                        errors.append(f"{label}.{field_name} row {line_no} missing unit_id")
                        continue
                    if unit_id in units:
                        errors.append(f"{label}.{field_name} contains duplicate unit_id: {unit_id}")
                        continue
                    if not isinstance(year, int) or isinstance(year, bool) or not isinstance(entity_id, str) or not entity_id.strip():
                        errors.append(f"{label}.{field_name} row {line_no} requires integer year and non-empty entity_id")
                        continue
                    units[unit_id] = (year, entity_id)
        except OSError as exc:
            errors.append(f"{label}.{field_name} unreadable: {exc}")
        return units

    expected_rows = read_units(expected_path, "expected_units_file")
    observed_rows = read_units(observed_path, "observed_units_file")
    snapshot_path = contained_file(
        root, payload.get("universe_source_snapshot"),
        f"{label}.universe_source_snapshot", errors,
    )
    snapshot_rows: dict[str, tuple[int, str]] = {}
    if snapshot_path is not None:
        try:
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            if not isinstance(snapshot, dict) or snapshot.get("snapshot_schema") != "longxing.official-universe-snapshot.v1":
                errors.append(f"{label} universe_source_snapshot has invalid schema")
            elif snapshot.get("source_url") != payload.get("source_url"):
                errors.append(f"{label} universe snapshot source_url does not match coverage source_url")
            else:
                units = snapshot.get("units")
                if not isinstance(units, list) or not units:
                    errors.append(f"{label} universe snapshot must contain non-empty units")
                else:
                    for index, unit in enumerate(units):
                        if not isinstance(unit, dict):
                            errors.append(f"{label} universe snapshot unit {index} must be an object")
                            continue
                        unit_id, year, entity_id = unit.get("unit_id"), unit.get("year"), unit.get("entity_id")
                        if (not isinstance(unit_id, str) or not unit_id.strip()
                                or not isinstance(year, int) or isinstance(year, bool)
                                or not isinstance(entity_id, str) or not entity_id.strip()):
                            errors.append(f"{label} universe snapshot unit {index} has invalid identity fields")
                            continue
                        if unit_id in snapshot_rows:
                            errors.append(f"{label} universe snapshot contains duplicate unit_id: {unit_id}")
                            continue
                        snapshot_rows[unit_id] = (year, entity_id)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"{label} universe_source_snapshot is unreadable JSON: {exc}")
    if expected_path is not None and observed_path is not None:
        if len(expected_rows) != expected:
            errors.append(f"{label} expected_units count does not match expected_units_file")
        if len(observed_rows) != observed:
            errors.append(f"{label} observed_units count does not match observed_units_file")
        missing_ids = set(expected_rows) - set(observed_rows)
        unexpected_ids = set(observed_rows) - set(expected_rows)
        changed_ids = {unit_id for unit_id in set(expected_rows) & set(observed_rows) if expected_rows[unit_id] != observed_rows[unit_id]}
        if missing_ids or unexpected_ids or changed_ids:
            errors.append(
                f"{label} expected/observed unit reconciliation mismatch: "
                f"missing={len(missing_ids)}, unexpected={len(unexpected_ids)}, changed={len(changed_ids)}"
            )
        if snapshot_path is not None and snapshot_rows != expected_rows:
            errors.append(f"{label} expected-unit ledger does not match authoritative universe snapshot units")
        start_year = int(str(window.get("start"))[:4]) if isinstance(window, dict) and str(window.get("start", ""))[:4].isdigit() else None
        end_year = int(str(window.get("end"))[:4]) if isinstance(window, dict) and str(window.get("end", ""))[:4].isdigit() else None
        years = {year for year, _ in expected_rows.values()}
        entities = {entity for _, entity in expected_rows.values()}
        if len(years) < 2:
            errors.append(f"{label} expected-unit evidence must span at least two distinct years")
        if len(entities) < 2:
            errors.append(f"{label} expected-unit evidence must span at least two distinct entities")
        if start_year is not None and any(year < start_year or (end_year is not None and year > end_year) for year in years):
            errors.append(f"{label} sampled expected-unit years fall outside manifest time_window")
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
        elif method == "cursor" and pages < 2:
            errors.append(f"{label} cursor coverage requires at least two fetched pages")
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
    elif strict_tier or contract_version == "v2":
        # CONTRACT-v2 is the common 33-domain full-history gate. T2/T3 may
        # retain UNKNOWN publication/known-at timestamps, but they may not
        # pass with sampled/partial history or an unverified empty window.
        if coverage.get("complete") is not True:
            errors.append("coverage.complete is not true; CONTRACT-v2 requires reconciled full-history coverage for every domain")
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
            # T1 corporate facts require a source-wide cursor or immutable dump.
            # T2/T3 providers legitimately expose historical date windows or
            # periodic snapshots; CONTRACT-v2 still enforces PIT, coverage,
            # hashes and forced-resume evidence for those modes.
            allowed_modes = (
                {"cursor", "full_dump"}
                if tier == "T1_CORE_FACTS"
                else {"cursor", "full_dump", "date_window", "snapshot"}
            )
            mode = pagination.get("mode")
            durable_unit_mode = (
                isinstance(mode, str)
                and mode.startswith("per-")
                and mode.endswith("durable checkpoint")
            )
            if mode not in allowed_modes and not (tier != "T1_CORE_FACTS" and durable_unit_mode):
                errors.append(f"{tier} pagination.mode is unsupported")
            if durable_unit_mode:
                tasks = manifest.get("tasks")
                if isinstance(tasks, list) and tasks:
                    pagination.setdefault("units_fetched", len(tasks))
            if pagination.get("resume_verified") is not True or pagination.get("resumed") is not True:
                errors.append(f"{tier} cross-run checkpoint resume has not been verified")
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

    # C7: source smoke is universal; forced-kill proof is mandatory for T1/T2,
    # while short-cycle auxiliary feeds may use their declared lightweight cadence.
    tests = manifest.get("tests")
    if not isinstance(tests, dict):
        errors.append("tests must be an object")
    else:
        required_test_flags = ["unit_tests_passed", "live_api_passed"]
        required_run_ids = ["unit_test_run_id", "live_run_id"]
        if not auxiliary_tier or contract_version == "v2":
            required_test_flags.append("forced_kill_resume_passed")
            required_run_ids.append("forced_kill_resume_run_id")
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
        if not auxiliary_tier or contract_version == "v2":
            resume_payload = load_json_evidence(
                root, tests.get("forced_kill_resume_evidence"),
                "tests.forced_kill_resume_evidence", errors,
            )
            if resume_payload is not None:
                if resume_payload.get("resume_schema") != "longxing.forced-resume-evidence.v1":
                    errors.append("tests forced-resume evidence schema is invalid")
                if resume_payload.get("forced_kill") is not True or resume_payload.get("resumed") is not True:
                    errors.append("tests forced-resume evidence must prove forced_kill and resumed")
                duplicate_count = resume_payload.get("duplicate_primary_keys")
                if not isinstance(duplicate_count, int) or isinstance(duplicate_count, bool) or duplicate_count != 0:
                    errors.append("tests forced-resume evidence must report integer zero duplicate primary keys")
                for hash_field in ("pre_kill_checkpoint_sha256", "post_resume_checkpoint_sha256"):
                    digest = resume_payload.get(hash_field)
                    if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest.lower()):
                        errors.append(f"tests forced-resume evidence requires a valid {hash_field}")
                if resume_payload.get("run_id") != tests.get("forced_kill_resume_run_id"):
                    errors.append("tests forced-resume evidence run_id does not match manifest")

    return {
        "dataset_id": manifest.get("dataset_id"),
        "acceptance_tier": tier,
        "contract_version": contract_version,
        "status": "PASS" if not errors else "BLOCKED",
        "task_count": len(tasks),
        "raw_file_verified": raw_path is not None,
        "normalized_file_verified": normalized_path is not None,
        "strict_pit_ready": manifest.get("strict_pit_ready") is True,
        "coverage_complete": isinstance(coverage, dict) and coverage.get("complete") is True,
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
