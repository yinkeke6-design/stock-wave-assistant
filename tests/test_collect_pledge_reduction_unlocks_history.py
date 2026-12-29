import json
from scripts.collect_pledge_reduction_unlocks_history import collect

def test_unlock_feed_runs_first_and_rows_survive_later_failures(tmp_path):
    def pledges():
        raise TimeoutError('provider timeout')
    def reductions(symbol):
        raise TimeoutError('provider timeout')
    def unlocks(start_date,end_date):
        return [{'股票代码':'600000','解禁时间':'2024-02-01'}]
    p={'pledges':(pledges,{}),'reductions':(reductions,{'symbol':'股东减持'}),'unlocks':(unlocks,{'start_date':'20240101','end_date':'20241231'})}
    r=collect('20240101','20241231',tmp_path,providers=p,retries=1,timeout_seconds=1)
    rows=[json.loads(x) for x in (tmp_path/'pledge_reduction_unlocks.jsonl').read_text().splitlines()]
    assert [t['feed'] for t in r['tasks']]==['unlocks','pledges','reductions']
    assert r['counts']=={'rows':1,'empty_unverified':0,'failed':2,'partial_pages_pending':0}
    assert rows[0]['feed']=='unlocks'
    assert r['strict_pit_ready'] is False
    manifest=json.loads((tmp_path/'manifest.json').read_text())
    assert manifest['tasks'][0]['feed']=='unlocks'

def test_empty_is_unverified(tmp_path):
    p={'pledges':(lambda **kw:[],{}),'reductions':(lambda **kw:[],{}),'unlocks':(lambda **kw:[],{})}
    r=collect('20240101','20241231',tmp_path,providers=p)
    assert r['counts']['empty_unverified']==3

def test_invalid_range_rejected(tmp_path):
    try: collect('20250101','20240101',tmp_path,providers={})
    except ValueError as e: assert 'exceed' in str(e)
    else: assert False


def test_hung_provider_is_killed_and_later_feed_is_collected(tmp_path):
    import time
    def hangs():
        time.sleep(5)
        return [{'late':'must not be used'}]
    def unlocks(start_date,end_date):
        return [{'股票代码':'000001','解禁时间':'2024-03-01'}]
    p={'pledges':(hangs,{}),'unlocks':(unlocks,{'start_date':'20240101','end_date':'20241231'})}
    started=time.monotonic()
    r=collect('20240101','20241231',tmp_path,providers=p,retries=1,timeout_seconds=1)
    elapsed=time.monotonic()-started
    rows=[json.loads(x) for x in (tmp_path/'pledge_reduction_unlocks.jsonl').read_text().splitlines()]
    assert elapsed < 4
    assert r['counts']=={'rows':1,'empty_unverified':0,'failed':1,'partial_pages_pending':0}
    assert rows[0]['feed']=='unlocks'
    assert r['tasks'][1]['status']=='failed'
    assert 'hard limit' in r['tasks'][1]['error']


def test_eastmoney_pages_are_checkpointed_and_resume(tmp_path, monkeypatch):
    from scripts import collect_pledge_reduction_unlocks_history as mod
    class Response:
        def __init__(self, page):
            self.page=page
        def raise_for_status(self): pass
        def json(self):
            return {"result":{"pages":3,"data":[{"page":self.page,"id":self.page}]}}
    calls=[]
    def fake_get(url,params,timeout,headers):
        page=int(params["pageNumber"]); calls.append(page)
        if page==2 and calls.count(2)==1:
            raise TimeoutError("temporary page timeout")
        return Response(page)
    import requests
    monkeypatch.setattr(requests,"get",fake_get)
    rows,detail=mod.collect_eastmoney_pages("reductions",tmp_path,retries=1,timeout=(1,1))
    assert [x["id"] for x in rows]==[1]
    assert detail["failed_pages"][0]["page_number"]==2
    rows,detail=mod.collect_eastmoney_pages("reductions",tmp_path,retries=2,timeout=(1,1))
    assert [x["id"] for x in rows]==[1,2,3]
    assert detail["failed_pages"]==[]
    assert calls.count(1)==2
    assert calls.count(2)==2
    assert calls.count(3)==1


def test_saved_pages_survive_page_count_refresh_failure(tmp_path, monkeypatch):
    from scripts import collect_pledge_reduction_unlocks_history as mod
    import hashlib
    base = {"sortColumns":"NOTICE_DATE","sortTypes":"-1","pageSize":"500",
            "reportName":"RPTA_APP_ACCUMDETAILS","columns":"ALL","quoteColumns":"",
            "source":"WEB","client":"WEB"}
    fingerprint = hashlib.sha256(json.dumps(
        {"feed":"pledges","url":"https://datacenter-web.eastmoney.com/api/data/v1/get","params":base},
        ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()[:16]
    checkpoint = tmp_path / f"pledges.pages.{fingerprint}.jsonl"
    checkpoint.write_text(json.dumps({"page_number": 1, "query_fingerprint": fingerprint,
                                      "rows": [{"id": "saved-page-1"}]}) + "\n")
    import requests
    def always_fail(*args, **kwargs):
        raise TimeoutError("page-count metadata endpoint unavailable")
    monkeypatch.setattr(requests, "get", always_fail)
    rows, detail = mod.collect_eastmoney_pages("pledges", tmp_path, retries=1, timeout=(1, 1))
    assert rows == [{"id": "saved-page-1"}]
    assert detail["completed_pages"] == [1]
    assert detail["failed_pages"][0]["page_number"] == 1
    assert "page-count refresh failed" in detail["failed_pages"][0]["error"]


def test_eastmoney_page_window_is_bounded_and_reports_pending_pages(tmp_path, monkeypatch):
    from scripts import collect_pledge_reduction_unlocks_history as mod
    class Response:
        def __init__(self, page):
            self.page=page
        def raise_for_status(self): pass
        def json(self):
            return {"result":{"pages":4,"data":[{"id":self.page}]}}
    calls=[]
    import requests
    monkeypatch.setattr(requests,"get",lambda url,params,timeout,headers:(calls.append(int(params["pageNumber"])) or Response(int(params["pageNumber"]))))
    rows,detail=mod.collect_eastmoney_pages("pledges",tmp_path,retries=1,timeout=(1,1),max_pages_per_run=1)
    assert [x["id"] for x in rows]==[1,2]
    assert detail["pending_pages"]==[3,4]
    assert detail["coverage_complete"] is False
    rows,detail=mod.collect_eastmoney_pages("pledges",tmp_path,retries=1,timeout=(1,1),max_pages_per_run=1)
    assert [x["id"] for x in rows]==[1,2,3]
    assert detail["pending_pages"]==[4]
    assert calls.count(1)==2 and calls.count(2)==1 and calls.count(3)==1


def test_collect_appends_and_deduplicates_provider_rows_between_runs(tmp_path):
    def unlocks(start_date,end_date):
        return [{"股票代码":"600000","解禁时间":"2024-02-01","公告编号":"A1"}]
    providers={"unlocks":(unlocks,{"start_date":"20240101","end_date":"20241231"})}
    first=collect("20240101","20241231",tmp_path,providers=providers)
    second=collect("20240101","20241231",tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/"pledge_reduction_unlocks.jsonl").read_text().splitlines()]
    assert first["counts"]["rows"]==1
    assert second["counts"]["rows"]==0
    assert len(rows)==1

def test_query_fingerprint_prevents_cross_page_size_resume(tmp_path, monkeypatch):
    from scripts import collect_pledge_reduction_unlocks_history as mod
    class Response:
        def __init__(self, page):
            self.page=page
        def raise_for_status(self): pass
        def json(self):
            return {"result":{"pages":2,"data":[{"page":self.page,"id":f"size-{self.page}"}]}}
    calls=[]
    import requests
    monkeypatch.setattr(requests,"get",lambda url,params,timeout,headers:(calls.append((params["pageSize"],int(params["pageNumber"]))) or Response(int(params["pageNumber"]))))
    first,_=mod.collect_eastmoney_pages("pledges",tmp_path,retries=1,timeout=(1,1),page_size=500,max_pages_per_run=1)
    second,detail=mod.collect_eastmoney_pages("pledges",tmp_path,retries=1,timeout=(1,1),page_size=200,max_pages_per_run=1)
    assert [x["id"] for x in first]==["size-1","size-2"][:len(first)]
    assert [x["id"] for x in second]==["size-1","size-2"]
    assert detail["query_fingerprint"]
    assert (("500",1) in calls) and (("200",1) in calls)


def test_page_checkpoint_is_fsynced(tmp_path, monkeypatch):
    from scripts import collect_pledge_reduction_unlocks_history as mod
    import requests
    calls=[]
    real_fsync=mod.os.fsync
    monkeypatch.setattr(mod.os,"fsync",lambda fd:(calls.append(fd),real_fsync(fd))[1])
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"result":{"pages":1,"data":[{"id":1}]}}
    monkeypatch.setattr(requests,"get",lambda *a,**k:Response())
    mod.collect_eastmoney_pages("pledges",tmp_path,retries=1,timeout=(1,1))
    assert calls, "page checkpoint must be fsync'd before it is treated as completed"



 
def test_aggregate_page_checkpoint_is_durable_and_pauseable(monkeypatch, tmp_path):
    import scripts.collect_pledge_reduction_unlocks_history as module

    checkpoint = tmp_path / "pledges.pages.test.jsonl"
    checkpoint.write_text(json.dumps({"page_number": 1, "rows": [{"代码": "600000"}]}) + "\\n", encoding="utf-8")
    monkeypatch.setenv("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0.25")
    pauses = []
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pauses.append(seconds))

    module._record_page_checkpoint(tmp_path, "pledges", checkpoint, [1])
    state = json.loads((tmp_path / "collector_state.json").read_text(encoding="utf-8"))
    assert state["completed_tasks"] == ["pledges:1"]
    assert state["feeds"]["pledges"]["checkpoint_sha256"]
    assert pauses == [0.25]
