"""Early repricing evidence fusion for main-wave research.

Ranks independently observable evidence without requiring a rigid long-base shape.
This is an observation/ranking layer only: it never emits a trade signal.
"""
from __future__ import annotations

from typing import Any


def _num(value: Any):
    try:
        number = float(value)
        return number if number == number and abs(number) != float("inf") else None
    except (TypeError, ValueError):
        return None


def evaluate_early_repricing(*, asof_date: str,
                             technical_path_evidence: dict | None,
                             dynamic_base_candidates: dict | None,
                             fundamental_events: list | None) -> dict:
    """Score evidence groups available at the as-of date; missing data is neutral.

    Catalyst events count only when PIT timing and company-benefit linkage are
    explicitly verified. Events disclosed after asof_date are excluded.
    Scores are research priorities, not calibrated probabilities.
    """
    asof = str(asof_date or "")[:10]
    tech = technical_path_evidence or {}
    paths = (dynamic_base_candidates or {}).get("paths") or {}
    evidence = []
    missing = []

    def add(group: str, points: float, detail: str):
        evidence.append({"group": group, "points": points, "detail": detail})

    if tech.get("status") != "AVAILABLE":
        missing.append("技术路径数据不可用")
    else:
        returns = tech.get("returns") or {}
        breakout = _num((tech.get("breakout") or {}).get("close_vs_prior_60d_high_pct"))
        trend = tech.get("trend_recovery") or {}
        downside = tech.get("downside_exhaustion") or {}
        vol = tech.get("volatility") or {}
        consolidation = tech.get("consolidation_duration_sensitivity") or {}

        if breakout is not None and breakout > 0:
            add("价格突破", 1.25 if breakout <= 5 else 0.75,
                f"收盘高于此前60交易日高点{breakout:.2f}%")
        elif breakout is None:
            missing.append("此前60交易日高点比较缺失")

        r20, r60 = _num(returns.get("return_20d_pct")), _num(returns.get("return_60d_pct"))
        if r20 is not None and r60 is not None and r20 > 0 and r60 > 0:
            add("中短期动量", 1.0, f"20/60交易日收益均为正（{r20:.2f}%/{r60:.2f}%）")
        elif r20 is None or r60 is None:
            missing.append("20/60交易日收益数据不完整")

        ma20 = _num(trend.get("close_vs_ma20_pct"))
        slope = _num(trend.get("ma20_vs_prior_ma20_pct"))
        if ma20 is not None and slope is not None and ma20 > 0 and slope > 0:
            add("趋势修复", 0.75, "收盘站上20日均线且均线抬升")
        elif ma20 is None or slope is None:
            missing.append("均线趋势证据不完整")

        low_change = _num(downside.get("recent_20d_low_vs_prior_60d_low_pct"))
        if low_change is not None and low_change > 0:
            add("低点抬高", 0.75, f"近期低点较此前低点抬高{low_change:.2f}%")

        ratio = _num(vol.get("recent_to_prior_volatility_ratio"))
        if ratio is not None and ratio < 0.85:
            add("波动收敛", 0.5, f"近期波动率/此前波动率={ratio:.2f}")

        best_base = []
        for key in ("BOX_BASE", "RISING_LOWS", "VOLATILITY_CONTRACTION", "FALSE_BREAK_RECLAIM"):
            if (paths.get(key) or {}).get("status") == "CANDIDATE":
                best_base.append(key)
        if best_base:
            add("底部结构辅助", min(1.0, 0.35 * len(best_base)),
                "、".join(best_base))

        valid_consolidations = [
            item for item in consolidation.values()
            if isinstance(item, dict) and isinstance(item.get("sessions"), int)
            and item["sessions"] >= 20 and _num(item.get("range_width_pct")) is not None
            and _num(item.get("range_width_pct")) <= 30
        ]
        if valid_consolidations:
            longest = max(valid_consolidations, key=lambda x: x["sessions"])
            add("弹性整理", 0.5,
                f"存在{longest['sessions']}交易日、区间宽度不超过30%的整理")

    # Explicit allowlists prevent negative disclosures from being scored as catalysts.
    event_groups = {
        "技术进展": ({"technology_breakthrough", "prototype_completed", "customer_sample_started", "product_reliability_qualified"}, 1.5),
        "客户认证": ({"customer_qualification_passed", "design_win", "new_customer_added"}, 2.0),
        "订单交付": ({"order_activity_increased", "order_confirmed", "repeat_order", "customer_demand_increased"}, 2.5),
        "量产兑现": ({"mass_production_started", "capacity_ramp", "capacity_utilization_improved"}, 2.5),
        "融资扩产": ({"financing", "capex"}, 0.75),
        "业绩改善": ({"revenue_growth", "profit_growth", "earnings_guidance_raised", "deducted_profit_recovery", "margin_improvement", "operating_cashflow_improved"}, 2.0),
        # Transaction proposals/signings can move expectations before closing;
        # this is deliberately a smaller, separate catalyst group, not proof
        # of asset contribution, consolidation, or realized synergy.
        "产业景气": ({"industry_demand_recovery", "industry_supply_tightening", "industry_price_recovery", "industry_inventory_decline", "industry_share_gain"}, 1.5),
        "资产重估预期": ({"acquisition", "asset_injection_proposed", "business_transformation_proposed", "control_change_proposed", "material_asset_restructuring_proposed"}, 1.0),
    }
    negative_types = {
        "customer_validation_failed", "order_cancelled", "production_delay",
        "profit_quality_deteriorated", "operating_cashflow_declined", "dilution_risk",
        "capacity_underutilized", "customer_loss", "guidance_cut", "profit_decline",
        "impairment", "project_suspended",
    }
    verified_events = []
    counter_evidence = []
    for event in fundamental_events or []:
        if not isinstance(event, dict):
            continue
        public_date = str(event.get("first_public_date") or "")[:10]
        if (not public_date or not asof or public_date > asof
                or event.get("pit_verified") is not True
                or event.get("beneficiary_verified") is not True
                or event.get("evidence_grade") not in ("A", "B")
                or not event.get("source_url")):
            continue
        event_type = str(event.get("event_type") or "").lower()
        row = {"first_public_date": public_date, "event_type": event.get("event_type"),
               "event_id": event.get("event_id"), "source_url": event.get("source_url"),
               "age_sessions": event.get("_age_sessions")}
        if event_type in negative_types or event.get("direction") == "negative":
            counter_evidence.append(row)
            continue
        for group, (allowed_types, points) in event_groups.items():
            if event_type in allowed_types:
                verified_events.append({**row, "group": group, "points": points})
                break
    # One event category contributes once; repeated headlines do not inflate score.
    for group, (allowed_types, points) in event_groups.items():
        matching = [x for x in verified_events if x["group"] == group]
        if matching:
            add(group, points, f"{len(matching)}条同期可用、A/B级且有来源的正向经营事件")
    score = round(sum(x["points"] for x in evidence), 2)
    independent_groups = {x["group"] for x in evidence}
    if score >= 4.5 and len(independent_groups) >= 3:
        tier = "多类证据共振观察"
    elif score >= 2.5 and len(independent_groups) >= 2:
        tier = "增强观察"
    elif score >= 1.0:
        tier = "初步观察"
    else:
        tier = "证据不足"

    return {
        "asof_date": asof or None,
        "status": "AVAILABLE",
        "tier": tier,
        "evidence_score": score,
        "evidence_group_count": len(independent_groups),
        "evidence": evidence,
        "verified_pit_event_count": len(verified_events),
        # Several metrics copied from one filing are not independent temporal
        # confirmation. Count distinct public disclosure dates separately.
        "verified_pit_disclosure_date_count": len({x["first_public_date"] for x in verified_events}),
        "verified_pit_source_count": len({x["source_url"] for x in verified_events}),
        "verified_pit_events": verified_events,
        "counter_evidence": counter_evidence,
        "counter_evidence_count": len(counter_evidence),
        "missing_evidence": missing,
        "score_interpretation": "研究排序分，不是上涨概率、胜率或买卖信号；缺失数据不按负分处理。",
        "trade_signal": "NONE",
    }
