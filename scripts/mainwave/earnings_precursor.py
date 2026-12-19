"""PIT financial precursor shadow observations; never a qualified driver or trade signal."""
from __future__ import annotations

from datetime import date
from typing import Any

POSITIVE_TYPES = {
    "revenue_growth", "profit_growth", "deducted_profit_recovery",
    "margin_improvement", "operating_cashflow_improved",
    "earnings_guidance_raised",
}
RISK_TYPES = {
    "profit_quality_deteriorated", "operating_cashflow_declined",
    "profit_decline", "guidance_cut", "impairment",
}


def _day(value: Any):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def evaluate_earnings_precursor_observation(*, asof_date: str, events: list | None) -> dict:
    """Summarize verified financial clues known as-of date without promoting them.

    Events are grouped by source URL so multiple metrics from one filing are not
    misrepresented as independent corroboration. The caller supplies the active
    PIT lookback; this function applies a second date/evidence gate.
    """
    asof = _day(asof_date)
    positive, risks, excluded = [], [], []
    for event in events or []:
        if not isinstance(event, dict):
            excluded.append({"reason": "INVALID_EVENT"})
            continue
        event_type = str(event.get("event_type") or "")
        public_day = _day(event.get("first_public_date"))
        reason = None
        if asof is None or public_day is None:
            reason = "MISSING_ASOF_OR_PUBLIC_DATE"
        elif public_day > asof:
            reason = "NOT_PUBLIC_ASOF"
        elif event.get("pit_verified") is not True or event.get("beneficiary_verified") is not True:
            reason = "PIT_OR_BENEFICIARY_NOT_VERIFIED"
        elif not event.get("source_url"):
            reason = "SOURCE_URL_MISSING"
        elif event.get("evidence_grade") not in ("A", "B"):
            reason = "EVIDENCE_GRADE_BELOW_B"
        if reason:
            excluded.append({"event_id": event.get("event_id"), "reason": reason})
            continue
        row = {
            "event_id": event.get("event_id"),
            "event_type": event_type,
            "first_public_date": str(event.get("first_public_date"))[:10],
            "evidence_grade": event.get("evidence_grade"),
            "source_url": event.get("source_url"),
            "metric_name": event.get("metric_name"),
            "metric_value": event.get("metric_value"),
            "comparison_value": event.get("comparison_value"),
            "direction": event.get("direction"),
            "limitations": event.get("limitations"),
        }
        if event_type in RISK_TYPES or event.get("direction") == "negative":
            risks.append(row)
        elif event_type in POSITIVE_TYPES:
            positive.append(row)

    source_urls = {row["source_url"] for row in positive}
    if positive and risks:
        status = "PRECURSOR_ONLY_MIXED_QUALITY"
    elif positive:
        status = "PRECURSOR_OBSERVED_UNCONFIRMED"
    elif risks:
        status = "FINANCIAL_RISK_OBSERVED"
    else:
        status = "NO_VERIFIED_FINANCIAL_PRECURSOR"

    return {
        "schema_version": "earnings-precursor-shadow-v1",
        "asof_date": str(asof_date)[:10],
        "status": status,
        "positive_evidence": positive,
        "negative_evidence": risks,
        "excluded_evidence": excluded,
        "positive_event_count": len(positive),
        "positive_independent_source_count": len(source_urls),
        "same_source_metrics_are_not_independent": True,
        "formal_driver_candidate": False,
        "qualified_mainwave_type": False,
        "trade_signal": "NONE",
        "interpretation": (
            "PIT financial precursor observation only. It does not establish orders, "
            "production, earnings acceleration, a causal main-wave driver, or a trade signal."
        ),
    }
