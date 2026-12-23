import csv, gzip, importlib.util, tempfile
from pathlib import Path

spec=importlib.util.spec_from_file_location("derive",Path("scripts/derive_market_breadth_suspension.py"))
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_breadth_and_observed_suspension():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t); source=root/"daily.csv.gz"; out=root/"out"
        fields=["date","code","close","preclose","volume","amount","tradestatus","pctChg","isST"]
        rows=[
          ["2024-01-02","sh.600000","11","10","100","1000","1","10","0"],
          ["2024-01-02","sz.000001","9","10","200","2000","1","-10","0"],
          ["2024-01-02","sh.600001","10","10","0","0","0","","1"],
          ["2024-01-03","sh.600000","12","11","100","1200","1","9","0"],
        ]
        with gzip.open(source,"wt",newline="",encoding="utf-8") as f:
            w=csv.writer(f); w.writerow(fields); w.writerows(rows)
        result=m.derive(source,out)
        with (out/"market_breadth_daily.csv").open() as f:
            data=list(csv.DictReader(f))
        assert data[0]["advancers"]=="1" and data[0]["decliners"]=="1"
        assert data[0]["suspended_observed"]=="1"
        with (out/"suspension_observations.csv").open() as f:
            obs=list(csv.DictReader(f))
        assert len(obs)==1 and obs[0]["code"]=="sh.600001"
        assert result["pit_ready"] is False
        assert result["coverage_status"]=="partial_inherited"
