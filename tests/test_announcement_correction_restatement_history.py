import json
from scripts.collect_announcement_correction_restatement_history import collect

def test_collects_both_candidate_domains(tmp_path,monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setattr(mod,'query',lambda keyword,market,start,end,page,page_size:{'announcements':[{'announcementId':keyword+market,'adjunctUrl':'a.pdf','secCode':'600000','announcementTitle':keyword,'announcementTime':'2026-12-01'}],'totalpages':1})
    monkeypatch.setattr(mod,'request',lambda url,**kw:b'%PDF-1.4 test')
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    rows=[json.loads(x) for x in (tmp_path/'correction_restatement_candidates.jsonl').read_text().splitlines()]
    assert len(rows)==sum(len(x) for x in mod.SEARCHES.values())
    assert set(x['dataset_id'] for x in rows)==set(mod.SEARCHES)
    assert r['strict_pit_ready'] is False

def test_empty_results_are_unverified(tmp_path,monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setattr(mod,'query',lambda *a,**k:{'announcements':[],'totalpages':0})
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(x['status']=='empty_unverified' for x in r['tasks'])

def test_invalid_market_rejected(tmp_path):
    try: collect('2026-12-01','2026-12-02',tmp_path,markets=('xx',))
    except ValueError: pass
    else: assert False

def test_cninfo_null_announcements_zero_total_are_empty_unverified(tmp_path,monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setattr(mod,'request',lambda *a,**k:b'{"announcements":null,"totalRecordNum":0,"totalpages":0}')
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(x['status']=='empty_unverified' for x in r['tasks'])
    assert r['strict_pit_ready'] is False


def test_failed_tasks_resume_without_recollecting_completed_tasks(tmp_path, monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    calls = {}
    failed_once = {"value": False}

    def fake_query(keyword, market, start, end, page, page_size):
        key = (keyword, market)
        calls[key] = calls.get(key, 0) + 1
        if not failed_once["value"]:
            failed_once["value"] = True
            raise RuntimeError("temporary CNINFO failure")
        return {"announcements": [{"announcementId": keyword + market, "adjunctUrl": "a.pdf",
                "secCode": "600000", "announcementTitle": keyword, "announcementTime": "2026-12-01"}],
                "totalpages": 1}

    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request", lambda url, **kw: b"%PDF-1.4 test")
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    assert sum(t["status"] == "failed" for t in first["tasks"]) == 1
    first_calls = sum(calls.values())

    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    rows = [json.loads(x) for x in (tmp_path / "correction_restatement_candidates.jsonl").read_text().splitlines()]
    assert all(t["status"] == "candidate_rows_acquired" for t in second["tasks"])
    assert len(rows) == sum(len(v) for v in mod.SEARCHES.values())
    assert len({(x["dataset_id"], x["announcement_id"]) for x in rows}) == len(rows)
    assert sum(calls.values()) == first_calls + 1
    assert second["coverage_complete"] is True
