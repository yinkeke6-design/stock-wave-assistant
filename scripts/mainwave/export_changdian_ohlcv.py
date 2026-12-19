#!/usr/bin/env python3
"""Export compact adjusted OHLCV for Changdian from the preserved BaoStock cache."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mainwave.data_standard import DEFAULT_BAOSTOCK_DIR, DEFAULT_CACHE_DIR
from mainwave.market_engine import load_stock_bars

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",required=True)
    a=p.parse_args()
    bars=load_stock_bars("sh.600584",baostock_dir=DEFAULT_BAOSTOCK_DIR,cache_dir=DEFAULT_CACHE_DIR)
    rows=[]
    for b in bars:
        if b.get("tradestatus")!="1" or not b.get("adj_close"):
            continue
        rows.append({k:b.get(k) for k in ("date","open","high","low","close","adj_open","adj_high","adj_low","adj_close","volume","amount","turn","pctChg","tradestatus","isST")})
    out={"schema_version":"changdian-adjusted-ohlcv-v1","code":"sh.600584",
         "source":"preserved BaoStock full dataset; backward-adjusted OHLC and raw volume/amount",
         "bar_count":len(rows),"start_date":rows[0]["date"] if rows else None,
         "end_date":rows[-1]["date"] if rows else None,"bars":rows}
    Path(a.output).parent.mkdir(parents=True,exist_ok=True)
    Path(a.output).write_text(json.dumps(out,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(json.dumps({k:out[k] for k in ("code","bar_count","start_date","end_date","source")},ensure_ascii=False))
if __name__=="__main__":main()
