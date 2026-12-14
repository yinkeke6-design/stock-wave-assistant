#!/usr/bin/env python3
"""Unified Main-Wave Core delegating strictly to real-data modules under scripts/mainwave/ (no stubs)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mainwave.beneficiary_evidence import trace_beneficiary_evidence
from mainwave.data_standard import DATA_DICTIONARY, DATA_VERSION
from mainwave.market_engine import compute_technical_features, simulate_forward_execution
from mainwave.pit_financials import query_pit_financials
from mainwave.pit_industry import query_pit_industry
from mainwave.policy_events import query_policy_events
from mainwave.radar_signal import generate_main_wave_signal
from run_mainwave_pipeline import run_single_case


class RealMainWaveEngine:
    def run_case(self, code: str, event_date: str, event_id: str | None = None) -> Dict[str, Any]:
        return run_single_case({"case_id": f"CORE-{code}-{event_date}", "code": code, "event_date": event_date, "event_id": event_id})


if __name__ == "__main__":
    engine = RealMainWaveEngine()
    c1 = engine.run_case("sh.600584", "2014-09-24", "EVENT-20140924-IC-FUND")
    c2 = engine.run_case("sz.002594", "2012-07-09", "EVENT-20120709-NEV-PLAN")
    print(json.dumps({"schema_version": DATA_VERSION, "cases": [c1["layer_statuses"], c2["layer_statuses"]]}, ensure_ascii=False, indent=2))
