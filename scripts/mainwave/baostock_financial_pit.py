"""Supplemental BaoStock financial ratios with unverified historical version fidelity.

pubDate/statDate are disclosure/report-period filters, not proof that the
provider preserves the originally disclosed numeric values across later queries.
This module intentionally does not claim immutable snapshots or full statements.
"""
from __future__ import annotations

import time
from datetime import date
from typing import Any, Dict

from .data_standard import parse_date, safe_float

METHODS = {
    "profit": "query_profit_data",
    "growth": "query_growth_data",
    "operation": "query_operation_data",
    "balance": "query_balance_data",
    "cash_flow": "query_cash_flow_data",
}


def _pct(value: Any):
    number = safe_float(value)
    return round(number * 100.0, 6) if number is not None else None


def query_baostock_pit_supplement(code: str, asof_date: str) -> Dict[str, Any]:
    """Return date-filtered BaoStock ratio rows; numeric-version fidelity is unverified."""
    asof = parse_date(asof_date)
    if not asof:
        raise ValueError(f"Invalid asof_date={asof_date}")
    try:
        import baostock as bs
    except Exception as exc:
        return {"status": "NOT_AVAILABLE", "reason": f"baostock_import_failed: {exc}"}

    login = bs.login()
    if getattr(login, "error_code", None) != "0":
        return {"status": "NOT_AVAILABLE", "reason": f"baostock_login_failed: {getattr(login, 'error_msg', '')}"}

    result: Dict[str, Any] = {
        "status": "PARTIAL",
        "source": "BaoStock_PIT_financial_ratio_APIs",
        "asof_date": asof.isoformat(),
        "point_in_time_rule": "pubDate <= asof_date AND statDate <= asof_date; latest statDate then pubDate",
        "strict_pit_eligible": False,
        "version_fidelity": "UNVERIFIED",
        "version_fidelity_reason": "pubDate/statDate constrain dates but do not prove historical numeric values are immutable or preserve original filing versions; no independently verified version archive is attached.",
        "tables": {},
        "limitations": [
            "BaoStock endpoints provide ratio/selected profit fields, not complete raw income, balance-sheet or cash-flow statements.",
            "Returned values are not eligible for strict PIT strategy metrics until original-version preservation is independently demonstrated.",
            "Missing absolute statement values remain unavailable; this supplement never upgrades full financial completeness.",
        ],
    }
    try:
        for table, method in METHODS.items():
            candidates = []
            errors = []
            for year in (asof.year - 1, asof.year):
                for quarter in range(1, 5):
                    try:
                        rs = getattr(bs, method)(code=code, year=year, quarter=quarter)
                        if getattr(rs, "error_code", None) != "0":
                            raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
                        fields = list(rs.fields)
                        while rs.next():
                            row = dict(zip(fields, rs.get_row_data()))
                            pub = parse_date(row.get("pubDate"))
                            stat = parse_date(row.get("statDate"))
                            if pub and stat and pub <= asof and stat <= asof:
                                candidates.append((stat, pub, row))
                    except Exception as exc:
                        errors.append({"year": year, "quarter": quarter, "error": str(exc)[:180]})
                    time.sleep(0.10)
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            chosen = candidates[0] if candidates else None
            result["tables"][table] = {
                "status": "AVAILABLE" if chosen else "NOT_AVAILABLE",
                "report_date": chosen[0].isoformat() if chosen else None,
                "notice_date": chosen[1].isoformat() if chosen else None,
                "rows_pit_available": len(candidates),
                "values": chosen[2] if chosen else {},
                "errors": errors,
            }
    finally:
        try:
            bs.logout()
        except Exception:
            pass

    result["table_count"] = sum(v["status"] == "AVAILABLE" for v in result["tables"].values())
    result["all_five_ratio_tables_available"] = result["table_count"] == 5
    # Deliberately PARTIAL: ratio tables are not the complete five-dimension statements.
    result["mapped_metrics"] = {
        "roe_weighted_pct": _pct((result["tables"]["profit"]["values"] or {}).get("roeAvg")),
        "gross_margin_pct": _pct((result["tables"]["profit"]["values"] or {}).get("gpMargin")),
        "parent_net_profit_yoy_pct": _pct((result["tables"]["growth"]["values"] or {}).get("YOYPNI")),
        "inventory_turnover": safe_float((result["tables"]["operation"]["values"] or {}).get("INVTurnRatio")),
        "ar_turnover": safe_float((result["tables"]["operation"]["values"] or {}).get("NRTurnRatio")),
        "total_asset_turnover": safe_float((result["tables"]["operation"]["values"] or {}).get("AssetTurnRatio")),
        "debt_to_asset_pct": _pct((result["tables"]["balance"]["values"] or {}).get("liabilityToAsset")),
        "current_ratio": safe_float((result["tables"]["balance"]["values"] or {}).get("currentRatio")),
        "quick_ratio": safe_float((result["tables"]["balance"]["values"] or {}).get("quickRatio")),
        "cash_ratio": safe_float((result["tables"]["balance"]["values"] or {}).get("cashRatio")),
        "ocf_to_revenue": safe_float((result["tables"]["cash_flow"]["values"] or {}).get("CFOToOR")),
    }
    return result
