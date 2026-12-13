#!/usr/bin/env python3
"""PIT sector + market regime + volatility contraction research.
This is a research-only, next-session-open, T+1 portfolio simulation.
No signal is eligible for live trading unless every predeclared gate passes.
"""
import argparse, csv, gzip, json, math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

BUY_COST = 0.00175
SELL_COST = 0.00325
STOP_PCT = 0.08
HOLD_SESSIONS = 10
MAX_POSITIONS = 20
RISK_BUDGET = 0.005
GATES = {"pf": 1.15, "stress_pf": 1.05, "max_dd_pct": -25.0,
         "positive_year_ratio": 0.70, "max_unresolved_positions": 0,
         "min_trades": {"train": 80, "validation": 25, "oos": 25}}

def pf(trades):
    # Use realized currency P&L when portfolio sizing varies; fall back to
    # per-trade return only for synthetic unit tests.
    values = [float(t.get("net_pnl", t["net_return"])) for t in trades]
    w = sum(max(0.0, x) for x in values)
    l = -sum(min(0.0, x) for x in values)
    return round(w / l, 4) if l > 0 else ("inf" if w > 0 else None)

def price_limit_rate(code, day, st):
    symbol = str(code).split(".")[-1]
    if str(st).strip().lower() in ("1", "true", "yes"):
        return .05
    if symbol.startswith("688") and day >= "2019-07-22":
        return .20
    if symbol.startswith(("300", "301")) and day >= "2020-08-24":
        return .20
    return .10

def locked_limit(bar, code, day, direction):
    pct = bar.get("pct")
    if pct is None:
        return False
    flat = max(bar["open"], bar["high"], bar["low"], bar["close"]) - min(
        bar["open"], bar["high"], bar["low"], bar["close"]) <= max(1e-7, abs(bar["open"]) * 1e-6)
    if not flat:
        return False
    rate = price_limit_rate(code, day, bar.get("st"))
    if direction == "up":
        return rate * 100 - .35 <= pct <= rate * 100 + 1.0
    return -rate * 100 - 1.0 <= pct <= -rate * 100 + .35

def meets_pf(value, threshold):
    return value == "inf" or (isinstance(value, (int, float)) and value >= threshold)

def metrics(trades, curve, start, end, label):
    chosen = [t for t in trades if start <= t["entry_date"] < end and t["exit_date"] < end]
    returns = [t["net_return"] for t in chosen]
    wins = sum(x > 0 for x in returns)
    rows = [p for p in curve if start <= p["date"] < end]
    years = defaultdict(list)
    for p in rows:
        years[p["date"][:4]].append(p["equity"])
    annual = {}
    prior_year_end = 1.0
    for year in sorted(years):
        annual[year] = (years[year][-1] / prior_year_end - 1.0) if prior_year_end else -1.0
        prior_year_end = years[year][-1]
    pos_ratio = sum(v > 0 for v in annual.values()) / len(annual) if annual else 0.0
    vals = [p["equity"] for p in rows]
    # The initial portfolio value is 1.0; include first-day losses in peak-to-trough drawdown.
    peak, dd = 1.0, 0.0
    for value in vals:
        peak = max(peak, value)
        if peak:
            dd = min(dd, value / peak - 1.0)
    return {"period": label, "trades": len(chosen), "profit_factor": pf(chosen),
            "win_rate_pct": round(wins / len(chosen) * 100, 2) if chosen else None,
            "max_drawdown_pct": round(dd * 100, 2),
            "positive_year_ratio": round(pos_ratio, 4),
            "positive_years": sum(v > 0 for v in annual.values()),
            "years": len(annual), "annual_returns": {k: round(v * 100, 2) for k, v in sorted(annual.items())},
            "portfolio_return_pct": round((vals[-1] - 1.0) * 100, 2) if vals else None}

def load_out_dates(path):
    result = {}
    p = Path(path)
    if not p.exists():
        return result
    with p.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            code = (row.get("code") or "").strip()
            value = (row.get("outDate") or "").strip()
            if code and value and value not in ("0", "None", "nan", "0000-00-00"):
                try:
                    result[code] = date.fromisoformat(value[:10]).isoformat()
                except ValueError:
                    pass
    return result

def simulate(events, calendar, market, start, end, omit_keys=None):
    omit_keys = omit_keys or set()
    by_entry = defaultdict(list)
    for e in events:
        if e["key"] not in omit_keys and start <= e["entry_date"] < end and e["exit_date"] < end:
            by_entry[e["entry_date"]].append(e)
    cash, positions, trades, curve = 1_000_000.0, [], [], []
    previous_equity = cash
    for day in calendar:
        if day < start or day >= end:
            continue
        kept = []
        for p in positions:
            if p.get("delist_date") and day >= p["delist_date"]:
                trades.append({"key": p["key"], "code": p["code"], "signal_date": p["signal_date"],
                               "entry_date": p["entry_date"], "exit_date": day,
                               "net_return": -1.0, "net_pnl": -p["cost_basis"], "exit_reason": "delisted",
                               "sector_excess20": p["sector_excess20"], "vol_ratio": p["vol_ratio"]})
                continue
            bar = p["path"].get(day)
            if bar and bar["tradable"]:
                p["mark"] = bar["close"]
                if day > p["entry_date"]:
                    p["held"] += 1
                    stop_hit = bar["low"] <= p["stop"]
                    time_exit = p["held"] >= HOLD_SESSIONS
                    wants_exit = p.get("exit_pending", False) or stop_hit or time_exit
                    if wants_exit:
                        if locked_limit(bar, p["code"], day, "down"):
                            p["exit_pending"] = True
                            kept.append(p)
                            continue
                        if p.get("exit_pending", False):
                            px, reason = bar["open"], "limit_unlock"
                        elif stop_hit:
                            px, reason = min(bar["open"], p["stop"]), "stop"
                        else:
                            px, reason = bar["close"], "time"
                        proceeds = p["shares"] * px * (1 - SELL_COST)
                        cash += proceeds
                        ret = proceeds / p["cost_basis"] - 1
                        trades.append({"key": p["key"], "code": p["code"], "signal_date": p["signal_date"],
                                       "entry_date": p["entry_date"], "exit_date": day,
                                       "net_return": ret, "net_pnl": proceeds - p["cost_basis"], "exit_reason": reason,
                                       "sector_excess20": p["sector_excess20"],
                                       "vol_ratio": p["vol_ratio"]})
                        continue
            kept.append(p)
        positions = kept

        occupied = {p["code"] for p in positions}
        equity = cash + sum(p["shares"] * p["mark"] for p in positions)
        gross = sum(p["shares"] * p["mark"] for p in positions)
        for e in sorted(by_entry.get(day, []), key=lambda x: (-x["sector_excess20"], x["vol10"], x["code"])):
            # The market regime is frozen at the signal close. Using entry-day close breadth
            # here would leak information unavailable at the next-session open.
            breadth20 = e["signal_breadth20"]
            breadth60 = e["signal_breadth60"]
            if breadth20 >= .55 and breadth60 >= .50:
                cap = .80
            elif breadth20 >= .50:
                cap = .40
            else:
                cap = 0.0
            if cap <= 0 or len(positions) >= MAX_POSITIONS or e["code"] in occupied:
                continue
            equity = cash + sum(p["shares"] * p["mark"] for p in positions)
            gross = sum(p["shares"] * p["mark"] for p in positions)
            vol = max(e["vol10"], 0.005)
            target_weight = min(.08, RISK_BUDGET / (vol * math.sqrt(HOLD_SESSIONS)))
            allocation = min(cash, equity * target_weight, max(0.0, equity * cap - gross))
            if allocation <= 1:
                continue
            first = e["path"].get(day)
            if not first or not first["tradable"] or first["open"] <= 0:
                continue
            if locked_limit(first, e["code"], day, "up"):
                continue
            cost_basis = allocation
            shares = allocation / (first["open"] * (1 + BUY_COST))
            positions.append({"key": e["key"], "code": e["code"], "signal_date": e["signal_date"],
                              "entry_date": day, "shares": shares, "cost_basis": cost_basis,
                              "mark": first["close"], "stop": first["open"] * (1 - STOP_PCT),
                              "held": 0, "path": e["path"], "sector_excess20": e["sector_excess20"],
                              "vol_ratio": e["vol_ratio"], "delist_date": e.get("delist_date")})
            cash -= allocation
            occupied.add(e["code"])
        equity = cash + sum(p["shares"] * p["mark"] for p in positions)
        curve.append({"date": day, "equity": equity / 1_000_000.0,
                      "exposure": (sum(p["shares"] * p["mark"] for p in positions) / equity) if equity else 0})
        previous_equity = equity
    # Open positions at a split boundary are not counted as completed trades; report them separately.
    return trades, curve, len(positions)

def evaluate_variant(events, calendar, market, name, start_oos):
    periods = [("train", "2007-01-01", "2021-01-01"),
               ("validation", "2021-01-01", "2024-01-01"),
               ("oos", "2024-01-01", start_oos)]
    report = {"variant": name, "periods": {}, "stress": {}, "gate_failures": []}
    all_trades, all_curve = [], []
    for label, lo, hi in periods:
        trades, curve, open_count = simulate(events, calendar, market, lo, hi)
        all_trades.extend(trades)
        all_curve.extend(curve)
        base = metrics(trades, curve, lo, hi, label)
        ranked = sorted(trades, key=lambda t: t["net_return"], reverse=True)
        top5_keys = {t["key"] for t in ranked[:5]}
        stressed_trades, stressed_curve, _ = simulate(events, calendar, market, lo, hi, top5_keys)
        best_days = defaultdict(float)
        for t in trades:
            best_days[t["signal_date"]] += float(t.get("net_pnl", t["net_return"]))
        top_days = set(sorted(best_days, key=best_days.get, reverse=True)[:5])
        day_keys = {e["key"] for e in events if e["signal_date"] in top_days}
        day_trades, day_curve, _ = simulate(events, calendar, market, lo, hi, day_keys)
        stress_trade_pf = pf(stressed_trades)
        stress_day_pf = pf(day_trades)
        base["open_positions_at_period_end"] = open_count
        if open_count > GATES["max_unresolved_positions"]:
            report["gate_failures"].append(label + ":unresolved_positions")
        report["periods"][label] = base
        report["stress"][label] = {"exclude_top5_trades_pf": stress_trade_pf,
                                   "exclude_best5_signal_days_pf": stress_day_pf,
                                   "trades_after_top5_exclusion": len(stressed_trades),
                                   "trades_after_best_days_exclusion": len(day_trades)}
        minimum = GATES["min_trades"][label]
        if base["trades"] < minimum: report["gate_failures"].append(label + ":sample_count")
        if not meets_pf(base["profit_factor"], GATES["pf"]):
            report["gate_failures"].append(label + ":PF")
        if not meets_pf(stress_trade_pf, GATES["stress_pf"]):
            report["gate_failures"].append(label + ":exclude_top5_trades")
        if not meets_pf(stress_day_pf, GATES["stress_pf"]):
            report["gate_failures"].append(label + ":exclude_best5_signal_days")
        if base["max_drawdown_pct"] < GATES["max_dd_pct"]:
            report["gate_failures"].append(label + ":MTM_drawdown")
        if base["positive_year_ratio"] < GATES["positive_year_ratio"]:
            report["gate_failures"].append(label + ":positive_year_ratio")
    report["passed_all_gates"] = not report["gate_failures"]
    return report

def self_tests():
    sample = [{"net_return": .10}, {"net_return": -.05}, {"net_return": .02}]
    assert abs(pf(sample) - 2.4) < 1e-9
    assert pf([]) is None
    assert GATES["min_trades"] == {"train": 80, "validation": 25, "oos": 25}
    assert BUY_COST > 0 and SELL_COST > BUY_COST and STOP_PCT > 0
    assert HOLD_SESSIONS == 10 and MAX_POSITIONS == 20
    days = ["2024-01-%02d" % n for n in range(1, 12)]
    path = {d: {"open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "tradable": True} for d in days}
    path[days[1]] = {"open": 98.0, "high": 99.0, "low": 90.0, "close": 91.0, "tradable": True}
    event = {"key": ("000001", days[0]), "code": "000001", "signal_date": "2023-12-29",
             "entry_date": days[0], "exit_date": days[-1], "vol10": .02,
             "sector_excess20": .05, "vol_ratio": .6, "signal_breadth20": .60,
             "signal_breadth60": .60, "path": path}
    risk_on = {d: {"breadth20": .60, "breadth60": .60} for d in days}
    trades, curve, opened = simulate([event], days, risk_on, days[0], "2024-02-01")
    assert len(trades) == 1 and trades[0]["exit_date"] == days[1] and trades[0]["exit_reason"] == "stop"
    assert curve[0]["exposure"] <= .081 and opened == 0
    risk_off_event = dict(event, signal_breadth20=.35, signal_breadth60=.30)
    risk_off = {d: {"breadth20": .60, "breadth60": .60} for d in days}
    no_trade, no_curve, _ = simulate([risk_off_event], days, risk_off, days[0], "2024-02-01")
    assert len(no_trade) == 0 and max(x["exposure"] for x in no_curve) == 0
    return {"passed": 8, "failed": 0}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily", default="merged-dataset/daily_all.csv.gz")
    ap.add_argument("--factors", default="merged-dataset/adjust_factors_all.csv.gz")
    ap.add_argument("--industry-glob", default="industry-input/industry-shards/*.csv.gz")
    ap.add_argument("--securities", default="merged-dataset/securities.csv")
    ap.add_argument("--output", default="research-output/pit-sector-regime-vol-risk.json")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        print(json.dumps(self_tests()))
        return
    import duckdb
    db = duckdb.connect()
    db.execute("SET threads=2")
    db.execute("SET memory_limit='6GB'")
    db.execute("SET max_temp_directory_size='30GB'")
    db.execute("SET temp_directory='/tmp/duckdb-pit-wave'")
    daily = str(args.daily).replace("\\", "/").replace("'", "''")
    factors = str(args.factors).replace("\\", "/").replace("'", "''")
    industry = str(args.industry_glob).replace("\\", "/").replace("'", "''")
    db.execute("CREATE VIEW raw AS SELECT CAST(date AS DATE) d, code, TRY_CAST(open AS DOUBLE) ro, TRY_CAST(high AS DOUBLE) rh, TRY_CAST(low AS DOUBLE) rl, TRY_CAST(close AS DOUBLE) rc, TRY_CAST(amount AS DOUBLE) amount, CAST(tradestatus AS VARCHAR) ts, CAST(isST AS VARCHAR) st, TRY_CAST(pctChg AS DOUBLE) pctChg FROM read_csv('" + daily + "', header=true, all_varchar=true)")
    db.execute("CREATE VIEW fac AS SELECT code, CAST(dividOperateDate AS DATE) fd, TRY_CAST(backAdjustFactor AS DOUBLE) factor FROM read_csv('" + factors + "', header=true, all_varchar=true) WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0")
    db.execute("CREATE VIEW bars AS SELECT r.d,r.code,r.ro*COALESCE(f.factor,1) o,r.rh*COALESCE(f.factor,1) h,r.rl*COALESCE(f.factor,1) l,r.rc*COALESCE(f.factor,1) c,r.amount,r.ts,r.st,TRY_CAST(r.pctChg AS DOUBLE) pct FROM raw r ASOF LEFT JOIN fac f ON r.code=f.code AND r.d>=f.fd WHERE r.rc>0 AND r.ro>0 AND r.rh>0 AND r.rl>0")
    db.execute("CREATE VIEW mem0 AS SELECT CAST(snapshot_date AS DATE) snap,code,industry,TRY_CAST(updateDate AS DATE) upd FROM read_csv('" + industry + "', header=true, all_varchar=true, union_by_name=true) WHERE industry IS NOT NULL AND trim(industry)<>'' AND industryClassification='证监会行业分类' AND TRY_CAST(updateDate AS DATE)<=TRY_CAST(snapshot_date AS DATE)")
    db.execute("CREATE VIEW mem AS SELECT *,LEAD(snap) OVER(PARTITION BY code ORDER BY snap) next_snap FROM mem0")
    db.execute("""CREATE VIEW stock0 AS SELECT *, c/LAG(c,1) OVER(PARTITION BY code ORDER BY d)-1 ret1
      FROM bars WHERE ts='1' AND LOWER(COALESCE(st,'0')) NOT IN ('1','true')
      AND (pct IS NULL OR (pct > -95 AND pct < 500))""")
    db.execute("""CREATE VIEW stock1 AS SELECT *,
      c/LAG(c,5) OVER(PARTITION BY code ORDER BY d)-1 ret5,
      c/LAG(c,20) OVER(PARTITION BY code ORDER BY d)-1 ret20,
      AVG(c) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) ma20,
      AVG(c) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
      AVG((h-l)/NULLIF(c,0)) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) amp10,
      AVG((h-l)/NULLIF(c,0)) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 39 PRECEDING AND CURRENT ROW) amp40,
      COUNT(*) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) n60
      FROM stock0 WHERE ret1 IS NULL OR (ret1 > -.95 AND ret1 < 5)""")
    db.execute("""CREATE VIEW stock AS SELECT *,
      STDDEV_SAMP(LN(1+ret1)) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) vol10,
      STDDEV_SAMP(LN(1+ret1)) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 39 PRECEDING AND CURRENT ROW) vol40
      FROM stock1""")
    db.execute("""CREATE VIEW mapped AS SELECT s.*,m.industry FROM stock s JOIN mem m ON s.code=m.code AND s.d>m.snap AND (m.next_snap IS NULL OR s.d<=m.next_snap)""")
    db.execute("""CREATE VIEW sector_day AS SELECT d,industry,AVG(ret1) sr,AVG(CASE WHEN ret1>0 THEN 1.0 ELSE 0.0 END) breadth,COUNT(*) n FROM mapped WHERE ret1 IS NOT NULL AND ret1>-.95 AND ret1<5 GROUP BY d,industry HAVING COUNT(*)>=5""")
    db.execute("""CREATE VIEW market_day AS SELECT d,AVG(CASE WHEN c>ma20 THEN 1.0 ELSE 0.0 END) breadth20,AVG(CASE WHEN c>ma60 THEN 1.0 ELSE 0.0 END) breadth60 FROM stock WHERE n60>=60 GROUP BY d""")
    db.execute("""CREATE VIEW sector_roll AS SELECT *,EXP(SUM(LN(GREATEST(.000001,1+sr))) OVER(PARTITION BY industry ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))-1 s20,AVG(breadth) OVER(PARTITION BY industry ORDER BY d ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) b5,COUNT(*) OVER(PARTITION BY industry ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) n20 FROM sector_day""")
    db.execute("""CREATE VIEW market_ret_day AS SELECT d,AVG(ret1) mret FROM stock WHERE ret1 IS NOT NULL AND ret1>-.95 AND ret1<5 GROUP BY d""")
    db.execute("""CREATE VIEW market_roll AS SELECT d,EXP(SUM(LN(GREATEST(.000001,1+mret))) OVER(ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW))-1 m20 FROM market_ret_day""")
    db.execute("""CREATE VIEW features AS SELECT s.*,r.s20,r.b5,r.n20,(r.s20-m.m20) sector_excess20,m.m20 market20,md.breadth20,md.breadth60 FROM mapped s JOIN sector_roll r ON s.d=r.d AND s.industry=r.industry JOIN market_roll m ON s.d=m.d JOIN market_day md ON s.d=md.d""")
    db.execute("""CREATE VIEW raw_signal AS SELECT *,LEAD(d) OVER(PARTITION BY code ORDER BY d) next_session,
      CASE WHEN n60>=60 AND n20>=20 AND sector_excess20>=0.03 AND b5>=0.55 AND vol10 IS NOT NULL AND vol40 IS NOT NULL AND vol10<=0.75*vol40 AND amp10<=0.80*amp40 AND c>ma60 AND c BETWEEN ma20*0.97 AND ma20*1.04 AND ret5 BETWEEN -0.06 AND 0.04 AND ret20<0.25 THEN 1 ELSE 0 END sig FROM features""")
    db.execute("""CREATE VIEW cooldown AS SELECT *,SUM(sig) OVER(PARTITION BY code ORDER BY d ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING) prior_signals FROM raw_signal""")
    db.execute("""CREATE VIEW signals0 AS SELECT *,next_session AS entry_date FROM cooldown WHERE sig=1 AND COALESCE(prior_signals,0)=0""")
    db.execute("""CREATE VIEW signals AS SELECT * FROM signals0 WHERE entry_date IS NOT NULL""")
    signal_count = db.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    if signal_count == 0:
        raise RuntimeError("No PIT sector/volatility signals found; do not publish a pass report.")
    # Candidate paths are bounded to the ten-session holding window plus entry day.
    db.execute("""CREATE VIEW paths AS SELECT s.code,s.d signal_date,s.entry_date,s.vol10,s.sector_excess20,s.breadth20 signal_breadth20,s.breadth60 signal_breadth60,COALESCE(s.amp10/NULLIF(s.amp40,0),999.0) amp_ratio,
      s.vol10/NULLIF(s.vol40,0) vol_ratio,b.d,b.o,b.h,b.l,b.c,b.ts,b.pct,b.st,
      ROW_NUMBER() OVER(PARTITION BY s.code,s.d ORDER BY b.d) path_n
      FROM signals s JOIN bars b ON b.code=s.code AND b.d>=s.entry_date AND b.ts='1'
      AND (b.pct IS NULL OR (b.pct > -95 AND b.pct < 500))""")
    path_rows = db.execute("SELECT code,signal_date,entry_date,vol10,sector_excess20,signal_breadth20,signal_breadth60,amp_ratio,vol_ratio,d,o,h,l,c,ts,pct,st FROM paths WHERE path_n<=31 ORDER BY entry_date,code,d").fetchall()
    events_map = {}
    for row in path_rows:
        code, sd, ed, vol, excess, sb20, sb60, ar, vr, d, o, h, l, c, ts, pct, st = row
        key = (str(code), sd.isoformat())
        if key not in events_map:
            events_map[key] = {"key": key, "code": str(code), "signal_date": sd.isoformat(),
                "entry_date": ed.isoformat(), "vol10": float(vol), "sector_excess20": float(excess),
                "signal_breadth20": float(sb20), "signal_breadth60": float(sb60),
                "vol_ratio": float(vr), "amp_ratio": float(ar), "path": {}}
        events_map[key]["path"][d.isoformat()] = {"open": float(o), "high": float(h), "low": float(l),
            "close": float(c), "tradable": str(ts).strip() == "1", "pct": float(pct) if pct is not None else None, "st": str(st)}
    out_dates = load_out_dates(args.securities)
    events = []
    for e in events_map.values():
        path_dates = sorted(e["path"])
        planned_exit = path_dates[min(HOLD_SESSIONS, len(path_dates) - 1)]
        out_date = out_dates.get(e["code"])
        e["delist_date"] = out_date if out_date and out_date > e["entry_date"] else None
        e["exit_date"] = min(planned_exit, e["delist_date"]) if e["delist_date"] else planned_exit
        has_early_delisting = bool(e["delist_date"] and e["delist_date"] < planned_exit)
        if len(path_dates) >= HOLD_SESSIONS + 1 or (has_early_delisting and path_dates):
            events.append(e)
    calendar = [r[0].isoformat() for r in db.execute("SELECT DISTINCT d FROM bars ORDER BY d").fetchall()]
    market_rows = db.execute("SELECT d,breadth20,breadth60 FROM market_day ORDER BY d").fetchall()
    market = {r[0].isoformat(): {"breadth20": float(r[1]), "breadth60": float(r[2])} for r in market_rows if r[1] is not None and r[2] is not None}
    dataset_end = calendar[-1]
    dataset_end_exclusive = (date.fromisoformat(dataset_end) + timedelta(days=1)).isoformat()
    daily_rows, security_count, first_daily_date, last_daily_date = db.execute(
        "SELECT COUNT(*),COUNT(DISTINCT code),MIN(d),MAX(d) FROM bars").fetchone()
    excluded_extreme_pct_rows = db.execute(
        "SELECT COUNT(*) FROM raw WHERE TRY_CAST(pctChg AS DOUBLE) IS NOT NULL AND (TRY_CAST(pctChg AS DOUBLE)<=-95 OR TRY_CAST(pctChg AS DOUBLE)>=500)").fetchone()[0]
    excluded_extreme_return_rows = db.execute(
        "SELECT COUNT(*) FROM stock0 WHERE ret1 IS NOT NULL AND (ret1<=-.95 OR ret1>=5)").fetchone()[0]
    membership_rows, industry_count = db.execute(
        "SELECT COUNT(*),COUNT(DISTINCT industry) FROM mem0").fetchone()
    # Conservative parameter neighbour: stricter sector excess and contraction thresholds.
    variants = {}
    for name, e_min, v_ratio, amp_ratio in (("PIT_SECTOR_REGIME_VOL_RISK_V1", .03, .75, .80),
                                            ("PIT_SECTOR_RISK_CONSERVATIVE", .04, .65, .70)):
        if name.endswith("CONSERVATIVE"):
            # Re-filter candidate events using the thresholds retained on each event.
            selected = [e for e in events if e["sector_excess20"] >= e_min and e["vol_ratio"] <= v_ratio and e["amp_ratio"] <= amp_ratio]
        else:
            selected = [e for e in events if e["sector_excess20"] >= e_min and e["vol_ratio"] <= v_ratio]
        variants[name] = evaluate_variant(selected, calendar, market, name, dataset_end_exclusive)
    both_pass = all(v["passed_all_gates"] for v in variants.values())
    report = {"schema_version": 1, "strategy_family": "PIT_SECTOR_REGIME_VOL_RISK",
      "status": "PASS" if both_pass else "REJECTED_OR_INSUFFICIENT",
      "liveEnabled": False, "liveTradingAllowed": False,
      "data": {"daily_file": args.daily, "factor_file": args.factors, "industry_glob": args.industry_glob,
        "last_date": dataset_end, "first_date": str(first_daily_date), "daily_rows": daily_rows,
        "securities": security_count, "security_master_file": args.securities,
        "security_master_out_dates": len(out_dates), "industry_membership_rows": membership_rows,
        "excluded_extreme_pct_rows": excluded_extreme_pct_rows,
        "excluded_extreme_price_return_rows": excluded_extreme_return_rows,
        "industries": industry_count, "signals": len(events), "variants": len(variants)},
      "execution": {"entry": "next exchange session open after signal close", "T_plus_1": True,
        "buy_cost": BUY_COST, "sell_cost": SELL_COST, "stop_loss_pct": STOP_PCT,
        "holding_sessions": HOLD_SESSIONS, "max_positions": MAX_POSITIONS,
        "risk_budget_per_position": RISK_BUDGET, "market_exposure_caps": {"strong": .80, "repair": .40, "defensive": 0.0}},
      "gates": GATES, "variants": variants,
      "parameter_neighborhood_pass": both_pass,
      "limitations": ["BaoStock point-in-time ST, board-specific price limits, historical delisting proceeds and intraday execution are not fully reconstructed.",
        "Daily low stop fills use conservative open-or-stop approximation, not tick data.",
        "Industry snapshots are usable only after snapshot_date; updateDate must not exceed snapshot_date.",
        "A pass is research evidence only; it does not enable live trading."]}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": report["status"], "signals": len(events), "variants": {
      k: {"passed": v["passed_all_gates"], "failures": v["gate_failures"]} for k,v in variants.items()}}, ensure_ascii=False))

if __name__ == "__main__":
    main()
