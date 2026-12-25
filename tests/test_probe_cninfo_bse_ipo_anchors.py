import json
from scripts import probe_cninfo_bse_ipo_anchors as probe

def test_cninfo_ipo_anchor_retains_verified_publication_timestamp(tmp_path):
    stamp=1636963200000
    payload={"totalRecord":1,"announcements":[{
        "secCode":"920305","announcementId":"ipo-1","announcementTitle":"公司首次公开发行股票并在北京证券交易所上市公告书",
        "announcementTime":stamp,"adjunctUrl":"2021/11/15/ipo.pdf","secName":"样本公司"
    }]}
    report=probe.collect(tmp_path,["920305"],org_resolver=lambda session,code:"org-1",page_fetcher=lambda session,code,org,page:payload)
    rows=[json.loads(x) for x in (tmp_path/"bse_ipo_anchors.jsonl").read_text().splitlines()]
    assert report["pagination_complete"] is True
    assert report["codes_with_ipo_anchor"] == ["920305"]
    assert rows[0]["source_public_at_verified"] is True
    assert rows[0]["document_url"].endswith("ipo.pdf")
    assert report["ipo_dates_verified"] is False

def test_follow_on_offering_is_not_mistaken_for_ipo_anchor(tmp_path):
    payload={"totalRecord":1,"announcements":[{
        "secCode":"920680","announcementId":"follow-1","announcementTitle":"向特定对象发行股票上市公告书",
        "announcementTime":1636963200000,"adjunctUrl":"follow.pdf"
    }]}
    report=probe.collect(tmp_path,["920680"],org_resolver=lambda session,code:"org-2",page_fetcher=lambda session,code,org,page:payload)
    assert report["anchor_rows"] == 0
    assert report["codes_without_ipo_anchor"] == ["920680"]
