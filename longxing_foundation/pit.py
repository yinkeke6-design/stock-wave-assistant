from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional


@dataclass
class PitStamp:
    """PIT fields. Never invent official publish time."""

    trade_or_event_date: Optional[str] = None
    source_public_at: Optional[str] = None
    source_public_at_status: str = "UNKNOWN"
    known_at: Optional[str] = None
    known_at_precision: str = "unknown"
    captured_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def pit_from_trade_date_only(*, trade_date: str, captured_at: str) -> PitStamp:
    """Market aggregates / bars: no official publish clock."""
    return PitStamp(
        trade_or_event_date=trade_date,
        source_public_at=None,
        source_public_at_status="UNKNOWN",
        known_at=trade_date,
        known_at_precision="date_eod_aggregate",
        captured_at=captured_at,
    )
