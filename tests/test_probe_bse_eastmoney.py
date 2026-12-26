from scripts import probe_bse_eastmoney as probe

def payload(rows, total):
    return {"data": {"total": total, "diff": rows}}

def rows(start, count):
    return [{"f12": f"{830000+i:06d}", "f14": f"证券{i}", "f26": "20200101"}
            for i in range(start, start+count)]

def test_universe_falls_back_to_smaller_pages_after_transient_page_error(monkeypatch):
    calls=[]
    def fake_get_json(_urls, params, attempts=8):
        page=int(params["pn"]); size=int(params["pz"])
        calls.append((size,page,attempts))
        if size == 100 and page == 2:
            raise RuntimeError("HTTP Error 502: Bad Gateway")
        start=(page-1)*size
        count=min(size,150-start)
        return payload(rows(start,count),150)
    monkeypatch.setattr(probe,"get_json",fake_get_json)
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    securities, report=probe.fetch_universe()
    assert report["list_complete"] is True
    assert report["page_size"] == 50
    assert len(securities) == 150
    assert report["pagination_attempts"][0]["list_complete"] is False
    assert report["pagination_attempts"][1]["list_complete"] is True
    assert (100,2,10) in calls
    assert (50,2,10) in calls

def test_universe_does_not_claim_complete_if_both_page_sizes_fail(monkeypatch):
    def fake_get_json(_urls, params, attempts=8):
        if params["pn"] != "1":
            raise RuntimeError("HTTP Error 502: Bad Gateway")
        size=int(params["pz"])
        return payload(rows(0,min(size,150)),150)
    monkeypatch.setattr(probe,"get_json",fake_get_json)
    monkeypatch.setattr(probe.time,"sleep",lambda _seconds:None)
    _securities, report=probe.fetch_universe()
    assert report["list_complete"] is False
    assert len(report["pagination_attempts"]) == 2


def test_bse_daily_history_starts_on_exchange_opening_date():
    # Beijing Stock Exchange began trading on 2021-11-15.
    assert probe.BSE_DAILY_HISTORY_START_DATE == "20211115"
