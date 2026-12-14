"""Real institutional holdings & Dragon-Tiger List (LHB) connector with strict PIT filtering."""

from __future__ import annotations

import json
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .data_standard import code_to_digits, code_to_em_secucode, http_request_cached, norm_code, parse_date, safe_float

INSTITUTIONAL_HOLDER_TYPES = (
    "证券投资基金",
    "全国社保基金",
    "社保基金",
    "保险",
    "QFII",
    "券商",
    "信托",
    "基金",
    "私募",
)

FORBIDDEN_FORWARD_PREFIXES = ("D1_", "D2_", "D3_", "D5_", "D10_", "D20_", "D30_")


def _is_institutional(holder_type: str, holder_name: str) -> bool:
    ht = str(holder_type or "")
    hn = str(holder_name or "")
    if any(k in ht for k in INSTITUTIONAL_HOLDER_TYPES):
        return True
    if any(k in hn for k in ("证券投资基金", "社保基金", "保险股份有限公司", "养老保险", "QFII")):
        return True
    return False


def filter_freeholders_pit(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Pure PIT filter for RPT_F10_EH_FREEHOLDERS (strict END_DATE <= asof AND NOTICE_DATE <= asof)."""
    freeholders_pit: List[Dict[str, Any]] = []
    future_notice_blocked = 0
    future_end_blocked = 0
    missing_notice_blocked = 0

    for r in rows:
        ed = parse_date(r.get("END_DATE"))
        nd = parse_date(r.get("NOTICE_DATE"))
        if not nd:
            missing_notice_blocked += 1
            continue
        if nd > asof:
            future_notice_blocked += 1
            continue
        if not ed or ed > asof:
            future_end_blocked += 1
            continue
        freeholders_pit.append(r)

    if not freeholders_pit:
        return {
            "status": "NOT_AVAILABLE",
            "rows_scanned": len(rows),
            "future_notice_blocked": future_notice_blocked,
            "future_end_blocked": future_end_blocked,
            "missing_notice_blocked": missing_notice_blocked,
        }

    end_dates = sorted({str(r["END_DATE"])[:10] for r in freeholders_pit}, reverse=True)
    latest_ed = end_dates[0]
    latest_group = [r for r in freeholders_pit if str(r["END_DATE"])[:10] == latest_ed]
    inst_holders = []
    inst_ratio_sum = 0.0
    for r in latest_group:
        ht = str(r.get("HOLDER_TYPE") or "")
        hn = str(r.get("HOLDER_NAME") or "")
        ratio = safe_float(r.get("HOLD_RATIO")) or 0.0
        if _is_institutional(ht, hn):
            inst_ratio_sum += ratio
            inst_holders.append({
                "rank": r.get("HOLDER_RANK"),
                "name": hn,
                "type": ht,
                "hold_ratio_pct": round(ratio, 4),
                "hold_num": safe_float(r.get("HOLD_NUM")),
                "change": r.get("HOLDNUM_CHANGE") or r.get("XZ"),
            })

    prev_inst_count = None
    prev_inst_ratio = None
    if len(end_dates) > 1:
        prev_group = [r for r in freeholders_pit if str(r["END_DATE"])[:10] == end_dates[1]]
        prev_inst = [
            r for r in prev_group
            if _is_institutional(str(r.get("HOLDER_TYPE") or ""), str(r.get("HOLDER_NAME") or ""))
        ]
        prev_inst_count = len(prev_inst)
        prev_inst_ratio = round(sum(safe_float(r.get("HOLD_RATIO")) or 0.0 for r in prev_inst), 4)

    return {
        "status": "AVAILABLE",
        "report_date": latest_ed,
        "notice_date": str(latest_group[0].get("NOTICE_DATE") or "")[:10],
        "rows_scanned": len(rows),
        "future_notice_blocked": future_notice_blocked,
        "future_end_blocked": future_end_blocked,
        "missing_notice_blocked": missing_notice_blocked,
        "top10_total_count": len(latest_group),
        "institutional_count": len(inst_holders),
        "institutional_hold_ratio_pct": round(inst_ratio_sum, 4),
        "prev_report_date": end_dates[1] if len(end_dates) > 1 else None,
        "prev_institutional_count": prev_inst_count,
        "prev_institutional_hold_ratio_pct": prev_inst_ratio,
        "institutional_holders": sorted(inst_holders, key=lambda x: x.get("rank") or 99),
    }


def filter_holdernum_pit(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Pure PIT filter for RPT_F10_EH_HOLDERNUM."""
    pit_hn = []
    future_notice_blocked = 0
    future_end_blocked = 0
    missing_notice_blocked = 0

    for r in rows:
        ed = parse_date(r.get("END_DATE"))
        nd = parse_date(r.get("NOTICE_DATE"))
        if not nd:
            missing_notice_blocked += 1
            continue
        if nd > asof:
            future_notice_blocked += 1
            continue
        if not ed or ed > asof:
            future_end_blocked += 1
            continue
        pit_hn.append((ed, nd, r))

    if not pit_hn:
        return {
            "status": "NOT_AVAILABLE",
            "rows_scanned": len(rows),
            "future_notice_blocked": future_notice_blocked,
            "future_end_blocked": future_end_blocked,
            "missing_notice_blocked": missing_notice_blocked,
        }

    pit_hn.sort(key=lambda x: (x[0], x[1]), reverse=True)
    ed, nd, cur = pit_hn[0]
    return {
        "status": "AVAILABLE",
        "report_date": ed.isoformat(),
        "notice_date": nd.isoformat(),
        "rows_scanned": len(rows),
        "future_notice_blocked": future_notice_blocked,
        "future_end_blocked": future_end_blocked,
        "missing_notice_blocked": missing_notice_blocked,
        "holder_total_num": cur.get("HOLDER_TOTAL_NUM"),
        "holder_qoq_chg_pct": safe_float(cur.get("TOTAL_NUM_RATIO")),
        "hold_focus": cur.get("HOLD_FOCUS"),
        "avg_free_shares": safe_float(cur.get("AVG_FREE_SHARES")),
    }


def filter_lhb_pit(rows: List[Dict[str, Any]], asof: date) -> Dict[str, Any]:
    """Pure PIT filter for RPT_DAILYBILLBOARD_DETAILSNEW (strict TRADE_DATE <= asof & zero D1..D30 columns)."""
    lhb_pit: List[Dict[str, Any]] = []
    future_trade_blocked = 0
    missing_date_blocked = 0

    for r in rows:
        td = parse_date(r.get("TRADE_DATE"))
        if not td:
            missing_date_blocked += 1
            continue
        if td > asof:
            future_trade_blocked += 1
            continue
        rec = {
            "trade_date": td.isoformat(),
            "explain": r.get("EXPLAIN"),
            "explanation": r.get("EXPLANATION"),
            "billboard_buy_amt": safe_float(r.get("BILLBOARD_BUY_AMT")),
            "billboard_sell_amt": safe_float(r.get("BILLBOARD_SELL_AMT")),
            "billboard_net_amt": safe_float(r.get("BILLBOARD_NET_AMT")),
            "deal_net_ratio_pct": safe_float(r.get("DEAL_NET_RATIO")),
        }
        assert not any(k.startswith(FORBIDDEN_FORWARD_PREFIXES) for k in rec), "Forward LHB key leaked"
        lhb_pit.append(rec)

    lookback_180 = (asof - timedelta(days=180)).isoformat()
    recent_180 = [x for x in lhb_pit if x["trade_date"] >= lookback_180]
    return {
        "status": "AVAILABLE" if lhb_pit else "NOT_AVAILABLE",
        "rows_scanned": len(rows),
        "future_trade_date_blocked": future_trade_blocked,
        "missing_date_blocked": missing_date_blocked,
        "total_events_le_asof": len(lhb_pit),
        "events_last_180d": len(recent_180),
        "latest_events": lhb_pit[:5],
        "zero_forward_columns_verified": True,
    }


def query_institutional_and_capital_flow(
    code: str,
    asof_date: str,
    *,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fetch PIT Top-10 circulating holders, shareholder concentration, and LHB records <= asof_date."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        raise ValueError(f"Invalid code={code} or asof_date={asof_date}")

    secucode = code_to_em_secucode(normed)
    digits = code_to_digits(normed)

    # 1. Top-10 circulating shareholders (strict END_DATE <= asof AND NOTICE_DATE <= asof)
    flt_fh = urllib.parse.quote(f'(SECUCODE="{secucode}")(END_DATE<=\'{asof.isoformat()}\')')
    url_fh = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get"
        f"?reportName=RPT_F10_EH_FREEHOLDERS&columns=ALL&filter={flt_fh}"
        f"&sortColumns=END_DATE&sortTypes=-1&pageSize=40"
    )
    body_fh, meta_fh = http_request_cached(url_fh, cache_dir=cache_dir)
    rows_fh = ((json.loads(body_fh)).get("result") or {}).get("data") or [] if (body_fh and meta_fh.get("status") == 200) else []
    top10_summary = filter_freeholders_pit(rows_fh, asof)

    # 2. Shareholder count & chip concentration (RPT_F10_EH_HOLDERNUM)
    url_hn = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get"
        f"?reportName=RPT_F10_EH_HOLDERNUM&columns=ALL&filter={flt_fh}"
        f"&sortColumns=END_DATE&sortTypes=-1&pageSize=12"
    )
    body_hn, meta_hn = http_request_cached(url_hn, cache_dir=cache_dir)
    rows_hn = ((json.loads(body_hn)).get("result") or {}).get("data") or [] if (body_hn and meta_hn.get("status") == 200) else []
    holder_num_summary = filter_holdernum_pit(rows_hn, asof)

    # 3. Dragon-Tiger List (RPT_DAILYBILLBOARD_DETAILSNEW) strictly TRADE_DATE <= asof
    flt_lhb = urllib.parse.quote(f'(SECURITY_CODE="{digits}")')
    url_lhb = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get"
        f"?reportName=RPT_DAILYBILLBOARD_DETAILSNEW&columns=ALL&filter={flt_lhb}"
        f"&sortColumns=TRADE_DATE&sortTypes=-1&pageSize=200"
    )
    body_lhb, meta_lhb = http_request_cached(url_lhb, cache_dir=cache_dir)
    rows_lhb = ((json.loads(body_lhb)).get("result") or {}).get("data") or [] if (body_lhb and meta_lhb.get("status") == 200) else []
    lhb_summary = filter_lhb_pit(rows_lhb, asof)

    has_real_inst = top10_summary["status"] == "AVAILABLE" or holder_num_summary["status"] == "AVAILABLE"
    return {
        "status": "PARTIAL" if has_real_inst else "NOT_AVAILABLE",
        "code": normed,
        "asof_date": asof.isoformat(),
        "top10_freeholders_pit": top10_summary,
        "shareholder_concentration_pit": holder_num_summary,
        "dragon_tiger_list_pit": lhb_summary,
        "pit_audit": {
            "top10_notice_le_asof": (
                parse_date(top10_summary.get("notice_date")) <= asof
                if top10_summary.get("notice_date")
                else None
            ),
            "holdernum_notice_le_asof": (
                parse_date(holder_num_summary.get("notice_date")) <= asof
                if holder_num_summary.get("notice_date")
                else None
            ),
            "total_future_notice_blocked": (
                top10_summary.get("future_notice_blocked", 0)
                + holder_num_summary.get("future_notice_blocked", 0)
            ),
            "total_future_lhb_blocked": lhb_summary.get("future_trade_date_blocked", 0),
            "zero_forward_columns_verified": True,
        },
        "unavailable_subsources": {
            "all_fund_holdings_complete": "NOT_AVAILABLE (quarterly all-fund holdings API not exposed in verified free datacenter tables; RPT_F10_EH_HOLDERS also excluded because NOTICE_DATE is null)",
            "northbound_daily_flow": "NOT_AVAILABLE (Stock Connect launched Nov 2014; per-stock historical net flow discontinued/not in dataset)",
            "intraday_tick_institutional_flow": "NOT_AVAILABLE (requires Level-2 vendor feed)",
        },
    }
