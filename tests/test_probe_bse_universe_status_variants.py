import json
from scripts import probe_bse_universe_status_variants as probe

def payload(total_pages, rows):
    return json.dumps([{"totalPages":total_pages,"content":rows}],ensure_ascii=False).encode()

def test_bse_global_status_variants_are_paginated_and_hashed(tmp_path):
    row={"xxzqdm":"920305","xxzqjc":"云创退","fxssrq":"20201223"}
    report=probe.collect(tmp_path,page_fetcher=lambda variant,page:payload(1,[row]) if variant in ("0","2") else payload(0,[]))
    assert report["pagination_complete"] is True
    assert report["variants"][0]["rows"]==1
    assert report["variants"][1]["rows"]==0
    assert len(report["output_jsonl"]["sha256"])==64
