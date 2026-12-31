#!/usr/bin/env python3
"""Synthetic tests for breadth and suspension/resumption derivation."""
import csv, gzip, json, subprocess, sys, tempfile
from pathlib import Path

def main():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td); src=root/"daily.csv.gz"; out=root/"out"
        rows=[
          ["2026-01-02","sh.600000","1","10","100","1000"],
          ["2026-01-02","sz.000001","1","-2","200","2000"],
          ["2026-01-03","sh.600000","0","","0","0"],
          ["2026-01-03","sz.000001","1","0","300","3000"],
          ["2026-01-04","sh.600000","1","3","400","4000"],
        ]
        with gzip.open(src,"wt",newline="",encoding="utf-8") as f:
            w=csv.writer(f); w.writerow(["date","code","tradestatus","pctChg","amount","volume"]); w.writerows(rows)
        repo=Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable,str(repo/"scripts/derive_market_breadth_suspension.py"),
                        "--input",str(src),"--output",str(out)],check=True)
        with (out/"market_breadth_daily.csv").open(encoding="utf-8") as f:
            data={r["date"]:r for r in csv.DictReader(f)}
        assert data["2026-01-02"]["advancers"]=="1"
        assert data["2026-01-02"]["decliners"]=="1"
        assert data["2026-01-03"]["non_trading_observations"]=="1"
        with (out/"suspension_resumption_observations.csv").open(encoding="utf-8") as f:
            events=list(csv.DictReader(f))
        assert any(x["event"]=="observed_suspension_start" for x in events)
        assert any(x["event"]=="observed_resumption" for x in events)
        manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
        assert manifest["coverage_status"]=="partial_inherited"
        assert manifest["strict_pit_ready"] is False
        print("PASS: breadth, non-trading observations, transition events, and fail-closed coverage.")
if __name__=="__main__": main()
