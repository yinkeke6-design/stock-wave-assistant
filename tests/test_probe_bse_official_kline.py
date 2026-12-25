import json
from scripts import probe_bse_official_kline as probe

def fixture():
    return ("callback("+json.dumps({"status":0,"data":[{
        "jsrq":"20211115","jrkp":"10","drzd":"11","drzx":"9","jrsp":"10.5",
        "zrsp":"9.5","cjl":"1000","cjje":"10000"
    }]})+");").encode()

def test_bse_official_kline_normalizes_daily_bar_and_keeps_publication_unknown(tmp_path):
    report=probe.collect(["920680"],tmp_path,fetcher=lambda code,url:fixture())
    rows=[json.loads(x) for x in (tmp_path/"bse_official_daily_bars.jsonl").read_text().splitlines()]
    assert report["coverage_complete"] is True
    assert rows[0]["trade_date"]=="2021-11-15"
    assert rows[0]["close"]==10.5
    assert rows[0]["source_public_at"] is None
    assert report["source_public_at_verified_rows"]==0

def test_bse_official_kline_rejects_duplicate_trade_dates():
    raw=json.dumps({"status":0,"data":[{"jsrq":"20211115"},{"jsrq":"20211115"}]}).encode()
    parsed=probe.parse_jsonp(raw)
    try:
        probe.normalize_bars("920680",parsed["rows"])
    except ValueError as exc:
        assert "duplicate" in str(exc)
    else:
        raise AssertionError("duplicate BSE K-line dates must fail closed")
