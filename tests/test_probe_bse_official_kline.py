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


def test_bse_kline_probe_resumes_completed_raw_payload_without_refetch(tmp_path):
    calls=[]
    report=probe.collect(["920680","920681"],tmp_path,
                         fetcher=lambda code,url:(calls.append(code) or fixture()),workers=2)
    assert report["coverage_complete"] is True
    assert set(calls)=={"920680","920681"}
    resumed=probe.collect(["920680","920681"],tmp_path,
                          fetcher=lambda code,url:(_ for _ in ()).throw(AssertionError("must resume")),workers=2)
    assert resumed["coverage_complete"] is True
    assert resumed["checkpoint"]["completed_codes"]==2


def test_bse_kline_probe_resumes_when_code_universe_expands(tmp_path):
    probe.collect(["920680"],tmp_path,fetcher=lambda code,url:fixture())
    calls=[]
    report=probe.collect(["920680","920681"],tmp_path,
                         fetcher=lambda code,url:(calls.append(code) or fixture()))
    assert calls==["920681"]
    assert report["coverage_complete"] is True
    assert report["checkpoint"]["completed_codes"]==2


def test_bse_kline_probe_rejects_code_universe_removal(tmp_path):
    probe.collect(["920680","920681"],tmp_path,fetcher=lambda code,url:fixture())
    try:
        probe.collect(["920680"],tmp_path,fetcher=lambda code,url:fixture())
    except ValueError as exc:
        assert "universe removed" in str(exc)
    else:
        raise AssertionError("removed codes must not reuse a stale universe checkpoint")


def test_bse_kline_resume_retries_if_raw_payload_hash_changes(tmp_path):
    calls=[]
    probe.collect(["920680"],tmp_path,fetcher=lambda code,url:(calls.append(code) or fixture()))
    raw=tmp_path/"raw"/"920680.json"
    raw.write_bytes(b'{"status":0,"data":[]}')
    report=probe.collect(["920680"],tmp_path,fetcher=lambda code,url:(calls.append(code) or fixture()))
    assert calls==["920680","920680"]
    assert report["coverage_complete"] is True


def test_bse_official_kline_retries_transient_403(monkeypatch):
    class Response:
        def __init__(self,status,content=b"ok"):
            self.status_code=status
            self.content=content
        def raise_for_status(self):
            if self.status_code>=400:
                import requests
                raise requests.HTTPError(f"HTTP {self.status_code}",response=self)
    class Session:
        def __init__(self):
            self.calls=[]
            self.headers={}
        def get(self,url,**kwargs):
            self.calls.append(url)
            if len(self.calls)<=2:
                return Response(403)
            return Response(200,fixture())
    session=Session()
    monkeypatch.setattr(probe.time,"sleep",lambda *_:None)
    raw=probe.fetch_code(session,"920680",attempts=3)
    assert raw==fixture()
    assert len(session.calls)==3
    assert all("getKLine/list/920680.do" in url for url in session.calls)
    assert all("company_time_sharing.html" not in url for url in session.calls)


def test_bse_official_kline_direct_api_success_skips_detail_page():
    class Response:
        status_code=200
        content=fixture()
        def raise_for_status(self):pass
    class Session:
        headers={}
        def __init__(self):self.urls=[]
        def get(self,url,**kwargs):
            self.urls.append(url)
            return Response()
    session=Session()
    assert probe.fetch_code(session,"920680")==fixture()
    assert len(session.urls)==1
    assert "getKLine/list/920680.do" in session.urls[0]
