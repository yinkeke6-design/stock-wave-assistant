#!/usr/bin/env python3
"""Broad A-share main-wave event discovery from point-in-time daily bars.

This is an event-labeling/discovery screen, NOT a trading strategy or a causal study.
All predictors are computed at the candidate date; future bars are used only for labels.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import duckdb

HORIZONS = (60, 120, 180, 250)
TARGETS = (0.50, 0.80, 1.00, 1.50)


def deduplicate(events, cooldown=120):
    """Keep the earliest candidate per security within a cooldown window."""
    kept, next_allowed = [], {}
    for event in sorted(events, key=lambda x: (x["code"], int(x["rn"]))):
        code, rn = event["code"], int(event["rn"])
        if rn < next_allowed.get(code, -1):
            continue
        kept.append(event)
        next_allowed[code] = rn + cooldown
    return kept


def summarize(events):
    result = {"events": len(events), "unique_stocks": len({x["code"] for x in events}),
              "by_year": {}, "by_horizon_target": {}}
    for e in events:
        year = str(e["signal_date"])[:4]
        result["by_year"][year] = result["by_year"].get(year, 0) + 1
    result["label_coverage"] = {}
    for h in HORIZONS:
        col = f"future_return_{h}d"
        labeled = [e for e in events if e.get(col) is not None]
        result["label_coverage"][f"{h}d"] = {
            "labeled_events": len(labeled),
            "incomplete_events": len(events) - len(labeled),
        }
        for target in TARGETS:
            key = f"{h}d_{int(target*100)}pct"
            hit = [e for e in labeled if float(e[col]) >= target * 100]
            result["by_horizon_target"][key] = {
                "events": len(hit), "unique_stocks": len({x["code"] for x in hit})}
    return result


def run(daily, factors, output, cooldown=120):
    con = duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='5GB'")
    con.execute("SET max_temp_directory_size='25GB'")
    con.execute("SET temp_directory='/tmp/duckdb-main-wave-spill'")
    d = str(Path(daily).resolve()).replace("'", "''")
    f = str(Path(factors).resolve()).replace("'", "''")
    con.execute(f"""
      CREATE TEMP TABLE factor AS
      SELECT code, CAST(dividOperateDate AS DATE) fd,
             TRY_CAST(backAdjustFactor AS DOUBLE) factor
      FROM read_csv_auto('{f}', header=true, compression='gzip', all_varchar=true)
      WHERE TRY_CAST(backAdjustFactor AS DOUBLE)>0
    """)
    con.execute(f"""
      CREATE TEMP TABLE bars AS
      SELECT CAST(b.date AS DATE) d, b.code,
        TRY_CAST(b.open AS DOUBLE)*coalesce(f.factor,1.0) o,
        TRY_CAST(b.high AS DOUBLE)*coalesce(f.factor,1.0) h,
        TRY_CAST(b.low AS DOUBLE)*coalesce(f.factor,1.0) l,
        TRY_CAST(b.close AS DOUBLE)*coalesce(f.factor,1.0) c,
        TRY_CAST(b.amount AS DOUBLE) amount,
        TRY_CAST(b.pctChg AS DOUBLE) pct,
        TRY_CAST(b.turn AS DOUBLE) turn,
        upper(trim(CAST(b.isST AS VARCHAR))) st,
        trim(CAST(b.tradestatus AS VARCHAR)) ts
      FROM read_csv_auto('{d}', header=true, compression='gzip', all_varchar=true) b
      ASOF LEFT JOIN factor f
        ON b.code=f.code AND CAST(b.date AS DATE)>=f.fd
      WHERE TRY_CAST(b.close AS DOUBLE)>0 AND TRY_CAST(b.high AS DOUBLE)>0
        AND TRY_CAST(b.low AS DOUBLE)>0 AND TRY_CAST(b.amount AS DOUBLE)>=0
        AND trim(CAST(b.tradestatus AS VARCHAR))='1'
    """)
    con.execute("""
      CREATE TEMP TABLE indexed AS
      SELECT *, row_number() OVER(PARTITION BY code ORDER BY d) rn
      FROM bars
    """)
    con.execute("""
      CREATE TEMP TABLE feature AS
      SELECT *,
        max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 60 PRECEDING AND 1 PRECEDING) prior_hi60,
        max(h) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 120 PRECEDING AND 1 PRECEDING) prior_hi120,
        min(l) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 120 PRECEDING AND 1 PRECEDING) prior_lo120,
        avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) ma20,
        avg(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) ma60,
        avg(amount) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) amt5,
        avg(amount) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) amt20,
        stddev_samp(pct) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) vol20,
        stddev_samp(pct) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) vol60,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 60 FOLLOWING) fmax60,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 120 FOLLOWING) fmax120,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 180 FOLLOWING) fmax180,
        max(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 250 FOLLOWING) fmax250,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 60 FOLLOWING) future_n60,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 120 FOLLOWING) future_n120,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 180 FOLLOWING) future_n180,
        count(c) OVER(PARTITION BY code ORDER BY rn ROWS BETWEEN 1 FOLLOWING AND 250 FOLLOWING) future_n250
      FROM indexed
    """)
    # Two broad trigger families; no future information enters these conditions.
    con.execute("""
      CREATE TEMP TABLE candidates AS
      SELECT *,
        (prior_hi120-prior_lo120)/NULLIF(c,0)*100 base_width_pct,
        amt5/NULLIF(amt20,0) amount_ratio_5_20,
        vol20/NULLIF(vol60,0) vol_ratio_20_60,
        (prior_hi120-c)/NULLIF(c,0)*100 distance_to_120d_high_pct
      FROM feature
      WHERE rn>120
        AND coalesce(st,'') NOT IN ('1','TRUE','T','Y','YES')
        AND ((c>prior_hi120) OR (c>prior_hi60 AND ma20>ma60 AND amt5>=amt20*1.2))
    """)
    rows = con.execute("""
      SELECT code, CAST(d AS VARCHAR) signal_date, rn, c signal_close,
        base_width_pct, amount_ratio_5_20, vol_ratio_20_60,
        distance_to_120d_high_pct, turn,
        future_n60, future_n120, future_n180, future_n250,
        CASE WHEN future_n60=60 THEN (fmax60/c-1)*100 END future_return_60d,
        CASE WHEN future_n120=120 THEN (fmax120/c-1)*100 END future_return_120d,
        CASE WHEN future_n180=180 THEN (fmax180/c-1)*100 END future_return_180d,
        CASE WHEN future_n250=250 THEN (fmax250/c-1)*100 END future_return_250d
      FROM candidates
      ORDER BY code, rn
    """).fetchall()
    cols = ["code","signal_date","rn","signal_close","base_width_pct",
            "amount_ratio_5_20","vol_ratio_20_60","distance_to_120d_high_pct",
            "turn","future_n60","future_n120","future_n180","future_n250",
            "future_return_60d","future_return_120d",
            "future_return_180d","future_return_250d"]
    events = [dict(zip(cols, row)) for row in rows]
    events = deduplicate(events, cooldown)
    report = {
      "status": "exploratory_main_wave_event_discovery_not_strategy",
      "dataset": {"daily_file": Path(daily).name, "factor_file": Path(factors).name},
      "definition": {
        "candidate": "close breaks prior 120-session high OR breaks prior 60-session high with MA20>MA60 and 5-session average amount >=1.2x 20-session average",
        "labels": "maximum future adjusted close return over each complete 60/120/180/250 stock-traded-bar horizon; every incomplete horizon is null and its observed future bar count is retained",
        "predictors": "strictly through candidate-date close; future bars are labels only",
        "deduplication": f"earliest event per security with {cooldown}-eligible-session cooldown",
        "universe": "all tradestatus=1 rows retained for continuous history and forward labels; non-ST is enforced only on candidate signal dates; BaoStock universe limitations remain",
        "warning": "All technical candidates are retained regardless of later performance or future-window completeness. A horizon label is populated only when that many future stock-traded bars exist; incomplete windows (including late-sample or early-delisting cases) remain in the catalog with null labels and explicit observed counts. Horizons count rows with tradestatus=1 for that security; suspension days are skipped, so these are stock-traded bars rather than exchange-wide sessions. ST rows after a candidate remain in its forward path; only candidate-date ST rows are excluded. A high future maximum is a discovery label, not a tradable return; execution, drawdown path, matching controls and point-in-time news/fundamentals are not yet included."
      },
      "summary": summarize(events),
      "events": events
    }
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    con.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--daily", required=True)
    p.add_argument("--factors", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--cooldown", type=int, default=120)
    a = p.parse_args()
    if a.cooldown < 1:
        raise SystemExit("--cooldown must be positive")
    run(a.daily, a.factors, a.output, a.cooldown)


if __name__ == "__main__":
    main()
