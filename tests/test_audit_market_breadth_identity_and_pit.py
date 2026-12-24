import json
from scripts.audit_market_breadth_identity_and_pit import audit

def test_c2_c6_fail_closed_without_delisted_bse_and_official_publish_time(tmp_path):
    src=tmp_path/"source"; bse=tmp_path/"bse"; market=tmp_path/"market"
    src.mkdir(); bse.mkdir(); market.mkdir()
    (src/"security-master-all-instruments.jsonl").write_text(json.dumps({"code":"sh.600000","type":"1"})+"\n")
    (src/"equity-universe.jsonl").write_text(json.dumps({"code":"sh.600000","type":"1"})+"\n")
    (bse/"bse_probe_manifest.json").write_text(json.dumps({"source":"Eastmoney","current_universe_complete":True}))
    (bse/"bse_securities.csv").write_text("code,name,list_date\n830001,Example,20200101\n")
    (market/"normalized.jsonl").write_text(json.dumps({"source_public_at":None,"known_at":"2026-12-24T00:00:00Z","source_record":{"trade_date":"20261223"}})+"\n")
    report=audit(src,bse,market)
    assert report["bse_current_unique_codes"] == 1
    assert report["historical_delisted_bse_coverage"] is False
    assert report["C2"]["pass"] is False
    assert report["C6"]["pass"] is False
    assert report["contract_pass"] is False
