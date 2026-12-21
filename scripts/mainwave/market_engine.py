"""Market-wide historical OHLCV engine, causal adjustment, technical feature calculator & T+1 execution simulator."""
from __future__ import annotations

import bisect
import csv
import gzip
import json
import math
import statistics
from collections import deque
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .technical_paths import compute_technical_path_evidence

from .data_standard import (
    DEFAULT_BAOSTOCK_DIR,
    DEFAULT_CACHE_DIR,
    load_securities_master,
    norm_code,
    parse_date,
    safe_float,
)


def _limit_threshold_pct(code: str, is_st: str, trade_date: str = "") -> float:
    td = str(trade_date or "")[:10]
    if code.startswith("bj."):
        return 29.0
    if code.startswith(("sh.688", "sh.689")):
        return 19.5
    if code.startswith(("sz.300", "sz.301")):
        if td and td >= "2020-08-24":
            return 19.5
        return 4.7 if str(is_st).strip() == "1" else 9.5
    if str(is_st).strip() == "1":
        return 4.7
    return 9.5


def _is_limit_up_locked(row: Dict[str, Any], code: str) -> bool:
    if str(row.get("tradestatus") or "").strip() != "1":
        return False
    o, h, l, pct = row.get("open"), row.get("high"), row.get("low"), row.get("pctChg")
    if o is None or h is None or l is None or pct is None:
        return False
    thresh = _limit_threshold_pct(code, row.get("isST", "0"), str(row.get("date") or ""))
    return abs(h - l) <= 1e-6 and abs(o - h) <= 1e-6 and pct >= thresh


def _is_limit_down_locked(row: Dict[str, Any], code: str) -> bool:
    if str(row.get("tradestatus") or "").strip() != "1":
        return False
    o, h, l, pct = row.get("open"), row.get("high"), row.get("low"), row.get("pctChg")
    if o is None or h is None or l is None or pct is None:
        return False
    thresh = _limit_threshold_pct(code, row.get("isST", "0"), str(row.get("date") or ""))
    return abs(h - l) <= 1e-6 and abs(o - h) <= 1e-6 and pct <= -thresh


def load_adjust_factors(baostock_dir: Path = DEFAULT_BAOSTOCK_DIR) -> Dict[str, Tuple[List[str], List[float]]]:
    """Load causal backAdjustFactor table indexed by code -> (sorted_dates, back_factors)."""
    f_path = baostock_dir / "adjust_factors_all.csv.gz"
    if not f_path.exists():
        return {}
    raw: Dict[str, Dict[str, float]] = {}
    with gzip.open(f_path, "rt", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            c = norm_code(r.get("code"))
            d = str(r.get("dividOperateDate") or "").strip()[:10]
            bf = safe_float(r.get("backAdjustFactor"))
            if c and d and bf and bf > 0:
                raw.setdefault(c, {})[d] = bf
    indexed: Dict[str, Tuple[List[str], List[float]]] = {}
    for c, dmap in raw.items():
        dates = sorted(dmap.keys())
        indexed[c] = (dates, [dmap[d] for d in dates])
    return indexed


def causal_back_factor(factors_for_code: Optional[Tuple[List[str], List[float]]], trade_date_str: str) -> float:
    """Return latest backAdjustFactor with dividOperateDate <= trade_date_str (1.0 if none)."""
    if not factors_for_code:
        return 1.0
    dates, vals = factors_for_code
    idx = bisect.bisect_right(dates, trade_date_str) - 1
    return vals[idx] if idx >= 0 else 1.0


def build_market_index_and_extract(
    target_codes: Iterable[str],
    *,
    baostock_dir: Path = DEFAULT_BAOSTOCK_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    force_rebuild_breadth: bool = False,
) -> Dict[str, Any]:
    """
    Single-pass streaming reader over daily_all.csv.gz:
    1) Extracts missing target_codes CSVs into cache_dir/stocks/{code}.csv (with causal backAdjustFactor attached).
    2) Builds causal full-market daily breadth (B20, B60, limit up/down) into cache_dir/market_breadth_daily.csv if not already cached.
    """
    daily_gz = baostock_dir / "daily_all.csv.gz"
    if not daily_gz.exists():
        return {"status": "NOT_AVAILABLE", "reason": f"Missing {daily_gz}"}

    stocks_dir = cache_dir / "stocks"
    stocks_dir.mkdir(parents=True, exist_ok=True)
    breadth_path = cache_dir / "market_breadth_daily.csv"

    requested_codes: Set[str] = set()
    already_cached: Set[str] = set()
    needed_codes: Set[str] = set()
    for raw_c in target_codes:
        nc = norm_code(raw_c)
        if not nc:
            continue
        requested_codes.add(nc)
        if (stocks_dir / f"{nc}.csv").exists():
            already_cached.add(nc)
        else:
            needed_codes.add(nc)

    need_breadth = force_rebuild_breadth or not breadth_path.exists()
    meta_path = cache_dir / "index_meta.json"

    def _summarize_index(from_cache: bool, newly_extracted: int, scanned_rows: Optional[int]) -> Dict[str, Any]:
        b_days = 0
        b_min = None
        b_max = None
        b_max_act = 0
        b_latest_act = 0
        if breadth_path.exists():
            with open(breadth_path, encoding="utf-8", newline="") as bf:
                br = csv.DictReader(bf)
                for row in br:
                    b_days += 1
                    d = row.get("date")
                    act = int(row.get("active_count") or 0)
                    if b_min is None:
                        b_min = d
                    b_max = d
                    if act > b_max_act:
                        b_max_act = act
                    b_latest_act = act
        if scanned_rows is None and meta_path.exists():
            try:
                scanned_rows = json.loads(meta_path.read_text(encoding="utf-8")).get("total_rows_scanned")
            except Exception:
                pass
        avail_codes = sum(1 for nc in requested_codes if (stocks_dir / f"{nc}.csv").exists())
        target_status = "AVAILABLE" if len(requested_codes) == avail_codes and requested_codes else "PARTIAL"
        # Breadth is not certified as full-market until it is reconciled against
        # a dated securities universe and exchange trading calendar. This engine
        # currently has neither audit artifact, so never label it AVAILABLE.
        breadth_status = "PARTIAL" if b_days > 0 else "NOT_AVAILABLE"
        return {
            "status": "PARTIAL",
            "target_extraction_status": target_status,
            "market_breadth_status": breadth_status,
            "market_breadth_reason": "historical_universe_and_trading_calendar_coverage_not_yet_verified",
            "from_cache": from_cache,
            "total_rows_scanned": scanned_rows,
            "stocks_requested": len(requested_codes),
            "stocks_already_cached": len(already_cached),
            "stocks_newly_extracted": newly_extracted,
            "stocks_extracted": avail_codes,
            "stocks_total_cached_in_dir": len(list(stocks_dir.glob("*.csv"))),
            "breadth_days_computed": b_days,
            "breadth_date_min": b_min,
            "breadth_date_max": b_max,
            "breadth_max_active_stocks": b_max_act,
            "breadth_latest_date_active_stocks": b_latest_act,
            "breadth_path": str(breadth_path),
        }

    if not needed_codes and not need_breadth:
        return _summarize_index(from_cache=True, newly_extracted=0, scanned_rows=None)

    factors = load_adjust_factors(baostock_dir)

    # Track causal rolling windows per stock for breadth if needed
    deq20: Dict[str, deque] = {}
    sum20: Dict[str, float] = {}
    deq60: Dict[str, deque] = {}
    sum60: Dict[str, float] = {}
    daily_breadth: Dict[str, List[int]] = {}  # date -> [active, above20, above60, lim_up, lim_down]
    extracted_rows: Dict[str, List[Dict[str, Any]]] = {c: [] for c in needed_codes}
    total_rows_scanned = 0

    with gzip.open(daily_gz, "rt", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        col_idx = {name: i for i, name in enumerate(header)}
        i_date = col_idx["date"]
        i_code = col_idx["code"]
        i_open = col_idx["open"]
        i_high = col_idx["high"]
        i_low = col_idx["low"]
        i_close = col_idx["close"]
        i_pre = col_idx["preclose"]
        i_vol = col_idx["volume"]
        i_amt = col_idx["amount"]
        i_adj = col_idx["adjustflag"]
        i_turn = col_idx["turn"]
        i_ts = col_idx["tradestatus"]
        i_pct = col_idx["pctChg"]
        i_st = col_idx["isST"]
        for row in reader:
            total_rows_scanned += 1
            c = row[i_code].strip().lower()
            d = row[i_date].strip()[:10]
            if not c or not d:
                continue
            if not need_breadth and c not in extracted_rows:
                continue
            bf = causal_back_factor(factors.get(c), d)

            if c in extracted_rows:
                extracted_rows[c].append({
                    "date": d, "code": c, "open": row[i_open], "high": row[i_high],
                    "low": row[i_low], "close": row[i_close], "preclose": row[i_pre],
                    "volume": row[i_vol], "amount": row[i_amt], "adjustflag": row[i_adj],
                    "turn": row[i_turn], "tradestatus": row[i_ts], "pctChg": row[i_pct],
                    "isST": row[i_st], "backAdjustFactor": f"{bf:.8f}",
                })

            if need_breadth:
                ts = row[i_ts].strip()
                raw_close = float(row[i_close]) if row[i_close] else 0.0
                if ts == "1" and raw_close > 0:
                    adj_c = raw_close * bf
                    q20 = deq20.get(c)
                    if q20 is None:
                        q20 = deque()
                        deq20[c] = q20
                        sum20[c] = 0.0
                    q20.append(adj_c)
                    sum20[c] += adj_c
                    if len(q20) > 20:
                        sum20[c] -= q20.popleft()

                    q60 = deq60.get(c)
                    if q60 is None:
                        q60 = deque()
                        deq60[c] = q60
                        sum60[c] = 0.0
                    q60.append(adj_c)
                    sum60[c] += adj_c
                    if len(q60) > 60:
                        sum60[c] -= q60.popleft()

                    rec = daily_breadth.get(d)
                    if rec is None:
                        rec = [0, 0, 0, 0, 0]
                        daily_breadth[d] = rec
                    rec[0] += 1
                    if len(q20) == 20 and adj_c > (sum20[c] / 20.0):
                        rec[1] += 1
                    if len(q60) == 60 and adj_c > (sum60[c] / 60.0):
                        rec[2] += 1

                    raw_o = safe_float(row[i_open])
                    raw_h = safe_float(row[i_high])
                    raw_l = safe_float(row[i_low])
                    pct = safe_float(row[i_pct])
                    if pct is not None:
                        thresh = _limit_threshold_pct(c, row[i_st], d)
                        if pct >= thresh and raw_o and raw_h and raw_l and abs(raw_h - raw_l) <= 1e-6 and abs(raw_o - raw_h) <= 1e-6:
                            rec[3] += 1
                        elif pct <= -thresh and raw_o and raw_h and raw_l and abs(raw_h - raw_l) <= 1e-6 and abs(raw_o - raw_h) <= 1e-6:
                            rec[4] += 1

    # Save extracted stock CSVs sorted & deduplicated by date
    fieldnames = [
        "date", "code", "open", "high", "low", "close", "preclose",
        "volume", "amount", "adjustflag", "turn", "tradestatus", "pctChg", "isST", "backAdjustFactor",
    ]
    for c, rows in extracted_rows.items():
        by_date = {}
        for r in rows:
            by_date[r["date"][:10]] = r
        out_p = stocks_dir / f"{c}.csv"
        with open(out_p, "w", encoding="utf-8", newline="") as out_f:
            w = csv.DictWriter(out_f, fieldnames=fieldnames)
            w.writeheader()
            for d in sorted(by_date.keys()):
                w.writerow({k: by_date[d].get(k, "") for k in fieldnames})

    if need_breadth and daily_breadth:
        with open(breadth_path, "w", encoding="utf-8", newline="") as bf_out:
            w = csv.writer(bf_out)
            w.writerow(["date", "active_count", "above_ma20", "above_ma60", "b20_pct", "b60_pct", "limit_up_count", "limit_down_count"])
            for d in sorted(daily_breadth.keys()):
                act, a20, a60, lu, ld = daily_breadth[d]
                b20 = round(a20 / act * 100, 2) if act else 0.0
                b60 = round(a60 / act * 100, 2) if act else 0.0
                w.writerow([d, act, a20, a60, b20, b60, lu, ld])

    if need_breadth or not meta_path.exists():
        meta_path.write_text(json.dumps({"total_rows_scanned": total_rows_scanned}, indent=2), encoding="utf-8")
    return _summarize_index(from_cache=False, newly_extracted=len(extracted_rows), scanned_rows=total_rows_scanned)


def _ohlc_prices_consistent(open_price: Any, high_price: Any, low_price: Any, close_price: Any) -> bool:
    """Reject fully populated OHLC bars whose high/low cannot contain open and close."""
    values = [safe_float(x) for x in (open_price, high_price, low_price, close_price)]
    if any(x is None for x in values):
        return True
    o, h, l, close = values
    return h >= max(o, l, close) and l <= min(o, h, close)


def load_stock_bars(
    code: str,
    *,
    baostock_dir: Path = DEFAULT_BAOSTOCK_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> List[Dict[str, Any]]:
    normed = norm_code(code)
    if not normed:
        return []
    csv_path = cache_dir / "stocks" / f"{normed}.csv"
    if not csv_path.exists():
        build_market_index_and_extract([normed], baostock_dir=baostock_dir, cache_dir=cache_dir)
    if not csv_path.exists():
        return []

    bars: List[Dict[str, Any]] = []
    seen_dates: Set[str] = set()
    with open(csv_path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            d = str(r.get("date") or "").strip()[:10]
            if not d:
                continue
            if d in seen_dates:
                raise ValueError(f"Duplicate trading date {d} found for {normed}")
            seen_dates.add(d)
            bf = safe_float(r.get("backAdjustFactor")) or 1.0
            o = safe_float(r.get("open"))
            h = safe_float(r.get("high"))
            l = safe_float(r.get("low"))
            c = safe_float(r.get("close"))
            if not _ohlc_prices_consistent(o, h, l, c):
                continue
            bars.append({
                "date": d,
                "code": normed,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "preclose": safe_float(r.get("preclose")),
                "adj_open": o * bf if o is not None else None,
                "adj_high": h * bf if h is not None else None,
                "adj_low": l * bf if l is not None else None,
                "adj_close": c * bf if c is not None else None,
                "backAdjustFactor": bf,
                "volume": safe_float(r.get("volume")),
                "amount": safe_float(r.get("amount")),
                "turn": safe_float(r.get("turn")),
                "tradestatus": str(r.get("tradestatus") or "").strip(),
                "pctChg": safe_float(r.get("pctChg")),
                "isST": str(r.get("isST") or "0").strip(),
            })
    bars.sort(key=lambda x: x["date"])
    return bars


def load_market_breadth_on_date(asof_date: str, cache_dir: Path = DEFAULT_CACHE_DIR) -> Dict[str, Any]:
    bp = cache_dir / "market_breadth_daily.csv"
    if not bp.exists():
        return {"status": "NOT_AVAILABLE", "reason": "market_breadth_daily.csv not built"}
    latest = None
    with open(bp, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            d = str(r.get("date") or "").strip()[:10]
            if d <= asof_date:
                latest = r
            else:
                break
    if not latest:
        return {"status": "NOT_AVAILABLE", "reason": f"No breadth row <= {asof_date}"}
    b20 = float(latest["b20_pct"])
    b60 = float(latest["b60_pct"])
    provisional_regime = "RISK_ON" if b60 >= 55.0 else ("RISK_OFF" if b60 < 30.0 else "NEUTRAL")
    return {
        # The historical universe and trading calendar have not been reconciled.
        # Keep raw breadth as diagnostic data, but never expose a usable regime.
        "status": "PARTIAL",
        "coverage_status": "UNVERIFIED",
        "coverage_reason": "historical_universe_and_trading_calendar_coverage_not_yet_verified",
        "trade_date": latest["date"],
        "active_stocks": int(latest["active_count"]),
        "b20_pct": b20,
        "b60_pct": b60,
        "limit_up_count": int(latest["limit_up_count"]),
        "limit_down_count": int(latest["limit_down_count"]),
        "provisional_market_regime": provisional_regime,
        "market_regime": "UNVERIFIED",
    }


def _compute_vcp_contractions(bars_adj: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Measure contraction using equal-length, consecutive 15-session ranges.

    Comparing 45-, 30- and 15-session high/low ranges is mechanically biased:
    shorter samples tend to have narrower extrema even when per-session
    volatility is unchanged. Use equal-length blocks so a shrinking range is
    not manufactured by shrinking the observation window.
    """
    segment_length = 15
    required_sessions = segment_length * 2
    if len(bars_adj) < required_sessions:
        return {
            "status": "NOT_AVAILABLE",
            "reason": "INSUFFICIENT_HISTORY_FOR_TWO_EQUAL_VCP_SEGMENTS",
            "vcp_stages": 0,
            "contraction_ranges_pct": [],
            "vcp_contracting": False,
            "last_contraction_pct": None,
            "segment_length_sessions": segment_length,
            "measurement_method": "EQUAL_LENGTH_15_SESSION_HIGH_LOW_RANGE",
        }

    # Keep the most recent 2 or 3 complete equal-length blocks.
    segment_count = 3 if len(bars_adj) >= segment_length * 3 else 2
    window = bars_adj[-(segment_length * segment_count):]
    slices = [
        window[i * segment_length:(i + 1) * segment_length]
        for i in range(segment_count)
    ]

    segments = []
    atr_pct_segments = []
    return_vol_segments = []
    for segment_index, sl in enumerate(slices):
        highs = [b.get("adj_high") for b in sl]
        lows = [b.get("adj_low") for b in sl]
        closes = [b.get("adj_close") for b in sl]
        if any(v is None or v <= 0 for v in highs + lows):
            return {
                "status": "NOT_AVAILABLE",
                "reason": "INCOMPLETE_HIGH_LOW_DATA_IN_VCP_SEGMENT",
                "vcp_stages": 0,
                "contraction_ranges_pct": [],
                "atr_pct_by_segment": [],
                "return_volatility_pct_by_segment": [],
                "vcp_contracting": False,
                "last_contraction_pct": None,
                "segment_length_sessions": segment_length,
                "measurement_method": "EQUAL_LENGTH_15_SESSION_HIGH_LOW_RANGE",
            }
        hi, lo = max(highs), min(lows)
        depth = round((hi - lo) / hi * 100.0, 2)
        segments.append(depth)

        # Independent diagnostics: ATR% captures intrasegment true range,
        # while close-to-close return volatility captures realized movement.
        # These are diagnostics only; they do not silently alter the VCP gate.
        true_ranges = []
        returns = []
        first_global_index = segment_index * segment_length + (len(bars_adj) - segment_length * segment_count)
        previous_close = None
        if first_global_index > 0:
            previous_close = bars_adj[first_global_index - 1].get("adj_close")
        for bar in sl:
            high, low, close = bar.get("adj_high"), bar.get("adj_low"), bar.get("adj_close")
            if high is not None and low is not None and close is not None and close > 0:
                tr_candidates = [high - low]
                if previous_close is not None and previous_close > 0:
                    tr_candidates.extend([abs(high - previous_close), abs(low - previous_close)])
                true_ranges.append(max(tr_candidates))
                if previous_close is not None and previous_close > 0:
                    returns.append(math.log(close / previous_close))
                previous_close = close
            else:
                previous_close = None
        mean_close = statistics.mean([v for v in closes if v is not None and v > 0]) if any(v is not None and v > 0 for v in closes) else None
        atr_pct_segments.append(round(statistics.mean(true_ranges) / mean_close * 100.0, 4) if true_ranges and mean_close else None)
        return_vol_segments.append(round(statistics.pstdev(returns) * 100.0, 4) if len(returns) >= 2 else None)

    contracting = len(segments) >= 2 and all(
        segments[i] > segments[i + 1] for i in range(len(segments) - 1)
    )
    stages = len(segments) if contracting else (1 if segments else 0)
    atr_available = all(v is not None for v in atr_pct_segments)
    atr_contracting = atr_available and len(atr_pct_segments) >= 2 and all(
        atr_pct_segments[i] > atr_pct_segments[i + 1]
        for i in range(len(atr_pct_segments) - 1)
    )
    return_vol_available = all(v is not None for v in return_vol_segments)
    return_vol_contracting = return_vol_available and len(return_vol_segments) >= 2 and all(
        return_vol_segments[i] > return_vol_segments[i + 1]
        for i in range(len(return_vol_segments) - 1)
    )
    return {
        "status": "AVAILABLE",
        "vcp_stages": stages,
        "contraction_ranges_pct": segments,
        "vcp_contracting": contracting,
        "last_contraction_pct": segments[-1] if segments else None,
        "atr_pct_by_segment": atr_pct_segments,
        "atr_contracting": atr_contracting if atr_available else None,
        "return_volatility_pct_by_segment": return_vol_segments,
        "return_volatility_contracting": return_vol_contracting if return_vol_available else None,
        "vcp_measurement_disagreement": (
            "RANGE_ONLY_CONTRACTION"
            if contracting and atr_available and not atr_contracting
            else "ATR_ONLY_CONTRACTION"
            if atr_contracting and not contracting
            else "CONSISTENT"
            if atr_available and contracting == atr_contracting
            else "INSUFFICIENT_DIAGNOSTICS"
        ),
        "segment_length_sessions": segment_length,
        "measurement_method": "EQUAL_LENGTH_15_SESSION_HIGH_LOW_RANGE",
    }


def compute_technical_features(
    code: str,
    asof_date: str,
    *,
    peer_codes: Optional[List[str]] = None,
    bars_override: Optional[List[Dict[str, Any]]] = None,
    baostock_dir: Path = DEFAULT_BAOSTOCK_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> Dict[str, Any]:
    """Compute 100% real technical & market features strictly using bars <= asof_date."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        raise ValueError(f"Invalid code={code} or asof_date={asof_date}")

    all_bars = bars_override if bars_override is not None else load_stock_bars(normed, baostock_dir=baostock_dir, cache_dir=cache_dir)
    all_bars = [b for b in all_bars if _ohlc_prices_consistent(b.get("open"), b.get("high"), b.get("low"), b.get("close"))]
    if not all_bars:
        return {"status": "NOT_AVAILABLE", "code": normed, "asof_date": asof.isoformat(), "reason": "no_price_series"}

    # Validate no duplicate dates
    dates_seen: Set[str] = set()
    for b in all_bars:
        if b["date"] in dates_seen:
            raise ValueError(f"Duplicate date {b['date']} in price series for {normed}")
        dates_seen.add(b["date"])

    pit_all = [b for b in all_bars if b["date"] <= asof.isoformat()]
    tradable = [b for b in pit_all if b.get("tradestatus") == "1" and (b.get("adj_close") or 0) > 0]
    if not tradable:
        return {"status": "NOT_AVAILABLE", "code": normed, "asof_date": asof.isoformat(), "reason": "no_tradable_bars_le_asof"}

    tail = tradable[-1]
    adj_closes = [b["adj_close"] for b in tradable]

    def _ma(n: int) -> Optional[float]:
        return round(sum(adj_closes[-n:]) / n, 4) if len(adj_closes) >= n else None

    def _base_width(n: int, *, minimum_sessions: Optional[int] = None) -> Optional[float]:
        required = n if minimum_sessions is None else minimum_sessions
        if len(tradable) < required:
            return None
        sl = tradable[-n:]
        highs = [b.get("adj_high") for b in sl]
        lows = [b.get("adj_low") for b in sl]
        # A window is only comparable when every session has a valid high and low.
        if len(sl) != n or any(v is None or v <= 0 for v in highs + lows):
            return None
        hi, lo = max(highs), min(lows)
        return round((hi - lo) / lo * 100.0, 2) if lo > 0 else None

    ma20, ma60, ma120, ma250 = _ma(20), _ma(60), _ma(120), _ma(250)
    w120 = _base_width(120)
    w250 = _base_width(250)
    # 6-24 months is represented by 120-500 actual trading sessions; never
    # relabel a shorter history as a long base.
    w_6_24m = _base_width(min(len(tradable), 500), minimum_sessions=120) if len(tradable) >= 120 else None

    pos250 = None
    if len(tradable) >= 250:
        sl250 = tradable[-250:]
        highs250 = [b.get("adj_high") for b in sl250]
        lows250 = [b.get("adj_low") for b in sl250]
        if all(v is not None and v > 0 for v in highs250 + lows250):
            hi250, lo250 = max(highs250), min(lows250)
            pos250 = round((tail["adj_close"] - lo250) / (hi250 - lo250) * 100.0, 2) if hi250 > lo250 else None

    # Volume & turnover ratios (5d vs 20d, and tail day vs prior 20d)
    vols5 = [b["volume"] for b in tradable[-5:] if b["volume"] is not None]
    vols20 = [b["volume"] for b in tradable[-20:] if b["volume"] is not None]
    amts20 = [b["amount"] for b in tradable[-20:] if b["amount"] is not None]
    amts5 = [b["amount"] for b in tradable[-5:] if b["amount"] is not None]
    prior20_vols = [b["volume"] for b in tradable[-21:-1] if b["volume"] is not None]
    vol_ratio_5_20 = round((sum(vols5) / len(vols5)) / (sum(vols20) / len(vols20)), 3) if vols5 and vols20 and sum(vols20) > 0 else None
    amt_ratio_5_20 = round((sum(amts5) / len(amts5)) / (sum(amts20) / len(amts20)), 3) if amts5 and amts20 and sum(amts20) > 0 else None
    day_vol_ratio = round(tail["volume"] / (sum(prior20_vols) / len(prior20_vols)), 3) if tail.get("volume") and prior20_vols and sum(prior20_vols) > 0 else None

    # False breakdown & reclaim check in last 20 trading days against prior 60d low
    false_breakdown_reclaim = False
    if len(tradable) >= 80:
        support_window = tradable[-80:-20]
        recent20 = tradable[-20:]
        support_lows = [b.get("adj_low") for b in support_window]
        recent_lows = [b.get("adj_low") for b in recent20]
        # Incomplete support data must not create a false reclaim classification.
        if all(v is not None and v > 0 for v in support_lows + recent_lows):
            prior_support = min(support_lows)
            broke_below = any(v < prior_support for v in recent_lows[:-1])
            reclaimed = tail["adj_close"] >= prior_support
            false_breakdown_reclaim = bool(broke_below and reclaimed)

    vcp = _compute_vcp_contractions(tradable)
    ma_bullish = bool(ma20 and ma60 and ma120 and tail["adj_close"] > ma20 > ma60 > ma120)
    pre_breakout_unusual = bool((day_vol_ratio or 0) >= 1.4 and (tail.get("pctChg") or 0) > 0)

    def _ret_n(bars_list: List[Dict[str, Any]], n: int) -> Optional[float]:
        if len(bars_list) <= n:
            return None
        p0 = bars_list[-(n + 1)]["adj_close"]
        p1 = bars_list[-1]["adj_close"]
        return round((p1 / p0 - 1.0) * 100.0, 2) if p0 and p0 > 0 else None

    ret20 = _ret_n(tradable, 20)
    ret60 = _ret_n(tradable, 60)

    breadth = load_market_breadth_on_date(asof.isoformat(), cache_dir=cache_dir)
    technical_path_evidence = compute_technical_path_evidence(tradable, asof.isoformat())

    # Industry peer relative strength (if peer_codes supplied)
    ind_strength: Dict[str, Any] = {"status": "NOT_AVAILABLE"}
    if peer_codes:
        sample_peers = [p for p in peer_codes if p != normed][:40]
        if sample_peers:
            build_market_index_and_extract(sample_peers, baostock_dir=baostock_dir, cache_dir=cache_dir)
            p_r20, p_r60 = [], []
            for pc in sample_peers:
                pb = [b for b in load_stock_bars(pc, baostock_dir=baostock_dir, cache_dir=cache_dir)
                      if b["date"] <= asof.isoformat() and b.get("tradestatus") == "1" and (b.get("adj_close") or 0) > 0]
                r20 = _ret_n(pb, 20)
                r60 = _ret_n(pb, 60)
                if r20 is not None:
                    p_r20.append(r20)
                if r60 is not None:
                    p_r60.append(r60)
            if p_r20 or p_r60:
                med20 = round(statistics.median(p_r20), 2) if p_r20 else None
                med60 = round(statistics.median(p_r60), 2) if p_r60 else None
                ind_strength = {
                    "status": "AVAILABLE",
                    "peers_sampled": len(sample_peers),
                    "peers_with_data": max(len(p_r20), len(p_r60)),
                    "industry_median_ret20_pct": med20,
                    "industry_median_ret60_pct": med60,
                    "stock_excess_vs_industry_20d_pct": round(ret20 - med20, 2) if ret20 is not None and med20 is not None else None,
                    "stock_excess_vs_industry_60d_pct": round(ret60 - med60, 2) if ret60 is not None and med60 is not None else None,
                }

    return {
        "status": "COMPUTED_REAL_OHLCV",
        "code": normed,
        "asof_date": asof.isoformat(),
        "latest_trade_date": tail["date"],
        "tradable_bars_le_asof": len(tradable),
        "raw_close": tail["close"],
        "adj_close": round(tail["adj_close"], 4),
        "back_adjust_factor": tail["backAdjustFactor"],
        "turn_pct": tail["turn"],
        "pct_chg": tail["pctChg"],
        "base_120d_width_pct": w120,
        "base_250d_width_pct": w250,
        "base_6_to_24m_width_pct": w_6_24m,
        "pos_in_250d_pct": pos250,
        "vcp": vcp,
        "false_breakdown_reclaim": false_breakdown_reclaim,
        "pre_breakout_unusual_activity": pre_breakout_unusual,
        "volume_ratio_5_20": vol_ratio_5_20,
        "amount_ratio_5_20": amt_ratio_5_20,
        "day_volume_ratio_vs_20d": day_vol_ratio,
        "ma20": ma20,
        "ma60": ma60,
        "ma120": ma120,
        "ma250": ma250,
        "ma_bullish_aligned": ma_bullish,
        "stock_ret20_pct": ret20,
        "stock_ret60_pct": ret60,
        "market_breadth": breadth,
        "industry_strength_pit": ind_strength,
        "technical_path_evidence": technical_path_evidence,
        "ohlcv_amount_proxy_note": {
            "avg_amount_20d": round(sum(amts20) / len(amts20), 2) if amts20 else None,
            "is_institutional_flow": False,
        },
    }


def simulate_forward_execution(
    code: str,
    signal_date: str,
    horizons: Tuple[int, ...] = (20, 60, 120),
    *,
    bars_override: Optional[List[Dict[str, Any]]] = None,
    baostock_dir: Path = DEFAULT_BAOSTOCK_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    slippage_bps: float = 10.0,
    commission_bps: float = 1.5,
    strict_t_plus_1_only: bool = True,
) -> Dict[str, Any]:
    """
    Simulate a daily-OHLC price path from the first modeled T+1 open after signal_date.
    Applies estimated costs and daily-bar limit/suspension heuristics, but cannot verify
    auction queue priority, intraday limit locks, available depth, or actual fills.
    """
    normed = norm_code(code)
    sig_d = parse_date(signal_date)
    if not normed or not sig_d:
        raise ValueError(f"Invalid code={code} or signal_date={signal_date}")

    all_bars = bars_override if bars_override is not None else load_stock_bars(normed, baostock_dir=baostock_dir, cache_dir=cache_dir)
    all_bars = [b for b in all_bars if _ohlc_prices_consistent(b.get("open"), b.get("high"), b.get("low"), b.get("close"))]
    if not all_bars:
        return {"status": "BLOCKED", "reason": "missing_price_series", "horizons": {}}

    future_bars = [b for b in all_bars if b["date"] > sig_d.isoformat()]
    if not future_bars:
        return {"status": "BLOCKED", "reason": "no_future_trading_bars_after_signal", "horizons": {}}

    # Strict mode models the stated T+1 opening attempt only. If that exact
    # next-session bar is suspended, invalid, or one-word limit-up locked, the
    # signal is unfilled; never silently move the entry to a later session.
    # Delayed-entry sensitivity remains available only when explicitly opted in.
    entry_idx = None
    skipped_entry_bars = 0
    if strict_t_plus_1_only:
        first = future_bars[0]
        if first.get("tradestatus") == "1" and first.get("adj_open") and first["adj_open"] > 0 and not _is_limit_up_locked(first, normed):
            entry_idx = 0
        else:
            reason = (
                "T_PLUS_1_SUSPENDED_OR_INVALID"
                if first.get("tradestatus") != "1" or not first.get("adj_open") or first["adj_open"] <= 0
                else "T_PLUS_1_LIMIT_UP_LOCKED"
            )
            return {
                "status": "BLOCKED", "reason": reason, "horizons": {},
                "code": normed, "signal_date": sig_d.isoformat(),
                "t_plus_1_only": True, "entry_attempt_date": first.get("date"),
                "entry_skipped_bars": 0,
            }
    else:
        for idx, b in enumerate(future_bars):
            if b.get("tradestatus") != "1" or not b.get("adj_open") or b["adj_open"] <= 0:
                skipped_entry_bars += 1
                continue
            if _is_limit_up_locked(b, normed):
                skipped_entry_bars += 1
                continue
            entry_idx = idx
            break

    if entry_idx is None:
        return {"status": "BLOCKED", "reason": "no_tradable_entry_bar_after_signal", "horizons": {}}

    entry_bar = future_bars[entry_idx]
    buy_cost = (slippage_bps + commission_bps) / 10000.0
    entry_eff_price = entry_bar["adj_open"] * (1.0 + buy_cost)

    post_entry_bars = future_bars[entry_idx:]
    horizon_results: Dict[str, Any] = {}
    for h in horizons:
        # Target holding h trading days (T+1 enforced: minimum exit index >= 1 if available)
        if len(post_entry_bars) <= 1:
            horizon_results[f"{h}d"] = {"status": "BLOCKED", "reason": "insufficient_bars_for_T_plus_1"}
            continue

        target_pos = min(h, len(post_entry_bars) - 1)
        exit_idx = target_pos
        deferred = 0
        # If suspended or locked limit-down on target exit day, defer to next tradable non-limit-down day
        while exit_idx < len(post_entry_bars):
            eb = post_entry_bars[exit_idx]
            if eb.get("tradestatus") == "1" and (eb.get("adj_close") or 0) > 0 and not _is_limit_down_locked(eb, normed):
                break
            deferred += 1
            exit_idx += 1

        if exit_idx >= len(post_entry_bars):
            # Never backdate a sale to an earlier bar when the target exit and
            # every later observed bar are suspended or one-word limit-down.
            # At the data boundary the position is unresolved, not realized.
            horizon_results[f"{h}d"] = {
                "status": "UNRESOLVED_NO_EXECUTABLE_EXIT",
                "reason": "dataset_ends_before_a_tradable_exit_after_suspension_or_limit_down",
                "deferred_exit_days": deferred,
                "last_observed_date": post_entry_bars[-1]["date"] if post_entry_bars else None,
            }
            continue
        else:
            exit_note = "normal"

        exit_bar = post_entry_bars[exit_idx]
        stamp_bps = 5.0 if exit_bar["date"] >= "2023-08-28" else 10.0
        sell_cost = (slippage_bps + commission_bps + stamp_bps) / 10000.0
        exit_eff_price = exit_bar["adj_close"] * (1.0 - sell_cost)

        gross_ret = (exit_bar["adj_close"] / entry_bar["adj_open"] - 1.0) * 100.0
        net_ret = (exit_eff_price / entry_eff_price - 1.0) * 100.0

        # MFE, MAE, and MTM max drawdown across [entry_idx .. exit_idx]
        path = post_entry_bars[: exit_idx + 1]
        highs = [b["adj_high"] for b in path if b.get("adj_high")]
        lows = [b["adj_low"] for b in path if b.get("adj_low")]
        closes = [b["adj_close"] for b in path if b.get("adj_close")]
        mfe = (max(highs) / entry_eff_price - 1.0) * 100.0 if highs else None
        mae = (min(lows) / entry_eff_price - 1.0) * 100.0 if lows else None
        peak = entry_eff_price
        mdd = 0.0
        for cl in closes:
            if cl > peak:
                peak = cl
            dd = (cl / peak - 1.0) * 100.0
            if dd < mdd:
                mdd = dd

        horizon_results[f"{h}d"] = {
            "status": "SIMULATED",
            "execution_verification_status": "NOT_VERIFIED_NO_AUCTION_OR_LIMIT_QUEUE_DATA",
            "return_interpretation": "DAILY_OHLC_PRICE_PATH_PROXY_NOT_PROVEN_EXECUTABLE_FILL",
            "actual_entry_date": entry_bar["date"],
            "actual_exit_date": exit_bar["date"],
            "entry_raw_open": entry_bar["open"],
            "entry_adj_open": round(entry_bar["adj_open"], 4),
            "exit_raw_close": exit_bar["close"],
            "exit_adj_close": round(exit_bar["adj_close"], 4),
            "calendar_bars_held": exit_idx + 1,
            "deferred_exit_days": deferred,
            "stamp_tax_bps": stamp_bps,
            "gross_return_pct": round(gross_ret, 2),
            "net_return_pct": round(net_ret, 2),
            "mfe_pct": round(mfe, 2) if mfe is not None else None,
            "mae_pct": round(mae, 2) if mae is not None else None,
            "max_drawdown_pct": round(mdd, 2),
            "exit_note": exit_note,
        }

    entry_thresh = _limit_threshold_pct(normed, entry_bar.get("isST", "0"), entry_bar["date"])
    return {
        "status": "SIMULATED",
        "execution_verification_status": "NOT_VERIFIED_NO_AUCTION_OR_LIMIT_QUEUE_DATA",
        "return_interpretation": "DAILY_OHLC_PRICE_PATH_PROXY_NOT_PROVEN_EXECUTABLE_FILL",
        "execution_limitations": [
            "No opening-auction order queue or priority data",
            "No intraday limit-up/limit-down lock and reopening sequence",
            "No order-book depth, traded volume-at-price, or fill confirmation",
            "Daily OHLC limit-lock heuristics cannot prove executable fills",
        ],
        "code": normed,
        "signal_date": sig_d.isoformat(),
        "actual_entry_date": entry_bar["date"],
        "entry_skipped_bars": skipped_entry_bars,
        "entry_board_limit_rule_pct": 20.0 if entry_thresh >= 19.0 else (30.0 if entry_thresh >= 28.0 else (5.0 if entry_thresh <= 5.0 else 10.0)),
        "t_plus_1_enforced": True,
        "t_plus_1_only": bool(strict_t_plus_1_only),
        "causal_back_adjust_enforced": True,
        "back_adjust_factors_positive": all((b.get("backAdjustFactor") or 0) > 0 for b in post_entry_bars),
        "horizons": horizon_results,
    }
