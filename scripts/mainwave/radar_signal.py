"""4-tier Main-Wave Radar classifier strictly consuming PIT data (zero forward leakage)."""
from __future__ import annotations

from typing import Any, Dict, List


def _pit_filing_quality_fields(beneficiary: Dict[str, Any], notice_date: Any, asof_date: Any) -> Dict[str, Any]:
    """Extract only explicitly disclosed quality fields from the matching PIT CNINFO filing."""
    if not notice_date or not asof_date or str(notice_date) > str(asof_date):
        return {}
    filing = next((
        row for row in (beneficiary.get("evidence_records") or [])
        if row.get("text_extraction_status") == "EXTRACTED_TEXT"
        and row.get("published_date") == str(notice_date)
        and row.get("published_date") <= str(asof_date)
        and row.get("financial_metric_contexts")
    ), None)
    if not filing:
        return {}
    contexts = filing.get("financial_metric_contexts") or []

    def numbers(item: Dict[str, Any]) -> List[float]:
        values = []
        for raw in item.get("numeric_tokens_after_label") or []:
            try:
                token = str(raw).replace(",", "").replace("%", "").strip()
                # Chinese listed-company statements frequently encode negative
                # amounts in accounting parentheses, e.g. (6,048.41).
                accounting_negative = token.startswith("(") and token.endswith(")")
                if accounting_negative:
                    token = token[1:-1].strip()
                value = float(token)
                values.append(-abs(value) if accounting_negative else value)
            except (TypeError, ValueError):
                continue
        return values

    def best(labels: tuple[str, ...]) -> Dict[str, Any] | None:
        rows = [x for x in contexts if x.get("label") in labels]
        return max(rows, key=lambda x: int(x.get("context_score", 0) or 0)) if rows else None

    result: Dict[str, Any] = {}
    revenue = best(("营业收入", "营业总收入"))
    rev_values = numbers(revenue) if revenue else []
    # Text-only PDF extraction does not preserve table-cell coordinates. The
    # first two numbers after a label cannot safely be assumed to be current
    # period and prior-year period (or even the same consolidated statement).
    if revenue and len(rev_values) >= 2:
        if revenue.get("numeric_column_mapping_verified") is True and rev_values[1] != 0:
            result["revenue_yoy_pct"] = (rev_values[0] / rev_values[1] - 1.0) * 100.0
        else:
            result["revenue_yoy_pct_status"] = "UNVERIFIED_COLUMN_MAPPING"

    cash = best(("经营活动产生的现金流量净额",))
    cash_values = numbers(cash) if cash else []
    if cash_values:
        unit = str((cash or {}).get("unit_hint") or "")
        scale = (
            100000000.0 if "亿元" in unit
            else (1000000.0 if "百万元" in unit
                  else (10000.0 if "万元" in unit
                        else (1000.0 if "千元" in unit
                              else (1.0 if unit == "元" else None))))
        )
        if scale is not None and cash.get("unit_hint_verified") is True and cash.get("numeric_column_mapping_verified") is True:
            result["net_cash_operate"] = cash_values[0] * scale
        elif scale is not None and cash.get("unit_hint_verified") is not True:
            result["net_cash_operate_candidate"] = cash_values[0]
            result["net_cash_operate_status"] = "UNVERIFIED_UNIT_SCOPE"
        elif scale is not None:
            result["net_cash_operate_candidate"] = cash_values[0]
            result["net_cash_operate_status"] = "UNVERIFIED_COLUMN_MAPPING"
        if len(cash_values) >= 2:
            if cash.get("numeric_column_mapping_verified") is True and cash_values[1] != 0:
                result["ocf_yoy_pct"] = (cash_values[0] / cash_values[1] - 1.0) * 100.0
            else:
                result["ocf_yoy_pct_status"] = "UNVERIFIED_COLUMN_MAPPING"

    # The net-profit context contains the comparative summary table. Match the
    # explicit扣非 row rather than treating nearby net-profit values as扣非 values.
    for item in contexts:
        raw_context = str(item.get("context") or "")
        compact = "".join(raw_context.split())
        phrase = "归属于上市公司股东的扣除非经常性损益的净利润"
        pos = compact.find(phrase)
        if pos < 0:
            continue
        tail = compact[pos + len(phrase):]
        found = __import__("re").match(r"([+-]?\d[\d,]*(?:\.\d+)?)\s*([+-]?\d[\d,]*(?:\.\d+)?)\s*(不适用|[-+]?\d+(?:\.\d+)?%?)?", tail)
        if not found:
            continue
        try:
            deduct_candidate = float(found.group(1).replace(",", ""))
            if item.get("numeric_column_mapping_verified") is True:
                result["deduct_parent_net_profit"] = deduct_candidate
            else:
                result["deduct_parent_net_profit_candidate"] = deduct_candidate
                result["deduct_parent_net_profit_status"] = "UNVERIFIED_COLUMN_MAPPING"
        except ValueError:
            pass
        if found.group(3) == "不适用":
            result["deduct_net_profit_yoy_pct_status"] = "NOT_APPLICABLE"
        elif found.group(3):
            try:
                result["deduct_net_profit_yoy_pct"] = float(found.group(3).replace("%", ""))
            except ValueError:
                pass
        break
    if result:
        result["source"] = {
            "type": "CNINFO_ORIGINAL_PIT_FILING_TEXT",
            "title": filing.get("title"),
            "published_date": filing.get("published_date"),
            "url": filing.get("url"),
            "report_period": filing.get("extracted_report_period"),
        }
    return result


def generate_main_wave_signal(
    *,
    policy: Dict[str, Any],
    pit_industry: Dict[str, Any],
    beneficiary: Dict[str, Any],
    financials: Dict[str, Any],
    institutional_flow: Dict[str, Any],
    institutional_research: Dict[str, Any] | None = None,
    technical: Dict[str, Any],
    industry_chain: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Generate 4-tier Main-Wave Radar strictly from PIT-verified inputs."""
    reasons: List[str] = []
    unmet: List[str] = []
    risk_flags: List[str] = []

    b_status = beneficiary.get("beneficiary_status", "UNVERIFIED")
    beneficiary_ok = b_status in ("DIRECT_BUSINESS", "DISCLOSED_ORDER", "PRODUCT_TECH_RELATED")
    if beneficiary_ok:
        reasons.append(f"真实受益证据={b_status} ({beneficiary.get('confidence_level')})")
    else:
        unmet.append(f"真实受益未充分核验 ({b_status})")

    fin_ok = financials.get("status") in ("AVAILABLE", "PARTIAL")
    m_prof = (financials.get("metrics") or {}).get("profitability") or {}
    m_grow = (financials.get("metrics") or {}).get("growth") or {}
    rev_yoy = m_grow.get("revenue_yoy_pct")
    np_yoy = m_grow.get("parent_net_profit_yoy_pct")
    m_cash = (financials.get("metrics") or {}).get("cash_flow") or {}
    deduct_yoy = m_grow.get("deduct_net_profit_yoy_pct")
    deduct_profit = m_prof.get("deduct_parent_net_profit")
    operating_cash = m_cash.get("net_cash_operate")
    ocf_yoy = m_cash.get("ocf_yoy_pct")
    filing_quality = _pit_filing_quality_fields(
        beneficiary,
        m_prof.get("notice_date"),
        (policy.get("asof_date") or (policy.get("verified_policies") or [{}])[0].get("published_date")),
    )
    rev_yoy = rev_yoy if rev_yoy is not None else filing_quality.get("revenue_yoy_pct")
    deduct_profit = deduct_profit if deduct_profit is not None else filing_quality.get("deduct_parent_net_profit")
    deduct_yoy = deduct_yoy if deduct_yoy is not None else filing_quality.get("deduct_net_profit_yoy_pct")
    operating_cash = operating_cash if operating_cash is not None else filing_quality.get("net_cash_operate")
    ocf_yoy = ocf_yoy if ocf_yoy is not None else filing_quality.get("ocf_yoy_pct")
    quality_fields = {
        "revenue_yoy_pct": rev_yoy,
        "parent_net_profit_yoy_pct": np_yoy,
        "deduct_parent_net_profit": deduct_profit,
        "deduct_net_profit_yoy_pct": deduct_yoy,
        "net_cash_operate": operating_cash,
        "ocf_yoy_pct": ocf_yoy,
    }
    explicit_na_fields = [
        key for key in ("deduct_net_profit_yoy_pct",)
        if quality_fields.get(key) is None
        and filing_quality.get(key + "_status") == "NOT_APPLICABLE"
    ]
    missing_quality_fields = [
        key for key, value in quality_fields.items()
        if value is None and key not in explicit_na_fields
    ]
    financial_quality_flags: List[str] = []
    if deduct_profit is not None and deduct_profit < 0:
        financial_quality_flags.append("扣非归母净利润为负")
    if deduct_yoy is not None and deduct_yoy < 0:
        financial_quality_flags.append("扣非归母净利润同比恶化")
    if ocf_yoy is not None and ocf_yoy < 0:
        financial_quality_flags.append("经营活动现金流同比下降")
    financial_quality_complete = not missing_quality_fields
    financial_quality_non_adverse = financial_quality_complete and not financial_quality_flags
    if missing_quality_fields:
        unmet.append("核心盈利质量字段不完整：" + "、".join(missing_quality_fields))
    if financial_quality_complete and financial_quality_flags:
        unmet.append("核心盈利质量存在不利信号，暂不允许主升浪确认：" + "、".join(financial_quality_flags))
    if not fin_ok:
        unmet.append("PIT财务数据缺失")
    else:
        if rev_yoy is not None and rev_yoy < -15:
            risk_flags.append(f"营收同比下滑 ({rev_yoy:.2f}%)")
        if np_yoy is not None and np_yoy < -30:
            risk_flags.append(f"归母净利润同比大幅下滑 ({np_yoy:.2f}%)")
        if (rev_yoy or 0) > 10 or (np_yoy or 0) > 15:
            reasons.append(f"PIT业绩增长(营收YoY={rev_yoy}%, 净利YoY={np_yoy}%)")

    tech_ok = technical.get("status") == "COMPUTED_REAL_OHLCV"
    if not tech_ok:
        unmet.append("历史量价行情缺失")
    else:
        breadth = technical.get("market_breadth") or {}
        if breadth.get("market_regime") == "RISK_OFF":
            risk_flags.append(f"市场广度处于RISK_OFF (B60={breadth.get('b60_pct')}%)")
        if technical.get("ma_bullish_aligned"):
            reasons.append("均线多头排列 (Close > MA20 > MA60 > MA120)")
        else:
            unmet.append("均线未形成多头排列")
        if (technical.get("vcp") or {}).get("vcp_contracting"):
            reasons.append(f"VCP波动收缩 ({technical['vcp'].get('contraction_ranges_pct')})")
        if technical.get("false_breakdown_reclaim"):
            reasons.append("存在假跌破后收复结构")
        if technical.get("pre_breakout_unusual_activity"):
            reasons.append(f"放量异动(日量比={technical.get('day_volume_ratio_vs_20d')})")

    inst_top10 = (institutional_flow.get("top10_freeholders_pit") or {}).get("institutional_count", 0)
    holder_chg = (institutional_flow.get("shareholder_concentration_pit") or {}).get("holder_qoq_chg_pct")
    if inst_top10 and inst_top10 >= 2:
        reasons.append(f"十大流通股东含{inst_top10}家机构")
    if holder_chg is not None and holder_chg < -5.0:
        reasons.append(f"股东户数环比筹码集中 ({holder_chg:.2f}%)")
    top10_flow = institutional_flow.get("top10_freeholders_pit") or {}
    inst_ratio_delta = top10_flow.get("institutional_hold_ratio_change_pct_points")
    if inst_ratio_delta is not None and inst_ratio_delta >= 0.5:
        reasons.append(f"十大流通股东内机构合计持股比例较上一期增加{inst_ratio_delta:.2f}个百分点（非日频资金流）")
    elif inst_ratio_delta is not None and inst_ratio_delta <= -0.5:
        unmet.append(f"十大流通股东内机构合计持股比例较上一期下降{abs(inst_ratio_delta):.2f}个百分点（非日频资金流）")
    lhb_pit = institutional_flow.get("dragon_tiger_list_pit") or {}
    session_windows = lhb_pit.get("trading_session_windows") or {}
    lhb_session_evidence: Dict[str, Any] = {
        "status": "NOT_AVAILABLE",
        "used_as_confirmation_gate": False,
        "count_semantics": "RAW_PROVIDER_RECORDS_NOT_VERIFIED_UNIQUE_EVENTS",
        "windows": {},
    }
    if (
        lhb_pit.get("pagination_complete_for_180_trading_session_window") is True
        and session_windows.get("status") == "AVAILABLE"
        and (lhb_pit.get("trading_calendar_audit") or {}).get("coverage_complete") is True
    ):
        lhb_session_evidence["status"] = "AVAILABLE"
        for session_count in (20, 60, 120, 180):
            raw_count = session_windows.get(f"raw_record_count_last_{session_count}_trading_sessions")
            window_status = session_windows.get(f"window_status_{session_count}_trading_sessions")
            lhb_session_evidence["windows"][str(session_count)] = {
                "raw_record_count": raw_count,
                "window_start": session_windows.get(f"window_start_{session_count}_trading_sessions"),
                "status": window_status,
            }
            if raw_count is not None and window_status == "AVAILABLE":
                reasons.append(
                    f"最近{session_count}个交易日龙虎榜原始记录={int(raw_count)}条"
                    "（按完整BaoStock交易日历计数；不是独立上榜次数，不代表净买入或资金净流入）"
                )
    elif lhb_pit:
        lhb_session_evidence["reason"] = (
            session_windows.get("reason")
            or "PAGINATION_OR_TRADING_CALENDAR_INCOMPLETE"
        )

    # Institutional research is a non-gating supporting evidence layer.
    # Only expose density when both provider pagination and the exchange calendar are complete.
    research = institutional_research or {}
    research_windows = research.get("trading_session_windows") or {}
    research_calendar = research.get("trading_calendar_audit") or {}
    research_available = (
        research.get("status") == "AVAILABLE"
        and research.get("pagination_complete") is True
        and research_windows.get("status") == "AVAILABLE"
        and research_calendar.get("coverage_complete") is True
    )
    research_evidence: Dict[str, Any] = {
        "status": research.get("status", "NOT_AVAILABLE"),
        "pagination_complete": research.get("pagination_complete"),
        "trading_calendar_complete": research_calendar.get("coverage_complete") is True,
        "used_as_confirmation_gate": False,
        "windows": {},
    }
    if research_available:
        for session_count in (20, 60, 120):
            metrics = research_windows.get(f"last_{session_count}_sessions")
            if metrics is None:
                research_evidence["windows"][str(session_count)] = "INSUFFICIENT_HISTORY"
                continue
            research_evidence["windows"][str(session_count)] = metrics
            activity_dates = int(metrics.get("distinct_activity_dates") or 0)
            institutions = int(metrics.get("distinct_institutions") or 0)
            reasons.append(
                f"最近{session_count}个交易日机构调研："
                f"{activity_dates}个调研日期、{institutions}家不同机构"
                "（按调研活动日期统计；仅作辅助证据，不构成确认门槛）"
            )
    elif research.get("status") in ("PARTIAL", "NOT_AVAILABLE"):
        research_evidence["diagnostic_reason"] = (
            research_windows.get("reason")
            or research.get("fetch_error")
            or "PROVIDER_OR_CALENDAR_DATA_UNAVAILABLE"
        )

    # Confirmation is an evidence-gated state, not a technical-pattern shortcut.
    policy_ok = policy.get("status") == "AVAILABLE"
    industry_ok = pit_industry.get("status") == "AVAILABLE"
    beneficiary_confirmation_grade = (
        beneficiary_ok
        and beneficiary.get("confidence_level") in ("A_VERIFIED", "B_AUTHORITATIVE")
    )
    chain_status = (industry_chain or {}).get("status", "NOT_AVAILABLE")
    chain_alignment = (industry_chain or {}).get("chain_alignment", "UNKNOWN_NO_POLICY_CONTEXT")
    # A taxonomy keyword match is a useful direct path. Cross-sector or legacy
    # classifications require authoritative issuer-level beneficiary evidence.
    chain_alignment_ok = (
        chain_status == "AVAILABLE"
        and (
            chain_alignment == "DIRECT_CSRC_INDUSTRY_MATCH"
            or beneficiary_confirmation_grade
        )
    )
    financial_complete = financials.get("status") == "AVAILABLE"
    if not policy_ok:
        unmet.append("政策/事件原文未达到点时可用状态")
    if not industry_ok:
        unmet.append("历史行业快照未达到点时可用状态")
    if not chain_alignment_ok:
        unmet.append("政策-历史行业链路未验证；跨行业/旧分类必须有A级或B级公司受益证据")
    if not financial_complete:
        unmet.append("五维点时财务未全部可用")
    if beneficiary_ok and not beneficiary_confirmation_grade:
        unmet.append("公司受益证据等级不足以确认启动")

    top10_pit = institutional_flow.get("top10_freeholders_pit") or {}
    holdernum_pit = institutional_flow.get("shareholder_concentration_pit") or {}
    # Shareholder-count concentration is not institutional ownership.
    # The confirmation gate must be backed by the actual PIT top-10 freeholder
    # table; holder-count data remains a separate supporting signal only.
    institutional_count = int(top10_pit.get("institutional_count") or 0)
    institutional_ratio = float(top10_pit.get("institutional_hold_ratio_pct") or 0)
    # This gate validates point-in-time disclosure availability, not bullishness.
    # A verified table with zero classified institutions is neutral evidence;
    # it must not exclude an otherwise valid main-wave candidate by itself.
    institutional_pit_available = top10_pit.get("status") == "AVAILABLE"
    institutional_presence_positive = institutional_count >= 1 and institutional_ratio > 0
    if not institutional_pit_available:
        unmet.append("点时十大流通股东披露数据不可核验")
    elif not institutional_presence_positive:
        reasons.append("已核验十大流通股东披露：未识别到正持股比例的机构股东（中性信息，不作为否决条件）")

    confirmation_gates = {
        "policy_pit_available": policy_ok,
        "industry_pit_available": industry_ok,
        "policy_industry_chain_consistent": chain_alignment_ok,
        "beneficiary_authoritative": beneficiary_confirmation_grade,
        "financial_five_dimensions_available": financial_complete,
        "financial_quality_disclosed": financial_quality_complete,
        "financial_quality_non_adverse": financial_quality_non_adverse,
        "institutional_pit_evidence_available": institutional_pit_available,
        "technical_real_ohlcv": tech_ok,
        "ma_bullish_aligned": bool(technical.get("ma_bullish_aligned")),
        "volume_or_vcp_trigger": bool(
            (technical.get("day_volume_ratio_vs_20d") or 0) >= 1.2
            or (technical.get("vcp") or {}).get("vcp_contracting")
        ),
        "no_risk_flags": not risk_flags,
    }

    # Missing evidence must never be silently promoted to a confirmed main wave.
    if not tech_ok or len(risk_flags) >= 2 or (risk_flags and not technical.get("ma_bullish_aligned")):
        tier = "RISK_WARNING"
    elif all(confirmation_gates.values()):
        tier = "MAIN_WAVE_CONFIRMATION"
    elif beneficiary_confirmation_grade and tech_ok and (
        (technical.get("vcp") or {}).get("vcp_contracting")
        or technical.get("false_breakdown_reclaim")
        or technical.get("pre_breakout_unusual_activity")
        or (technical.get("ma_bullish_aligned") and (technical.get("day_volume_ratio_vs_20d") or 0) >= 1.2)
    ):
        tier = "OBSERVATION_POOL"
    elif beneficiary_confirmation_grade and tech_ok and (
        technical.get("ma_bullish_aligned")
        or technical.get("pre_breakout_unusual_activity")
        or technical.get("false_breakdown_reclaim")
    ):
        tier = "PRE_LAUNCH_RADAR"
    else:
        tier = "NO_SIGNAL"

    return {
        "tier": tier,
        "signal_reason": ("PIT受益证据达到A/B级且存在真实量价前兆" if tier in ("OBSERVATION_POOL", "PRE_LAUNCH_RADAR", "MAIN_WAVE_CONFIRMATION") else ("风险条件阻断" if tier == "RISK_WARNING" else "缺少A/B级受益证据或有效技术前兆")),
        "pit_only_verified": all(confirmation_gates.values()),
        "confirmation_gates": confirmation_gates,
        "derived_financial_quality": {
            "revenue_yoy_pct": rev_yoy,
            "revenue_yoy_pct_status": filing_quality.get("revenue_yoy_pct_status"),
            "parent_net_profit_yoy_pct": np_yoy,
            "deduct_parent_net_profit": deduct_profit,
            "deduct_parent_net_profit_candidate": filing_quality.get("deduct_parent_net_profit_candidate"),
            "deduct_parent_net_profit_status": filing_quality.get("deduct_parent_net_profit_status"),
            "deduct_net_profit_yoy_pct": deduct_yoy,
            "deduct_net_profit_yoy_pct_status": filing_quality.get("deduct_net_profit_yoy_pct_status"),
            "net_cash_operate": operating_cash,
            "net_cash_operate_candidate": filing_quality.get("net_cash_operate_candidate"),
            "net_cash_operate_status": filing_quality.get("net_cash_operate_status"),
            "ocf_yoy_pct": ocf_yoy,
            "ocf_yoy_pct_status": filing_quality.get("ocf_yoy_pct_status"),
        },
        "financial_quality_assessment": {
            "status": ("PARTIAL" if not financial_quality_complete else ("ADVERSE" if financial_quality_flags else "AVAILABLE")),
            "confirmation_eligible": financial_quality_non_adverse,
            "required_fields": list(quality_fields.keys()),
            "missing_fields": missing_quality_fields,
            "not_applicable_fields": explicit_na_fields,
            "source": filing_quality.get("source"),
            "quality_flags": financial_quality_flags,
        },
        "institutional_research_evidence": research_evidence,
        "dragon_tiger_session_evidence": lhb_session_evidence,
        "reasons": reasons,
        "unmet_criteria": unmet,
        "risk_flags": risk_flags,
        "industry_snapshot_date": pit_industry.get("snapshot_date"),
        "industry_chain_status": chain_status,
        "industry_chain_alignment": chain_alignment,
        "financial_notice_date": m_prof.get("notice_date"),
    }
