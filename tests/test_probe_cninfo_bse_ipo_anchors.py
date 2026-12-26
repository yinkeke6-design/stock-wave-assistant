import requests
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


def test_fetch_page_retries_504_and_normalizes_total_pages(monkeypatch):
    class FakeResponse:
        def __init__(self,status,payload=None):
            self.status_code=status
            self._payload=payload or {}
        def raise_for_status(self):
            if self.status_code>=400:
                raise requests.HTTPError(f"HTTP {self.status_code}",response=self)
        def json(self):
            return self._payload
    class FakeSession:
        def __init__(self):
            self.calls=0
            self.data=None
        def post(self,*args,**kwargs):
            self.calls+=1
            self.data=kwargs.get("data")
            if self.calls==1:
                return FakeResponse(504)
            return FakeResponse(200,{"announcements":[],"totalRecordNum":"60","totalpages":"2"})
    session=FakeSession()
    monkeypatch.setattr(probe.time,"sleep",lambda _:None)
    result=probe.fetch_page(session,"920305","org-1",1,"停牌")
    assert session.calls==2
    assert session.data["searchkey"]=="停牌"
    assert result["totalRecord"]=="60"
    assert result["totalPages"]=="2"

def test_ipo_anchor_search_excludes_current_issuer_risk_warnings(tmp_path):
    candidate=tmp_path/"candidates.jsonl"
    rows=[
        {"code":"920023","announcement_title":"关于公司股票可能被实施重大违法强制退市的风险提示公告"},
        {"code":"920680","announcement_title":"关于公司股票终止上市暨摘牌的公告"},
        {"code":"920681","announcement_title":"关于公司股票可能因股价低于面值被终止上市的风险提示公告"},
    ]
    candidate.write_text("".join(json.dumps(row,ensure_ascii=False)+"\\n" for row in rows),encoding="utf-8")
    assert probe.final_delisting_codes(candidate)==["920680"]
