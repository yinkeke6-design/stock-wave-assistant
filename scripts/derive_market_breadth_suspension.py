#!/usr/bin/env python3
"""Derive auditable daily breadth and observed suspension/resumption events from raw BaoStock bars.

This does NOT infer that a missing bar is a suspension, and does NOT calculate limit-up/down
counts because historical board/ST price-limit rules are not available in this input.
"""
from __future__ import annotations
import argparse, csv, gzip, json
from collections import defaultdict
from pathlib import Path

def derive(source: Path, output: Path, input_manifest: Path | None = None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    daily = defaultdict(lambda: {"observed": 0, "trading": 0, "non_trading": 0,
                                 "advancers": 0, "decliners": 0, "unchanged": 0,
                                 "amount": 0.0, "volume": 0.0})
    # Keep only the previous observed status per security; order is checked explicitly.
    previous = {}
    suspensions, resumptions = [], []
    with gzip.open(source, "rt", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        required = {"date", "code", "tradestatus", "pctChg", "amount", "volume"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(f"daily input missing required columns: {sorted(required - set(reader.fieldnames or []))}")
        for row in reader:
            day, code = row["date"], row["code"]
            if not day or not code:
                continue
            status = str(row.get("tradestatus", "")).strip()
            item = daily[day]
            item["observed"] += 1
            if status == "1":
                item["trading"] += 1
                try:
                    pct = float(row.get("pctChg") or 0)
                except ValueError:
                    pct = 0.0
                item["advancers" if pct > 0 else "decliners" if pct < 0 else "unchanged"] += 1
                for field in ("amount", "volume"):
                    try:
                        item[field] += float(row.get(field) or 0)
                    except ValueError:
                        pass
            elif status == "0":
                item["non_trading"] += 1
                suspensions.append({"code": code, "date": day, "event": "non_trading_observation",
                                    "source_field": "tradestatus", "source_value": status})
            old = previous.get(code)
            if old and old[0] < day:
                if old[1] == "0" and status == "1":
                    resumptions.append({"code": code, "date": day, "event": "observed_resumption",
                                        "previous_observed_date": old[0], "source_field": "tradestatus"})
                elif old[1] == "1" and status == "0":
                    suspensions.append({"code": code, "date": day, "event": "observed_suspension_start",
                                        "previous_observed_date": old[0], "source_field": "tradestatus"})
            if not old or day >= old[0]:
                previous[code] = (day, status)

    breadth_path = output / "market_breadth_daily.csv"
    fields = ["date", "observed_securities", "trading_securities", "non_trading_observations",
              "advancers", "decliners", "unchanged", "advance_decline_ratio",
              "amount_sum", "volume_sum"]
    with breadth_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for day in sorted(daily):
            x = daily[day]
            ratio = x["advancers"] / x["decliners"] if x["decliners"] else ""
            w.writerow({"date": day, "observed_securities": x["observed"],
                        "trading_securities": x["trading"], "non_trading_observations": x["non_trading"],
                        "advancers": x["advancers"], "decliners": x["decliners"],
                        "unchanged": x["unchanged"], "advance_decline_ratio": ratio,
                        "amount_sum": round(x["amount"], 4), "volume_sum": round(x["volume"], 4)})
    event_path = output / "suspension_resumption_observations.csv"
    event_fields = ["code", "date", "event", "previous_observed_date", "source_field", "source_value"]
    with event_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=event_fields); w.writeheader()
        for row in sorted(suspensions + resumptions, key=lambda x: (x["date"], x["code"], x["event"])):
            w.writerow({k: row.get(k, "") for k in event_fields})
    source_meta = {}
    if input_manifest and input_manifest.exists():
        source_meta = json.loads(input_manifest.read_text(encoding="utf-8"))
    manifest = {
        "schema_version": 1,
        "source": "BaoStock raw daily bars (tradestatus, pctChg, amount, volume)",
        "input_file": str(source),
        "input_manifest": source_meta,
        "daily_dates": len(daily),
        "breadth_rows": len(daily),
        "observed_non_trading_rows": sum(x["non_trading"] for x in daily.values()),
        "suspension_observation_events": len(suspensions),
        "resumption_events": len(resumptions),
        "coverage_status": "partial_inherited",
        "strict_pit_ready": False,
        "limitations": [
            "Coverage is inherited from the input BaoStock security universe and daily-bar coverage; no missing rows are interpreted as suspensions.",
            "tradestatus=0 is retained as a non-trading observation; it is not independently exchange-verified.",
            "No exchange-confirmed suspension notices, exact suspension intervals, or historical delisted-universe completeness are claimed.",
            "Breadth counts include only securities with observed input rows; they are not full-market counts unless upstream coverage is independently proven complete.",
            "Price-limit up/down counts are intentionally omitted because historical board and ST price-limit rules are not present in this input.",
            "PIT fields first_public_at and known_at are unavailable in the source."
        ]
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="daily.csv.gz or daily_all.csv.gz")
    p.add_argument("--output", required=True)
    p.add_argument("--input-manifest")
    a = p.parse_args()
    result = derive(Path(a.input), Path(a.output), Path(a.input_manifest) if a.input_manifest else None)
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
