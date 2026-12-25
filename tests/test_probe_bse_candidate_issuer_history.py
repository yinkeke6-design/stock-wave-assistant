import json
from scripts import probe_bse_candidate_issuer_history as probe

def payload(rows, total=None):
    data={"listInfo":{"content":rows,"totalElements":len(rows) if total is None else total}}
    return ("callback("+json.dumps([data])+")").encode()

def test_bse_company_announcement_candidate_is_preserved_and_hashed(tmp_path):
    row={
        "companyCd":"920305","companyName":"云创退",
        "disclosureTitle":"关于公司股票终止上市暨摘牌的公告",
        "publishDate":"2026-07-28","destFilePath":"/files/delist.pdf",
    }
    report=probe.collect(tmp_path,["920305"],page_fetcher=lambda code,page,layer:payload([row],1))
    rows=[json.loads(x) for x in (tmp_path/"bse_candidate_issuer_notices.jsonl").read_text().splitlines()]
    assert report["candidate_codes_with_official_notice"] == ["920305"]
    assert rows[0]["code"] == "920305"
    assert rows[0]["source_public_at_verified"] is False
    assert rows[0]["source_url"] == "https://www.bse.cn/files/delist.pdf"
    assert len(rows[0]["source_payload_sha256"]) == 64
    assert report["historical_identity_complete"] is False

def test_empty_official_company_result_is_not_proof_of_no_delisting(tmp_path):
    report=probe.collect(tmp_path,["920680"],page_fetcher=lambda code,page,layer:payload([],0))
    assert report["candidate_codes_not_confirmed"] == ["920680"]
    assert report["pagination_complete"] is True
    assert report["historical_identity_complete"] is False
    assert "does not prove" in report["limitation"]


def test_candidate_history_checkpoint_resumes_and_revalidates_raw_pages(tmp_path):
    calls=[]
    out=tmp_path/"checkpointed"
    fetch=lambda code,page,layer:(calls.append((code,page,layer)) or payload([],0))
    first=probe.collect(out,["920681"],page_fetcher=fetch)
    assert first["pagination_complete"] is True
    assert len(calls)==len(probe.LAYERS)
    checkpoint=json.loads((out/"checkpoint.json").read_text())
    assert checkpoint["completed_codes"]==["920681"]

    calls.clear()
    resumed=probe.collect(out,["920681"],page_fetcher=lambda *args: (_ for _ in ()).throw(AssertionError("completed issuer must resume")))
    assert resumed["pagination_complete"] is True
    assert calls==[]

    raw_page=next((out/"bse-company-notice-pages").glob("920681-layer-*-page-0000.json"))
    raw_page.write_bytes(b"tampered")
    refetched=probe.collect(out,["920681"],page_fetcher=fetch)
    assert len(calls)==len(probe.LAYERS)
    assert refetched["pagination_complete"] is True
    refreshed=json.loads((out/"checkpoint.json").read_text())
    assert refreshed["completed_codes"]==["920681"]
