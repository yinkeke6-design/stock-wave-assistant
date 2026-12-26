import csv
import json

import pytest

from scripts.probe_bse_920_code_range import collect


def payload(rows):
    return ("callback("+json.dumps({"status":0,"data":rows})+");").encode()


def bar():
    return {"jsrq":"20211115","jrkp":"10","drzd":"11","drzx":"9","jrsp":"10.5",
            "zrsp":"9.5","cjl":"1000","cjje":"10000"}


def test_range_scan_finds_noncurrent_official_kline_codes_and_checkpoints(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920000,当前公司,20201223\n",encoding="utf-8")
    calls=[]
    def fetch(code):
        calls.append(code)
        return payload([bar()] if code=="920001" else [])
    out=tmp_path/"out"
    report=collect(current,out,start=920000,end=920002,workers=2,fetcher=fetch)
    rows=[json.loads(x) for x in (out/"bse_920_code_range.jsonl").read_text().splitlines()]
    assert report["range_scan_complete"] is True
    assert report["current_roster_codes"]==1
    assert report["historical_codes_with_official_bars"]==1
    assert report["historical_candidate_codes"]==["920001"]
    assert report["empty_codes"]==1
    assert rows[0]["status"]=="current_roster_verified"
    assert set(calls)=={"920001","920002"}

    resumed=collect(current,out,start=920000,end=920002,workers=2,
                    fetcher=lambda code: (_ for _ in ()).throw(AssertionError("must resume")))
    assert resumed["range_scan_complete"] is True


def test_range_scan_refuses_stale_checkpoint_when_current_roster_changes(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920000,当前公司,20201223\n",encoding="utf-8")
    out=tmp_path/"out"
    collect(current,out,start=920000,end=920001,fetcher=lambda code:payload([]))
    current.write_text("code,name,list_date\n920000,变更公司,20201223\n",encoding="utf-8")
    with pytest.raises(ValueError,match="roster changed"):
        collect(current,out,start=920000,end=920001,fetcher=lambda code:payload([]))


def test_range_scan_refetches_completed_code_when_raw_payload_hash_changes(tmp_path):
    current=tmp_path/"current.csv"
    current.write_text("code,name,list_date\n920000,当前公司,20201223\n",encoding="utf-8")
    out=tmp_path/"out";calls=[]
    collect(current,out,start=920000,end=920001,
            fetcher=lambda code:(calls.append(code) or payload([bar()])))
    raw=out/"raw"/"920001.json"
    raw.write_bytes(payload([]))
    resumed=collect(current,out,start=920000,end=920001,
                    fetcher=lambda code:(calls.append(code) or payload([bar()])))
    assert calls==["920001","920001"]
    assert resumed["historical_codes_with_official_bars"]==1
    assert resumed["range_scan_complete"] is True
