import json
from scripts.collect_security_lifecycle_control_events_cninfo import collect

def test_collects_lifecycle_domains(tmp_path,monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    monkeypatch.setattr(mod,'query',lambda keyword,market,start,end,page,page_size:{'announcements':[{'announcementId':keyword+market,'adjunctUrl':'x.pdf','secCode':'600000','announcementTitle':keyword,'announcementTime':'2026-12-01'}],'totalpages':1})
    monkeypatch.setattr(mod,'request',lambda url,**kw:b'%PDF-1.4 test')
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    rows=[json.loads(x) for x in (tmp_path/'security_lifecycle_control_candidates.jsonl').read_text().splitlines()]
    assert len(rows)==sum(len(v) for v in mod.DOMAINS.values())
    assert set(x['dataset_id'] for x in rows)==set(mod.DOMAINS)
    assert all(x['first_public_at'] is None for x in rows)
    assert r['strict_pit_ready'] is False

def test_empty_search_is_unverified(tmp_path,monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    monkeypatch.setattr(mod,'query',lambda *a,**k:{'announcements':[],'totalpages':0})
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(t['status']=='empty_unverified' for t in r['tasks'])

def test_invalid_market_rejected(tmp_path):
    try: collect('2026-12-01','2026-12-02',tmp_path,markets=('xx',))
    except ValueError: pass
    else: assert False

def test_cninfo_null_announcements_zero_total_are_empty_unverified(tmp_path,monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    monkeypatch.setattr(mod,'request',lambda *a,**k:b'{"announcements":null,"totalRecordNum":0,"totalpages":0}')
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(t['status']=='empty_unverified' for t in r['tasks'])
    assert r['strict_pit_ready'] is False
