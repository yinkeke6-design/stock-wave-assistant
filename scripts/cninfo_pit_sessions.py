#!/usr/bin/env python3
"""Conservative PIT announcement-to-session mapping.

The caller must provide a complete, provenance-bearing session calendar for
the relevant exchange. A shared vendor proxy is not an independently verified
official exchange calendar; its limitations must remain explicit downstream.
This module never infers holidays, weekends, or sessions from calendar-day arithmetic.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date
from typing import Iterable


ALLOWED_TIME_QUALITY = {"DATE_ONLY", "CLOCK_TIME_UNVERIFIED"}


def first_eligible_session(
    announcement_date: str | date,
    time_quality: str,
    exchange_sessions: Iterable[str | date],
) -> str:
    """Return the first supplied exchange session strictly after publication date.

    DATE_ONLY and CLOCK_TIME_UNVERIFIED are treated identically. Even if a
    clock field exists, it is not trusted without independent official proof.
    Same-day eligibility is intentionally unsupported in this conservative
    first version. Missing/unknown time quality fails closed.
    """
    if time_quality not in ALLOWED_TIME_QUALITY:
        raise ValueError(
            "time_quality must be DATE_ONLY or CLOCK_TIME_UNVERIFIED; "
            "verified same-day handling is not implemented"
        )

    try:
        published = (
            announcement_date
            if isinstance(announcement_date, date)
            else date.fromisoformat(str(announcement_date)[:10])
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("announcement_date must be a valid YYYY-MM-DD date") from exc

    sessions = sorted({
        item if isinstance(item, date) else date.fromisoformat(str(item)[:10])
        for item in exchange_sessions
    })
    if not sessions:
        raise ValueError("exchange_sessions is empty; a supplied session calendar is required")

    index = bisect_right(sessions, published)
    if index >= len(sessions):
        raise ValueError("no later exchange session exists in supplied calendar")
    return sessions[index].isoformat()
