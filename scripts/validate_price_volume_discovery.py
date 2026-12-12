#!/usr/bin/env python3
import json,math,sys
from pathlib import Path
p=Path(sys.argv[1] if len(sys.argv)>1 else "discovery-output/price-volume-discovery.json")
d=json.loads(p.read_text(encoding="utf-8"))
required={"schema_version","study","dataset","cost_model","execution","signals","results","limitations"}
missing=sorted(required-d.keys())
if missing: raise SystemExit(f"Missing required fields: {missing}")
if d["schema_version"]!=5: raise SystemExit("Unexpected schema version")
if d["execution"].get("not_a_portfolio") is not True: raise SystemExit("Event study must be labelled not_a_portfolio")
expected={"trend_pullback_reclaim","oversold_reversal","momentum_continuation","contraction_breakout","volume_climax_strength","55_session_trend_breakout","120_session_base_breakout","volatility_squeeze_breakout","high_tight_flag_breakout","breadth_confirmed_leader","120_base_contraction_breakout","volatility_squeeze_breadth_confirmed","contraction_breakout_breadth_rising"}
if set(d["results"])!=expected: raise SystemExit("Signal family set incomplete")
for key,item in d["results"].items():
    if set(item.get("horizons",{}))!={"5","10","20"}: raise SystemExit(f"{key}: horizon set incomplete")
    for h,groups in item["horizons"].items():
        for sample in ("all_events","non_overlapping_per_stock"):
            if sample not in groups: raise SystemExit(f"{key}/{h}: missing {sample}")
            for period in ("all","train_1990_2020","validation_2021_2023","out_of_sample_2024_plus"):
                if period not in groups[sample]: raise SystemExit(f"{key}/{h}/{sample}: missing {period}")
            if "market_breadth_by_period" not in groups[sample]: raise SystemExit(f"{key}/{h}/{sample}: missing period breadth breakdown")
            if key=="oversold_reversal":
                for field in ("market_breadth_by_period","market_breadth_state_by_period","market_breadth_state_by_year"):
                    if field not in groups[sample]: raise SystemExit(f"{key}/{h}/{sample}: missing {field}")
def walk(x,path="$"):
    if isinstance(x,float) and not math.isfinite(x): raise SystemExit(f"Non-finite number at {path}")
    if isinstance(x,dict):
        for k,v in x.items(): walk(v,f"{path}.{k}")
    elif isinstance(x,list):
        for i,v in enumerate(x): walk(v,f"{path}[{i}]")
walk(d)
print(f"PASS: {p} | {len(expected)} signal families | 5/10/20-session horizons")
