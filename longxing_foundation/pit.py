from __future__ import annotations
from dataclasses import dataclass
from typing import Optional

@dataclass(frozen=True)
class PitStamp:
    trade_date: str
    captured_at: str
    source_public_at: Optional[str]
    source_public_at_status: str
    known_at_precision: str

def pit_from_trade_date_only(trade_date: str, captured_at: str) -> PitStamp:
    return PitStamp(
        trade_date=trade_date, captured_at=captured_at,
        source_public_at=None, source_public_at_status="UNKNOWN",
        known_at_precision="date_eod_aggregate",
    )
