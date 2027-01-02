import json
import pytest
from scripts import probe_bse_daily_report_turnover as probe

def test_bse_daily_report_extracts_official_turnover_and_keeps_publication_unknown(tmp_path):
    raw=json.dumps([{"xxzrlx":"2","rq":"20261224","hqcjje":123456789.0}]).encode()
    report=probe.collect(None,["2026-12-24"],tmp_path,fetcher=lambda day:raw)
    rows=[json.loads(x) for x in (tmp_path/"bse_daily_turnover.jsonl").read_text().splitlines()]
    assert report["coverage_complete"] is True
    assert rows[0]["turnover_amount"]==123456789.0
    assert rows[0]["source_public_at"] is None
    assert report["source_public_at_verified_rows"]==0

def test_bse_daily_report_rejects_wrong_trade_date():
    raw=json.dumps([{"xxzrlx":"2","rq":"20261223","hqcjje":123.0}]).encode()
    with pytest.raises(ValueError,match="date mismatch"):
        probe.parse_report(raw,"2026-12-24")
