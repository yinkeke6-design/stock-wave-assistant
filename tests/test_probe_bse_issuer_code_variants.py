import json
from scripts import probe_bse_issuer_code_variants as probe

def test_bse_roster_variant_parser_extracts_listing_date():
    raw=b'[{"totalPages":1,"content":[{"xxzqdm":"920305","xxzqjc":"äºåé","fxssrq":"2022-12-12"}]}]'
    rows,total=probe.parse_roster(raw)
    assert total==1
    assert rows[0]["xxzqdm"]=="920305"
    assert rows[0]["fxssrq"]=="2022-12-12"

def test_bse_variant_probe_records_candidate_listing_date_and_raw_hash(tmp_path):
    raw=b'[{"totalPages":1,"content":[{"xxzqdm":"920305","xxzqjc":"äºåé","fxssrq":"2022-12-12"}]}]'
    report=probe.collect(tmp_path,["920305"],page_fetcher=lambda code,variant:raw)
    assert report["candidate_codes_with_roster_row"]==["920305"]
    rows=[json.loads(x) for x in (tmp_path/"bse_issuer_code_variant_matches.jsonl").read_text().splitlines()]
    assert rows[0]["ipoDate"]=="2022-12-12"
    assert len(rows[0]["source_payload_sha256"])==64
