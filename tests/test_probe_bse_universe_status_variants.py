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


def test_legacy_status_variant_pages_are_bounded_and_not_promoted_to_bse_history(tmp_path):
    calls=[]
    row={"xxzqdm":"430019","xxzqjc":"旧市场样本","xxgprq":"20070928","xxjsrq":"20261225"}
    def fetch(variant,page):
        calls.append((variant,page))
        return payload(172 if variant=="0" else 112,[row])
    report=probe.collect(tmp_path,page_fetcher=fetch)
    assert len([x for x in calls if x[0]=="0"])==5
    assert len([x for x in calls if x[0]=="1"])==5
    assert report["eligible_as_bse_historical_roster"] is False
    assert report["observed_code_prefixes"]==["43"]
    assert report["pagination_complete"] is False
