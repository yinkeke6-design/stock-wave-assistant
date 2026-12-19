"""Point-in-Time 5-statement financial connector (strict NOTICE_DATE <= asof_date)."""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from .data_standard import code_to_em_secucode, http_request_cached, norm_code, parse_date, safe_float
from .baostock_financial_pit import query_baostock_pit_supplement


def _fetch_em_table_pit(
    report_name: str,
    secucode: str,
    asof: date,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    flt = urllib.parse.quote(f'(SECUCODE="{secucode}")(REPORT_DATE<=\'{asof.isoformat()}\')')
    url = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get"
        f"?reportName={report_name}&columns=ALL&filter={flt}"
        f"&sortColumns=REPORT_DATE&sortTypes=-1&pageSize=12"
    )
    body, meta = http_request_cached(url, cache_dir=cache_dir)
    if not body or meta.get("status") != 200:
        return {"status": "FAILED", "error": meta.get("error"), "url": url}
    try:
        payload = json.loads(body)
    except Exception:
        return {"status": "FAILED", "error": "invalid_json", "url": url}
    rows = (payload.get("result") or {}).get("data") or []
    return filter_pit_financial_rows(rows, asof, source_url=url)


def filter_pit_financial_rows(
    rows: List[Dict[str, Any]],
    asof: date,
    *,
    source_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Pure PIT filter usable directly in tests (supports fault injection)."""
    pit_rows = []
    future_notice_blocked = 0
    future_report_blocked = 0
    missing_notice_blocked = 0
    missing_report_blocked = 0
    post_asof_update_blocked = 0
    quarantined_rows = []

    for r in rows:
        rd = parse_date(r.get("REPORT_DATE") or r.get("statDate"))
        nd = parse_date(r.get("NOTICE_DATE") or r.get("pubDate"))
        if not nd:
            missing_notice_blocked += 1
            continue
        if not rd:
            missing_report_blocked += 1
            continue
        if nd > asof:
            future_notice_blocked += 1
            continue
        if rd and rd > asof:
            future_report_blocked += 1
            continue
        upd = parse_date(r.get("UPDATE_DATE"))
        if upd and upd > asof:
            post_asof_update_blocked += 1
            quarantined_rows.append((rd, nd, r, upd))
            continue
        pit_rows.append((rd or nd, nd, r))

    if quarantined_rows:
        quarantined_rows.sort(key=lambda x: (x[0], x[1]), reverse=True)
        q_rd, q_nd, q_row, q_update = quarantined_rows[0]
        lag = (q_update - q_nd).days if q_update and q_nd else None
        note = (
            f"NOTICE_DATE ({q_nd.isoformat()}) <= asof ({asof.isoformat()}), "
            f"but Eastmoney UPDATE_DATE is {q_update.isoformat()} (+{lag}d). "
            "The vendor row was updated after the simulated date; the entire statement table is quarantined from strict PIT metrics."
        )
        return {
            "status": "PIT_UNVERIFIED", "reason": "post_asof_vendor_update_quarantined",
            "report_date": q_rd.isoformat(), "notice_date": q_nd.isoformat(),
            "update_date": q_update.isoformat(),
            "datatype": q_row.get("DATATYPE") or q_row.get("REPORT_TYPE"),
            "restatement_after_asof_warning": True, "lag_notice_to_update_days": lag,
            "restatement_risk_note": note, "rows_scanned": len(rows),
            "rows_pit_available": len(pit_rows), "future_notice_blocked": future_notice_blocked,
            "future_report_blocked": future_report_blocked, "missing_notice_blocked": missing_notice_blocked,
            "missing_report_blocked": missing_report_blocked,
            "post_asof_update_blocked": post_asof_update_blocked, "row": {}, "_pit_rows": [],
            "source_url": source_url,
        }

    if not pit_rows:
        return {
            "status": "NOT_AVAILABLE",
            "reason": "no_disclosed_financial_row_on_or_before_asof",
            "rows_scanned": len(rows),
            "future_notice_blocked": future_notice_blocked,
            "future_report_blocked": future_report_blocked,
            "missing_notice_blocked": missing_notice_blocked,
            "missing_report_blocked": missing_report_blocked,
            "post_asof_update_blocked": post_asof_update_blocked,
            "source_url": source_url,
        }

    pit_rows.sort(key=lambda x: (x[0], x[1]), reverse=True)
    latest_rd, latest_nd, latest = pit_rows[0]
    upd = parse_date(latest.get("UPDATE_DATE"))
    restated_after_asof = bool(upd and upd > asof)
    lag_notice_to_update_days = (upd - latest_nd).days if (upd and latest_nd) else None

    if restated_after_asof:
        restatement_risk_note = (
            f"NOTICE_DATE ({latest_nd.isoformat()}) <= asof ({asof.isoformat()}), "
            f"but Eastmoney UPDATE_DATE is {upd.isoformat()} (+{lag_notice_to_update_days}d). "
            "Eastmoney RPT_F10_FINANCE_* keeps a single row per REPORT_DATE and overwrites UPDATE_DATE on comparative-period sync or restatement; verify raw periodic PDF when exact pre-restatement figures are required."
        )
    else:
        restatement_risk_note = "UPDATE_DATE <= asof or absent; no post-asof table overwrite timestamp detected."

    return {
        # Post-asof vendor updates may overwrite historical comparative values.
        # Quarantine such rows from strict point-in-time consumers.
        "status": "PIT_UNVERIFIED" if restated_after_asof else "AVAILABLE",
        "report_date": latest_rd.isoformat(),
        "notice_date": latest_nd.isoformat(),
        "update_date": upd.isoformat() if upd else None,
        "datatype": latest.get("DATATYPE") or latest.get("REPORT_TYPE"),
        "restatement_after_asof_warning": restated_after_asof,
        "lag_notice_to_update_days": lag_notice_to_update_days,
        "restatement_risk_note": restatement_risk_note,
        "rows_scanned": len(rows),
        "rows_pit_available": len(pit_rows),
        "future_notice_blocked": future_notice_blocked,
        "future_report_blocked": future_report_blocked,
        "missing_notice_blocked": missing_notice_blocked,
        "missing_report_blocked": missing_report_blocked,
        "post_asof_update_blocked": post_asof_update_blocked,
        "row": latest,
        "_pit_rows": [
            {"report_date": rd.isoformat(), "notice_date": nd.isoformat(),
             "update_date": parse_date(row.get("UPDATE_DATE")).isoformat() if parse_date(row.get("UPDATE_DATE")) else None,
             "row": row}
            for rd, nd, row in pit_rows
        ],
        "source_url": source_url,
    }



FINANCIAL_DIMENSION_FIELDS = {
    "profitability": ("parent_net_profit", "deduct_parent_net_profit", "roe_weighted_pct", "gross_margin_pct", "basic_eps"),
    "growth": ("revenue_yoy_pct", "parent_net_profit_yoy_pct", "deduct_net_profit_yoy_pct", "single_quarter_rev_yoy_pct", "single_quarter_deduct_profit_yoy_pct"),
    "operation": ("inventory_turnover", "ar_turnover", "total_asset_turnover"),
    "balance_sheet": ("total_assets", "total_liabilities", "total_parent_equity", "debt_to_asset_pct", "current_ratio"),
    "cash_flow": ("net_cash_operate", "ocf_to_revenue", "fcff_back", "end_cce"),
}


def assess_financial_dimension_coverage(metrics: Dict[str, Any], available_table_count: int, supplement_tables: int = 0, strict_supplement_tables: int = 0) -> Dict[str, Any]:
    """Report dimensions backed by at least one real, non-null PIT metric.

    A successful HTTP/table response is not sufficient: empty metric groups must
    not be advertised as available or allow the five-dimension gate to pass.
    """
    available_dimensions = []
    for dimension, fields in FINANCIAL_DIMENSION_FIELDS.items():
        values = metrics.get(dimension) or {}
        if any(values.get(field) is not None for field in fields):
            available_dimensions.append(dimension)
    missing_dimensions = [d for d in FINANCIAL_DIMENSION_FIELDS if d not in available_dimensions]
    complete = (available_table_count == 4 or strict_supplement_tables == 5) and not missing_dimensions
    if complete:
        status = "AVAILABLE"
    elif available_table_count or supplement_tables or available_dimensions:
        status = "PARTIAL"
    else:
        status = "NOT_AVAILABLE"
    return {
        "status": status,
        "available_dimensions": available_dimensions,
        "missing_dimensions": missing_dimensions,
        "five_dimensions_complete": complete,
    }

def strict_pit_baostock_metrics(supplement: Dict[str, Any]) -> Dict[str, Any]:
    """Only admit BaoStock metrics when explicit version evidence grants eligibility."""
    if supplement.get("strict_pit_eligible") is not True:
        return {}
    return supplement.get("mapped_metrics") or {}


def _filing_context_item(contexts: List[Dict[str, Any]], labels: tuple[str, ...]) -> Optional[Dict[str, Any]]:
    candidates = [x for x in contexts if x.get("label") in labels]
    if not candidates:
        return None
    label_priority = {label: index for index, label in enumerate(labels)}
    best = max(
        candidates,
        key=lambda x: (
            int(x.get("context_score", 0) or 0),
            -label_priority.get(x.get("label"), len(labels)),
        ),
    )
    return best if int(best.get("context_score", 0) or 0) >= 3 else None


def _filing_context_numbers(item: Optional[Dict[str, Any]]) -> List[float]:
    if not item:
        return []
    raw_values = item.get("numeric_tokens_after_label") or []
    if not raw_values:
        context = str(item.get("context") or "")
        label = str(item.get("label") or "")
        tail = context.split(label, 1)[1] if label and label in context else context
        raw_values = re.findall(r"\(?-?\d[\d,]*(?:\.\d+)?\)?%?", tail)
    numbers: List[float] = []
    for raw in raw_values:
        value = str(raw).replace("%", "").replace(",", "").strip()
        negative = value.startswith("(") and value.endswith(")")
        value = value.strip("()")
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        numbers.append(-abs(number) if negative else number)
    return numbers


def _filing_unit_scale(item: Optional[Dict[str, Any]]) -> Optional[float]:
    if not item:
        return None
    unit = str(item.get("unit_hint") or "")
    if "百万元" in unit:
        return 1_000_000.0
    if "千元" in unit:
        return 1_000.0
    if "万元" in unit:
        return 10_000.0
    if "亿元" in unit:
        return 100_000_000.0
    if unit == "元" or unit.endswith("元"):
        return 1.0
    return None


def _filing_balance_pair(contexts: List[Dict[str, Any]], labels: tuple[str, ...]) -> List[float]:
    """For combined+parent balance-sheet columns, use consolidated current and prior values."""
    item = _filing_context_item(contexts, labels)
    values = _filing_money_values(contexts, labels)
    if item and item.get("has_parent_company_columns") and len(values) >= 4:
        return [values[0], values[2]]
    return values[:2]


def _filing_money_values(contexts: List[Dict[str, Any]], labels: tuple[str, ...]) -> List[float]:
    item = _filing_context_item(contexts, labels)
    # Cross-verification is a trust boundary: never use flattened PDF tokens
    # unless both the table unit scope and numeric column mapping are verified.
    if not item or item.get("unit_hint_verified") is not True:
        return []
    if item.get("numeric_column_mapping_verified") is not True:
        return []
    scale = _filing_unit_scale(item)
    numbers = _filing_context_numbers(item)
    if scale is None:
        return []
    return [x * scale for x in numbers]


def _filing_raw_values(contexts: List[Dict[str, Any]], labels: tuple[str, ...]) -> List[float]:
    item = _filing_context_item(contexts, labels)
    if not item or item.get("numeric_column_mapping_verified") is not True:
        return []
    return _filing_context_numbers(item)


def _filing_period_matches(period: str, report_date: str) -> bool:
    p = re.sub(r"\s+", "", str(period or ""))
    if not p or report_date[:4] not in p:
        return False
    if report_date.endswith("-03-31"):
        return "季度" in p and ("一季度" in p or "第一季度" in p)
    if report_date.endswith("-06-30"):
        return "半年度" in p or "半年" in p or "中报" in p
    if report_date.endswith("-09-30"):
        return "三季度" in p or "第三季度" in p
    if report_date.endswith("-12-31"):
        return "年度" in p or p == report_date[:4] or p == f"{report_date[:4]}年"
    return False


def apply_cninfo_pdf_cross_verification(
    financials: Dict[str, Any],
    beneficiary: Dict[str, Any],
    asof_date: str,
) -> Dict[str, Any]:
    """Promote only BaoStock ratio fields that reconcile to the original PIT CNINFO filing PDF."""
    asof = parse_date(asof_date)
    supplement = financials.get("baostock_pit_supplement") or {}
    tables = supplement.get("tables") or {}
    table_names = ("profit", "growth", "operation", "balance", "cash_flow")
    table_rows = [tables.get(name) or {} for name in table_names]
    audit: Dict[str, Any] = {
        "status": "NOT_VERIFIED",
        "method": "Compare selected BaoStock ratios with ratios independently recalculated from the original CNINFO filing PDF.",
        "asof_date": asof.isoformat() if asof else asof_date,
        "checks": [],
        "verified_dimensions": [],
        "required_dimensions": ["profitability", "growth", "operation", "balance_sheet", "cash_flow"],
        "all_five_dimensions_verified": False,
    }
    if not asof or not supplement or any(row.get("status") != "AVAILABLE" for row in table_rows):
        audit["reason"] = "five BaoStock ratio tables are not all available at the simulated date"
        financials["cninfo_original_filing_cross_verification"] = audit
        return financials

    date_pairs = {(str(row.get("report_date") or ""), str(row.get("notice_date") or "")) for row in table_rows}
    if len(date_pairs) != 1:
        audit["reason"] = "BaoStock ratio tables do not share one report date and publication date"
        financials["cninfo_original_filing_cross_verification"] = audit
        return financials
    report_date, notice_date = next(iter(date_pairs))
    if not report_date or not notice_date or report_date > asof.isoformat() or notice_date > asof.isoformat():
        audit["reason"] = "BaoStock report or publication date is after asof_date"
        financials["cninfo_original_filing_cross_verification"] = audit
        return financials

    evidence_records = beneficiary.get("evidence_records") or []
    filing = next((
        row for row in evidence_records
        if row.get("text_extraction_status") == "EXTRACTED_TEXT"
        and row.get("published_date") == notice_date
        and _filing_period_matches(row.get("extracted_report_period") or row.get("title") or "", report_date)
        and row.get("financial_metric_contexts")
    ), None)
    if not filing:
        audit["reason"] = "no extracted original CNINFO periodic filing matches BaoStock report_date and notice_date"
        financials["cninfo_original_filing_cross_verification"] = audit
        return financials

    contexts = filing.get("financial_metric_contexts") or []
    revenue = _filing_money_values(contexts, ("营业总收入", "营业收入"))
    cost = _filing_money_values(contexts, ("营业成本",))
    parent_profit = _filing_money_values(
        contexts, ("归属于上市公司股东的净利润", "归属于上市公司股东的净利")
    )
    operating_cash = _filing_money_values(contexts, ("经营活动产生的现金流量净额",))
    assets = _filing_balance_pair(contexts, ("资产总额", "总资产"))
    liabilities = _filing_money_values(contexts, ("负债合计", "总负债"))
    current_assets = _filing_money_values(contexts, ("流动资产合计",))
    current_liabilities = _filing_money_values(contexts, ("流动负债合计",))
    inventory = _filing_balance_pair(contexts, ("存货",))
    receivables = _filing_balance_pair(contexts, ("应收账款",))
    roe_values = _filing_raw_values(contexts, ("加权平均净资产收益率",))

    pdf_metrics: Dict[str, Optional[float]] = {
        "gross_margin_pct": (revenue[0] - cost[0]) / revenue[0] * 100.0 if revenue and cost and revenue[0] else None,
        "roe_weighted_pct": roe_values[0] if roe_values else None,
        "parent_net_profit_yoy_pct": ((parent_profit[0] - parent_profit[1]) / abs(parent_profit[1])) * 100.0 if len(parent_profit) >= 2 and parent_profit[1] else None,
        "inventory_turnover": cost[0] / ((inventory[0] + inventory[1]) / 2.0) if cost and len(inventory) >= 2 and inventory[0] + inventory[1] else None,
        "ar_turnover": revenue[0] / ((receivables[0] + receivables[1]) / 2.0) if revenue and len(receivables) >= 2 and receivables[0] + receivables[1] else None,
        "total_asset_turnover": revenue[0] / ((assets[0] + assets[1]) / 2.0) if revenue and len(assets) >= 2 and assets[0] + assets[1] else None,
        "current_ratio": current_assets[0] / current_liabilities[0] if current_assets and current_liabilities and current_liabilities[0] else None,
        "debt_to_asset_pct": liabilities[0] / assets[0] * 100.0 if liabilities and assets and assets[0] else None,
        "ocf_to_revenue": operating_cash[0] / revenue[0] if operating_cash and revenue and revenue[0] else None,
    }

    profit_values = tables["profit"].get("values") or {}
    growth_values = tables["growth"].get("values") or {}
    operation_values = tables["operation"].get("values") or {}
    balance_values = tables["balance"].get("values") or {}
    cash_values = tables["cash_flow"].get("values") or {}
    provider_metrics: Dict[str, Optional[float]] = {
        "gross_margin_pct": safe_float(profit_values.get("gpMargin")) * 100.0 if safe_float(profit_values.get("gpMargin")) is not None else None,
        "roe_weighted_pct": safe_float(profit_values.get("roeAvg")) * 100.0 if safe_float(profit_values.get("roeAvg")) is not None else None,
        "parent_net_profit_yoy_pct": safe_float(growth_values.get("YOYPNI")) * 100.0 if safe_float(growth_values.get("YOYPNI")) is not None else None,
        "inventory_turnover": safe_float(operation_values.get("INVTurnRatio")),
        "ar_turnover": safe_float(operation_values.get("NRTurnRatio")),
        "total_asset_turnover": safe_float(operation_values.get("AssetTurnRatio")),
        "current_ratio": safe_float(balance_values.get("currentRatio")),
        "debt_to_asset_pct": safe_float(balance_values.get("liabilityToAsset")) * 100.0 if safe_float(balance_values.get("liabilityToAsset")) is not None else None,
        "ocf_to_revenue": safe_float(cash_values.get("CFOToOR")),
    }
    dimension_by_metric = {
        "gross_margin_pct": "profitability", "roe_weighted_pct": "profitability",
        "parent_net_profit_yoy_pct": "growth",
        "inventory_turnover": "operation", "ar_turnover": "operation", "total_asset_turnover": "operation",
        "current_ratio": "balance_sheet", "debt_to_asset_pct": "balance_sheet",
        "ocf_to_revenue": "cash_flow",
    }
    percent_metrics = {"gross_margin_pct", "roe_weighted_pct", "parent_net_profit_yoy_pct", "debt_to_asset_pct"}
    for metric, dimension in dimension_by_metric.items():
        pdf_value = pdf_metrics.get(metric)
        provider_value = provider_metrics.get(metric)
        if pdf_value is None or provider_value is None:
            matched = False
            difference = None
            reason = "missing original filing value or provider ratio"
            tolerance = None
        else:
            difference = abs(pdf_value - provider_value)
            absolute_tolerance = 0.08 if metric in percent_metrics else 0.02
            relative_tolerance = 0.015
            tolerance = max(absolute_tolerance, abs(provider_value) * relative_tolerance)
            matched = difference <= tolerance
            reason = None if matched else "recalculated value differs from provider ratio beyond tolerance"
        audit["checks"].append({
            "metric": metric, "dimension": dimension, "pdf_recalculated_value": round(pdf_value, 8) if pdf_value is not None else None,
            "provider_value": round(provider_value, 8) if provider_value is not None else None,
            "absolute_difference": round(difference, 8) if difference is not None else None,
            "tolerance": round(tolerance, 8) if tolerance is not None else None,
            "matched": matched, "reason": reason,
        })

    required_per_dimension = {
        "profitability": 2, "growth": 1, "operation": 3, "balance_sheet": 2, "cash_flow": 1,
    }
    for dimension, required_count in required_per_dimension.items():
        dim_checks = [x for x in audit["checks"] if x["dimension"] == dimension]
        if len(dim_checks) == required_count and all(x["matched"] for x in dim_checks):
            audit["verified_dimensions"].append(dimension)
    all_verified = len(audit["verified_dimensions"]) == 5
    audit.update({
        "status": "VERIFIED" if all_verified else "NOT_VERIFIED",
        "all_five_dimensions_verified": all_verified,
        "filing_title": filing.get("title"),
        "filing_published_date": notice_date,
        "report_date": report_date,
        "filing_url": filing.get("url"),
    })
    supplement["cross_source_audit"] = audit
    if not all_verified:
        supplement["strict_pit_eligible"] = False
        supplement["version_fidelity"] = "UNVERIFIED"
        supplement["version_fidelity_reason"] = "At least one required financial-dimension ratio did not reconcile to the original CNINFO filing PDF; all BaoStock values remain excluded from strict metrics."
        financials["cninfo_original_filing_cross_verification"] = audit
        return financials

    verified_fields = (
        "roe_weighted_pct", "gross_margin_pct", "parent_net_profit_yoy_pct",
        "inventory_turnover", "ar_turnover", "total_asset_turnover",
        "current_ratio", "debt_to_asset_pct", "ocf_to_revenue",
    )
    mapped = supplement.get("mapped_metrics") or {}
    mapped = {key: mapped.get(key) for key in verified_fields if mapped.get(key) is not None}
    supplement["mapped_metrics"] = mapped
    supplement["strict_pit_eligible"] = True
    supplement["version_fidelity"] = "CNINFO_ORIGINAL_FILING_CROSS_VERIFIED"
    supplement["version_fidelity_reason"] = "Only the listed BaoStock ratio fields are admitted: all were independently recalculated from the matching original CNINFO filing PDF and matched within explicit tolerances. Unchecked fields remain excluded."
    supplement["limitations"] = list(supplement.get("limitations") or []) + [
        "Cross-verification covers only the mapped ratio fields listed in mapped_metrics; it does not certify every provider field or replace complete original statements."
    ]

    metrics = financials.setdefault("metrics", {})
    metrics.setdefault("profitability", {}).update({
        key: mapped[key] for key in ("roe_weighted_pct", "gross_margin_pct") if key in mapped
    })
    metrics.setdefault("growth", {}).update({
        key: mapped[key] for key in ("parent_net_profit_yoy_pct",) if key in mapped
    })
    metrics.setdefault("operation", {}).update({
        key: mapped[key] for key in ("inventory_turnover", "ar_turnover", "total_asset_turnover") if key in mapped
    })
    metrics.setdefault("balance_sheet", {}).update({
        key: mapped[key] for key in ("current_ratio", "debt_to_asset_pct") if key in mapped
    })
    metrics.setdefault("cash_flow", {}).update({
        key: mapped[key] for key in ("ocf_to_revenue",) if key in mapped
    })
    available_table_count = sum(1 for row in (financials.get("tables_meta") or {}).values() if row.get("status") == "AVAILABLE")
    coverage = assess_financial_dimension_coverage(
        metrics, available_table_count=available_table_count,
        supplement_tables=int(supplement.get("table_count", 0) or 0),
        strict_supplement_tables=5,
    )
    financials.update(coverage)
    financials["status"] = coverage["status"]
    financials["source"] = "cninfo_original_filing_cross_verified_baostock_ratios"
    financials["verification_scope"] = "Nine selected key ratios across five dimensions were cross-checked against the matching original CNINFO PDF; this does not certify every BaoStock field or constitute complete raw statements."
    financials["cninfo_original_filing_cross_verification"] = audit
    financials.setdefault("pit_audit", {})["cninfo_original_filing_cross_verified"] = True
    return financials


def summarize_pit_audit(tables: Dict[str, Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Aggregate row-level PIT rejections, including unavailable/quarantined tables."""
    fields = ("future_notice_blocked", "future_report_blocked", "missing_notice_blocked", "missing_report_blocked", "post_asof_update_blocked")
    totals = {f"total_{field}": sum(int(v.get(field, 0) or 0) for v in tables.values()) for field in fields}
    return {
        "all_notice_dates_le_asof": all(
            (parse_date(v.get("notice_date")) <= asof)
            for v in tables.values()
            if v.get("status") == "AVAILABLE" and v.get("notice_date")
        ),
        "total_rows_scanned": sum(int(v.get("rows_scanned", 0) or 0) for v in tables.values()),
        **totals,
        "restatement_warnings_count": sum(bool(v.get("restatement_after_asof_warning")) for v in tables.values()),
    }


def _align_tables_to_common_report_date(tables: Dict[str, Dict[str, Any]]) -> tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Align every available statement table to one shared PIT REPORT_DATE."""
    aligned = {name: dict(value) for name, value in tables.items()}
    usable = {name: value for name, value in aligned.items()
              if value.get("status") == "AVAILABLE" and value.get("_pit_rows")}
    if not usable:
        return aligned, {"status": "NO_COMMON_REPORT_PERIOD", "common_report_date": None, "tables_aligned": []}
    date_sets = [set(row["report_date"] for row in value["_pit_rows"]) for value in usable.values()]
    common = set.intersection(*date_sets) if date_sets else set()
    if not common:
        for value in usable.values():
            value["status"] = "PIT_UNVERIFIED"
            value["reason"] = "No common REPORT_DATE across available statement tables; mixed-period metrics suppressed."
            value["row"] = {}
        return aligned, {"status": "NO_COMMON_REPORT_PERIOD", "common_report_date": None, "tables_aligned": []}
    target = max(common)
    aligned_names = []
    for name, value in usable.items():
        matches = [row for row in value["_pit_rows"] if row["report_date"] == target]
        selected = max(matches, key=lambda row: row["notice_date"])
        value["row"] = selected["row"]
        value["report_date"] = selected["report_date"]
        value["notice_date"] = selected["notice_date"]
        value["update_date"] = selected.get("update_date")
        aligned_names.append(name)
    return aligned, {"status": "ALIGNED_COMMON_REPORT_PERIOD", "common_report_date": target,
                     "tables_aligned": sorted(aligned_names)}


def query_pit_financials(
    code: str,
    asof_date: str,
    *,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Query 5 financial dimensions (main ratios/profit/growth/operation/balance/cashflow) strictly <= asof_date."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        raise ValueError(f"Invalid code={code} or asof_date={asof_date}")

    secucode = code_to_em_secucode(normed)
    main_res = _fetch_em_table_pit("RPT_F10_FINANCE_MAINFINADATA", secucode, asof, cache_dir=cache_dir)
    inc_res = _fetch_em_table_pit("RPT_F10_FINANCE_GINCOME", secucode, asof, cache_dir=cache_dir)
    bal_res = _fetch_em_table_pit("RPT_F10_FINANCE_GBALANCE", secucode, asof, cache_dir=cache_dir)
    cf_res = _fetch_em_table_pit("RPT_F10_FINANCE_GCASHFLOW", secucode, asof, cache_dir=cache_dir)

    tables = {"main_indicators": main_res, "income": inc_res, "balance": bal_res, "cash_flow": cf_res}
    tables, report_period_alignment = _align_tables_to_common_report_date(tables)
    main_res, inc_res, bal_res, cf_res = tables["main_indicators"], tables["income"], tables["balance"], tables["cash_flow"]
    available_tables = [k for k, v in tables.items() if v.get("status") == "AVAILABLE"]
    # BaoStock pubDate/statDate are date filters only. They do not prove that
    # historical values are immutable or version-preserved; keep this supplement
    # out of strict PIT metrics until independent version evidence exists.
    baostock_supplement = query_baostock_pit_supplement(normed, asof.isoformat())
    supplement_tables = baostock_supplement.get("table_count", 0)
    if not available_tables and not supplement_tables:
        return {
            "status": "NOT_AVAILABLE",
            "code": normed,
            "asof_date": asof.isoformat(),
            "reason": "No verified Eastmoney statements or BaoStock PIT ratio rows on or before asof_date",
            "tables_checked": {k: v.get("status") for k, v in tables.items()},
            "tables_meta": {
                k: {
                    "status": v.get("status"),
                    "rows_scanned": v.get("rows_scanned", 0),
                    "future_notice_blocked": v.get("future_notice_blocked", 0),
                    "future_report_blocked": v.get("future_report_blocked", 0),
                    "missing_notice_blocked": v.get("missing_notice_blocked", 0),
                    "missing_report_blocked": v.get("missing_report_blocked", 0),
                    "restatement_after_asof_warning": v.get("restatement_after_asof_warning", False),
                }
                for k, v in tables.items()
            },
            "pit_audit": summarize_pit_audit(tables, asof),
            "report_period_alignment": report_period_alignment,
            "baostock_pit_supplement": baostock_supplement,
        }

    # Never read Eastmoney rows quarantined because UPDATE_DATE is after the
    # simulated decision date. Their values may have been overwritten later.
    m = main_res.get("row", {}) if main_res.get("status") == "AVAILABLE" else {}
    inc = inc_res.get("row", {}) if inc_res.get("status") == "AVAILABLE" else {}
    bal = bal_res.get("row", {}) if bal_res.get("status") == "AVAILABLE" else {}
    cf = cf_res.get("row", {}) if cf_res.get("status") == "AVAILABLE" else {}

    metrics = {
        "profitability": {
            "report_date": inc_res.get("report_date") or main_res.get("report_date"),
            "notice_date": inc_res.get("notice_date") or main_res.get("notice_date"),
            "operate_income": safe_float(inc.get("OPERATE_INCOME")),
            "parent_net_profit": safe_float(inc.get("PARENT_NETPROFIT")),
            "deduct_parent_net_profit": safe_float(inc.get("DEDUCT_PARENT_NETPROFIT")),
            "roe_weighted_pct": safe_float(m.get("ROEJQ")),
            "gross_margin_pct": safe_float(m.get("XSMLL")),
            "basic_eps": safe_float(m.get("EPSJB")),
        },
        "growth": {
            "revenue_yoy_pct": safe_float(m.get("TOTALOPERATEREVETZ")),
            "parent_net_profit_yoy_pct": safe_float(m.get("PARENTNETPROFITTZ")),
            "deduct_net_profit_yoy_pct": safe_float(m.get("KCFJCXSYJLRTZ")),
            "single_quarter_rev_yoy_pct": safe_float(m.get("DJD_TOI_YOY")),
            "single_quarter_deduct_profit_yoy_pct": safe_float(m.get("DJD_DPNP_YOY")),
        },
        "operation": {
            "inventory_turnover": safe_float(m.get("CHZZL")),
            "ar_turnover": safe_float(m.get("YSZKZZL")),
            "total_asset_turnover": safe_float(m.get("TOAZZL")),
        },
        "balance_sheet": {
            "report_date": bal_res.get("report_date"),
            "notice_date": bal_res.get("notice_date"),
            "total_assets": safe_float(bal.get("TOTAL_ASSETS")),
            "total_liabilities": safe_float(bal.get("TOTAL_LIABILITIES")),
            "total_parent_equity": safe_float(bal.get("TOTAL_PARENT_EQUITY")),
            "monetary_funds": safe_float(bal.get("MONETARYFUNDS")),
            "inventory": safe_float(bal.get("INVENTORY")),
            "cip": safe_float(bal.get("CIP")),
            "debt_to_asset_pct": safe_float(m.get("ZCFZL")),
            "current_ratio": safe_float(m.get("LD")),
        },
        "cash_flow": {
            "report_date": cf_res.get("report_date"),
            "notice_date": cf_res.get("notice_date"),
            "net_cash_operate": safe_float(cf.get("NETCASH_OPERATE")),
            "capex_construct_long_asset": safe_float(cf.get("CONSTRUCT_LONG_ASSET")),
            "ocf_to_revenue": safe_float(m.get("JYXJLYYSR")),
            "fcff_back": safe_float(m.get("FCFF_BACK")),
            "end_cce": safe_float(cf.get("END_CCE")),
        },
    }

    # Do not inject BaoStock values into strict PIT metrics without evidence
    # that the exact historical version was preserved as originally disclosed.
    bs_metrics = strict_pit_baostock_metrics(baostock_supplement)
    metric_targets = [
        (("profitability", "roe_weighted_pct"), "roe_weighted_pct"),
        (("profitability", "gross_margin_pct"), "gross_margin_pct"),
        (("growth", "parent_net_profit_yoy_pct"), "parent_net_profit_yoy_pct"),
        (("operation", "inventory_turnover"), "inventory_turnover"),
        (("operation", "ar_turnover"), "ar_turnover"),
        (("operation", "total_asset_turnover"), "total_asset_turnover"),
        (("balance_sheet", "debt_to_asset_pct"), "debt_to_asset_pct"),
        (("balance_sheet", "current_ratio"), "current_ratio"),
        (("cash_flow", "ocf_to_revenue"), "ocf_to_revenue"),
    ]
    for (dimension, field), source_field in metric_targets:
        value = bs_metrics.get(source_field)
        if value is not None:
            metrics[dimension][field] = value
    for dimension, table_name in (
        ("profitability", "profit"), ("growth", "growth"),
        ("operation", "operation"), ("balance_sheet", "balance"),
        ("cash_flow", "cash_flow"),
    ):
        bs_table = (baostock_supplement.get("tables") or {}).get(table_name) or {}
        if bs_table.get("status") == "AVAILABLE":
            metrics[dimension]["report_date"] = metrics[dimension].get("report_date") or bs_table.get("report_date")
            metrics[dimension]["notice_date"] = metrics[dimension].get("notice_date") or bs_table.get("notice_date")

    restatement_warnings = [k for k, v in tables.items() if v.get("restatement_after_asof_warning")]
    all_nd_le_asof = all(
        (parse_date(v.get("notice_date")) <= asof)
        for v in tables.values()
        if v.get("status") == "AVAILABLE" and v.get("notice_date")
    )

    coverage = assess_financial_dimension_coverage(metrics, len(available_tables), supplement_tables)

    return {
        "status": coverage["status"],
        "code": normed,
        "asof_date": asof.isoformat(),
        "available_dimensions": coverage["available_dimensions"],
        "missing_dimensions": coverage["missing_dimensions"],
        "five_dimensions_complete": coverage["five_dimensions_complete"],
        "tables_meta": {
            k: {
                "status": v.get("status"),
                "report_date": v.get("report_date"),
                "notice_date": v.get("notice_date"),
                "update_date": v.get("update_date"),
                "datatype": v.get("datatype"),
                "rows_scanned": v.get("rows_scanned", 0),
                "future_notice_blocked": v.get("future_notice_blocked", 0),
                "future_report_blocked": v.get("future_report_blocked", 0),
                "missing_notice_blocked": v.get("missing_notice_blocked", 0),
                "missing_report_blocked": v.get("missing_report_blocked", 0),
                "restatement_after_asof_warning": v.get("restatement_after_asof_warning", False),
                "lag_notice_to_update_days": v.get("lag_notice_to_update_days"),
                "restatement_risk_note": v.get("restatement_risk_note"),
            }
            for k, v in tables.items()
        },
        "pit_audit": summarize_pit_audit(tables, asof),
        "report_period_alignment": report_period_alignment,
        "restatement_warnings": restatement_warnings,
        "baostock_pit_supplement": baostock_supplement,
        "metrics": metrics,
        "source": "eastmoney_datacenter_5dim_pit",
    }
