#!/usr/bin/env python3
"""Point-in-time event timing study for A-share main-wave research.

Input events must be normalized from a source that preserves the actual public
disclosure timestamp. Missing timestamps are conservatively shifted to the next
trading session. This module measures temporal association, not causality.
"""
from __future__ import annotations
import argparse, csv, json, math, statistics
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

DATE_FORMATS = ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d")

def parse_date(value: str) -> date:
    value = (value or "").strip()[:10]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"invalid date: {value!r}")

def parse_time(value: str):
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(value, fmt).time()
        except ValueError:
            pass
    raise ValueError(f"invalid public_time: {value!r}")

def normalized_public_time(public_time: str):
    """Return a reliable clock time; midnight is a date-only sentinel."""
    t = parse_time(public_time)
    return None if t == time(0, 0) else t

def first_usable_session(public_date: date, public_time: str, sessions: list[date],
                         time_quality: str = "") -> date | None:
    """Same-day eligibility requires an explicitly verified clock timestamp."""
    t = normalized_public_time(public_time)
    verified = (time_quality or "").strip().upper() == "CLOCK_TIME_VERIFIED"
    for d in sessions:
        if d < public_date:
            continue
        if d == public_date and verified and t is not None and t < time(9, 30):
            return d
        if d > public_date:
            return d
    return None

def _safe_float(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def calculate_pre_event_features(seq, event_index):
    """Calculate strictly pre-usable-session features without inspecting future bars."""
    pre = seq[:event_index]
    out, quality = {}, {}
    out["pre_feature_asof_date"] = pre[-1]["_date"].isoformat() if pre else None
    for n in (20, 60):
        window = pre[-(n + 1):]
        returns = [(window[i]["_close"] / window[i-1]["_close"] - 1) * 100 for i in range(1, len(window)) if window[i-1]["_close"] > 0]
        key = f"pre_vol{n}_pct"
        out[key] = round(statistics.stdev(returns), 4) if len(returns) == n else None
        quality[key] = "AVAILABLE" if len(returns) == n else "INSUFFICIENT_HISTORY"
        closes = [x["_close"] for x in pre[-n:]]
        dd_key = f"pre_max_drawdown{n}_pct"
        if len(closes) == n:
            peak, drawdowns = closes[0], []
            for close in closes:
                peak = max(peak, close)
                drawdowns.append((close / peak - 1) * 100)
            out[dd_key], quality[dd_key] = round(min(drawdowns), 3), "AVAILABLE"
        else:
            out[dd_key], quality[dd_key] = None, "INSUFFICIENT_HISTORY"
    for n in (120, 250):
        key, window = f"pre_distance_high{n}_pct", pre[-n:]
        highs = [x.get("_high") for x in window if x.get("_high") is not None and x["_high"] > 0]
        if len(window) == n and len(highs) == n and pre[-1]["_close"] > 0:
            out[key], quality[key] = round((pre[-1]["_close"] / max(highs) - 1) * 100, 3), "AVAILABLE"
        else:
            out[key], quality[key] = None, "INSUFFICIENT_HISTORY_OR_HIGH_FIELD"
    # Compare the latest five sessions with the immediately preceding fifteen.
    # Excluding the latest five from the denominator avoids self-diluting the
    # expansion ratio with the very observations being tested.
    prior15 = [_safe_float(x.get("amount")) for x in pre[-20:-5]]
    recent5 = [_safe_float(x.get("amount")) for x in pre[-5:]]
    key = "pre_amount_ratio5_vs_prior15"
    if len(prior15) == 15 and len(recent5) == 5 and all(v is not None and v >= 0 for v in prior15 + recent5):
        base = sum(prior15) / 15
        out[key] = round((sum(recent5) / 5) / base, 4) if base > 0 else None
        quality[key] = "AVAILABLE" if out[key] is not None else "INVALID_DENOMINATOR"
    else:
        out[key], quality[key] = None, "MISSING_OR_INSUFFICIENT_SOURCE_FIELD"
    vals = [_safe_float(x.get("turn")) for x in pre[-20:]]
    if len(vals) == 20 and all(v is not None for v in vals):
        out["pre_turn_mean20"], quality["pre_turn_mean20"] = round(sum(vals) / 20, 4), "AVAILABLE"
    else:
        out["pre_turn_mean20"], quality["pre_turn_mean20"] = None, "MISSING_OR_INSUFFICIENT_SOURCE_FIELD"
    for n in (20, 60):
        key, closes = f"pre_ma{n}_spread_pct", [x["_close"] for x in pre[-n:]]
        if len(closes) == n and pre[-1]["_close"] > 0:
            out[key], quality[key] = round((pre[-1]["_close"] / (sum(closes) / n) - 1) * 100, 3), "AVAILABLE"
        else:
            out[key], quality[key] = None, "INSUFFICIENT_HISTORY"
    return out, quality

def load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def run(events_path, daily_path, launches_path, output_path, cluster_gap=20):
    events = load_csv(events_path)
    bars = load_csv(daily_path)
    launches = load_csv(launches_path) if launches_path else []
    sessions = sorted({parse_date(r["date"]) for r in bars if r.get("date")})
    by_code = defaultdict(list)
    for r in bars:
        if str(r.get("tradestatus", "1")).strip() != "1":
            continue
        if str(r.get("isST", "")).strip().upper() in {"1","TRUE","T","Y","YES"}:
            # ST is excluded from signal eligibility, but its later bars remain
            # in the price path; therefore do not remove ST rows from bar series.
            pass
        try:
            r["_date"] = parse_date(r["date"])
            r["_raw_close"] = float(r["close"])
            raw_adj = r.get("adj_close")
            r["_adj_close"] = float(raw_adj) if raw_adj not in (None, "") else None
            r["_raw_high"] = _safe_float(r.get("high"))
            r["_amount"] = _safe_float(r.get("amount"))
            r["_turn"] = _safe_float(r.get("turn"))
            raw_factor = r.get("backAdjustFactor")
            r["_back_factor"] = float(raw_factor) if raw_factor not in (None, "") else None
        except (ValueError, TypeError, KeyError):
            continue
        if r["_raw_close"] > 0:
            by_code[r["code"]].append(r)
    price_basis_by_code = {}
    for code in by_code:
        by_code[code].sort(key=lambda x: x["_date"])
        # Prefer precomputed adjusted close; otherwise use the repository's
        # date-causal backAdjustFactor. Never mix price bases within one issuer.
        has_adj_close = all(x["_adj_close"] is not None and x["_adj_close"] > 0 for x in by_code[code])
        has_back_factor = all(x["_back_factor"] is not None and x["_back_factor"] > 0 for x in by_code[code])
        if has_adj_close:
            price_basis_by_code[code] = "ADJUSTED_CLOSE"
        elif has_back_factor:
            price_basis_by_code[code] = "CAUSAL_BACK_ADJUST_FACTOR"
        else:
            price_basis_by_code[code] = "RAW_FALLBACK"
        for row in by_code[code]:
            if has_adj_close:
                row["_close"] = row["_adj_close"]
            elif has_back_factor:
                row["_close"] = row["_raw_close"] * row["_back_factor"]
            else:
                row["_close"] = row["_raw_close"]
            multiplier = row["_close"] / row["_raw_close"]
            row["_high"] = row["_raw_high"] * multiplier if row["_raw_high"] is not None else None
    launch_map = defaultdict(list)
    for r in launches:
        launch_map[r["code"]].append(parse_date(r["launch_date"]))
    for code in launch_map:
        launch_map[code].sort()

    aligned = []
    for e in events:
        code = (e.get("code") or "").strip()
        if code not in by_code:
            continue
        pd = parse_date(e["public_date"])
        usable = first_usable_session(pd, e.get("public_time", ""), sessions, e.get("time_quality", ""))
        if usable is None:
            continue
        seq = by_code[code]
        idx = next((i for i,b in enumerate(seq) if b["_date"] >= usable), None)
        if idx is None:
            continue
        # A stock with no pre-event history cannot contribute to pre-event features.
        event_time = normalized_public_time(e.get("public_time", ""))
        verified_time = (e.get("time_quality") or "").strip().upper() == "CLOCK_TIME_VERIFIED"
        row = {"code":code, "event_type":(e.get("event_type") or "UNKNOWN").strip(),
               "public_date":pd.isoformat(), "public_time":e.get("public_time") or None,
               "time_quality":(e.get("time_quality") or "UNKNOWN").strip().upper(),
               "usable_date":seq[idx]["_date"].isoformat(),
               "timestamp_quality":("EXACT_PREOPEN_VERIFIED" if verified_time and event_time is not None and event_time < time(9,30)
                   else ("EXACT_TIME_VERIFIED_DEFERRED_NEXT_SESSION" if verified_time and event_time is not None
                   else ("DATE_ONLY_CONSERVATIVE_NEXT_SESSION" if event_time is None
                   else "CLOCK_TIME_UNVERIFIED_CONSERVATIVE_NEXT_SESSION"))),
               "source_url":e.get("source_url") or None,
               "price_basis":price_basis_by_code.get(code, "UNKNOWN")}
        pre_features, pre_quality = calculate_pre_event_features(seq, idx)
        row.update(pre_features)
        row["pre_feature_quality"] = pre_quality
        row["pre_feature_source"] = "same_security_daily_bars; adjusted_close_and_adjusted_high; amount/turnover_when_present"
        for n in (20,60,120):
            if idx > n:
                base=seq[idx-n-1]["_close"]
                row[f"pre_ret{n}_pct"]=round((seq[idx-1]["_close"]/base-1)*100,3)
            else:
                row[f"pre_ret{n}_pct"]=None
            future=seq[idx+1:idx+n+1]
            row[f"post_max{n}_pct"]=round((max(x["_close"] for x in future)/seq[idx]["_close"]-1)*100,3) if len(future)==n else None
        seq_date_index={bar["_date"]:i for i,bar in enumerate(seq)}
        event_session_idx=idx
        launch_positions=sorted(seq_date_index[d] for d in launch_map[code] if d in seq_date_index)
        # Event is usable before the session opens; a launch confirmed at that
        # session's close is therefore subsequent, not prior.
        prior_positions=[p for p in launch_positions if p < event_session_idx]
        next_positions=[p for p in launch_positions if p >= event_session_idx]
        prior_pos=prior_positions[-1] if prior_positions else None
        next_pos=next_positions[0] if next_positions else None
        next_gap=(next_pos-event_session_idx) if next_pos is not None else None
        prior_gap=(event_session_idx-prior_pos) if prior_pos is not None else None
        row["prior_launch_date"]=seq[prior_pos]["_date"].isoformat() if prior_pos is not None else None
        row["next_launch_date"]=seq[next_pos]["_date"].isoformat() if next_pos is not None else None
        row["prior_launch_gap_trading_sessions"]=prior_gap
        row["next_launch_gap_trading_sessions"]=next_gap
        row["next_launch_within_60_sessions"]=next_gap is not None and next_gap <= 60
        row["event_precedes_next_launch"]=bool(row["next_launch_within_60_sessions"])
        aligned.append(row)

    # Collapse overlapping disclosures of the same issuer/type into episodes;
    # preserve every raw event in the row-level output for auditability.
    session_index={d:i for i,d in enumerate(sessions)}
    aligned.sort(key=lambda x:(x["code"],x["event_type"],x["usable_date"]))
    episodes=[]
    for row in aligned:
        d=parse_date(row["usable_date"])
        previous_idx=session_index.get(parse_date(episodes[-1]["last_usable_date"]),-10**9) if episodes else -10**9
        current_idx=session_index.get(d,10**9)
        if episodes and episodes[-1]["code"]==row["code"] and episodes[-1]["event_type"]==row["event_type"] and (current_idx-previous_idx) <= cluster_gap:
            ep=episodes[-1]; ep["raw_event_count"]+=1; ep["last_usable_date"]=row["usable_date"]
        else:
            episodes.append({"code":row["code"],"event_type":row["event_type"],"first_usable_date":row["usable_date"],"last_usable_date":row["usable_date"],"raw_event_count":1})
    summary={}
    for typ in sorted({x["event_type"] for x in aligned}):
        group=[x for x in aligned if x["event_type"]==typ]
        summary[typ]={"raw_events":len(group),"issuers":len({x["code"] for x in group}),
          "events_with_prior_launch":sum(x["prior_launch_date"] is not None for x in group),
          "events_with_next_launch":sum(x["next_launch_date"] is not None for x in group),
          "complete_post60":sum(x["post_max60_pct"] is not None for x in group)}
    report={"status":"PIT_EVENT_TIMING_ASSOCIATION_ONLY_NOT_CAUSAL",
      "rules":{"unknown_public_time":"defer to next trading session","same_day_eligibility":"requires time_quality=CLOCK_TIME_VERIFIED and public_time before 09:30","unverified_clock_time":"defer to next trading session","verified_at_or_after_0930":"defer to next session conservatively","launches":"must be supplied independently; never inferred from event itself","cluster_gap_trading_sessions":cluster_gap},
      "input_counts":{"raw_events":len(events),"aligned_events":len(aligned),"issuers":len({x["code"] for x in aligned})},
      "price_basis_counts":{basis:sum(1 for value in price_basis_by_code.values() if value==basis) for basis in sorted(set(price_basis_by_code.values()))},
      "summary_by_event_type":summary,"episodes":episodes,"event_rows":aligned}
    Path(output_path).parent.mkdir(parents=True,exist_ok=True)
    Path(output_path).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--events",required=True); p.add_argument("--daily",required=True)
    p.add_argument("--launches"); p.add_argument("--output",required=True)
    p.add_argument("--cluster-gap",type=int,default=20)
    a=p.parse_args(); r=run(a.events,a.daily,a.launches,a.output,a.cluster_gap)
    print(json.dumps({"status":r["status"],"input_counts":r["input_counts"],"summary":r["summary_by_event_type"]},ensure_ascii=False))
