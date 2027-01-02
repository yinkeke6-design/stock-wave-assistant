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
    raw_pages=[json.loads(line) for line in (tmp_path/'cninfo_raw_pages.jsonl').read_text().splitlines()]
    assert len(raw_pages)==sum(len(v) for v in mod.DOMAINS.values())
    assert all('payload' in page and page['source']=='CNINFO' for page in raw_pages)
    assert r['strict_pit_ready'] is False
    assert (tmp_path / 'manifest.json').read_text(encoding='utf-8').endswith('\n')

def test_empty_search_is_unverified(tmp_path,monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    monkeypatch.setattr(mod,'query',lambda *a,**k:{'announcements':[],'totalpages':0})
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(t['status']=='empty_unverified' for t in r['tasks'])

def test_invalid_market_rejected(tmp_path):
    try: collect('2026-12-01','2026-12-02',tmp_path,markets=('xx',))
    except ValueError: pass
    else: assert False

def test_cninfo_null_announcements_zero_total_are_empty_unverified(monkeypatch):
 import scripts.collect_security_lifecycle_control_events_cninfo as mod
 monkeypatch.setattr(mod,'request',lambda *a,**k:b'{"announcements":null,"totalRecordNum":0,"totalpages":0}')
 payload=mod.query('测试','sh','2026-12-01','2026-12-02',1,20)
 assert payload['announcements']==[]


def test_page_windows_resume_until_all_pages_collected(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    calls = []
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append((keyword, market, page))
        return {
            'announcements': [{
                'announcementId': f'{keyword}-{market}-p{page}',
                'adjunctUrl': 'x.pdf',
                'secCode': '600000',
                'announcementTitle': f'{keyword} page {page}',
                'announcementTime': '2026-12-01'
            }],
            'totalpages': 3
        }
    monkeypatch.setattr(mod, 'query', fake_query)
    monkeypatch.setattr(mod, 'request', lambda url, **kw: b'%PDF-1.4 test')

    first = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',), max_pages=1)
    assert all(t['status'] == 'partial_pages_pending' for t in first['tasks'])
    assert all(t['completed_pages'] == [1] for t in first['tasks'])

    second = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',), max_pages=1)
    assert all(t['status'] == 'partial_pages_pending' for t in second['tasks'])
    assert all(t['completed_pages'] == [1, 2] for t in second['tasks'])

    third = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',), max_pages=1)
    assert all(t['status'] == 'candidate_rows_acquired' for t in third['tasks'])
    assert all(t['completed_pages'] == [1, 2, 3] for t in third['tasks'])
    rows = [json.loads(x) for x in (tmp_path / 'security_lifecycle_control_candidates.jsonl').read_text().splitlines()]
    assert len(rows) == 3 * sum(len(v) for v in mod.DOMAINS.values())
    assert len({(x['dataset_id'], x['announcement_id']) for x in rows}) == len(rows)

def test_cninfo_market_routes_use_market_specific_column(monkeypatch):
    from urllib.parse import parse_qs
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    expected = {'sz': 'szse', 'sh': 'sse', 'bj': 'bjse'}
    for market, column in expected.items():
        captured = {}
        def fake_request(url, data=None, **kwargs):
            captured.update(parse_qs(data.decode('utf-8'), keep_blank_values=True))
            return b'{"announcements":null,"totalRecordNum":0,"totalpages":0}'
        monkeypatch.setattr(mod, 'request', fake_request)
        result = mod.query('测试', market, '2026-12-01', '2026-12-02', 1, 20)
        assert result['announcements'] == []
        assert captured['column'] == [column]
        assert captured['plate'] == ['']


def test_page_checkpoint_survives_mid_task_failure_and_resumes(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    calls = {}
    failed = {"done": False}
    def fake_query(keyword, market, start, end, page, page_size):
        key = (keyword, market, page)
        calls[key] = calls.get(key, 0) + 1
        if page == 2 and not failed["done"]:
            failed["done"] = True
            raise RuntimeError("simulated interruption after durable page 1 checkpoint")
        return {"announcements": [{
            "announcementId": f"{keyword}-{market}-p{page}", "adjunctUrl": "x.pdf",
            "secCode": "600000", "announcementTitle": f"{keyword} {page}",
            "announcementTime": "2026-12-01"
        }], "totalpages": 2}
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request", lambda url, **kw: b"%PDF-1.4 test")
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), max_pages=5, page_size=1)
    keyword = mod.DOMAINS[next(iter(mod.DOMAINS))][0]
    interrupted = next(t for t in first["tasks"] if t["keyword"] == keyword)
    assert interrupted["status"] == "failed"
    assert interrupted["completed_pages"] == [1]
    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), max_pages=5, page_size=1)
    rows = [json.loads(line) for line in (tmp_path / "security_lifecycle_control_candidates.jsonl").read_text().splitlines()]
    assert all(t["status"] == "candidate_rows_acquired" for t in second["tasks"])
    assert len({(r["dataset_id"], r["announcement_id"]) for r in rows}) == len(rows)
    assert calls[(keyword, "sh", 1)] == 2  # page 1 is only re-read for total-page metadata
    assert calls[(keyword, "sh", 2)] == 2  # failed page is retried; completed page is not downloaded twice


def test_pdf_failure_does_not_mark_lifecycle_page_complete(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    failed = {'once': False}
    def fake_query(keyword, market, start, end, page, page_size):
        return {'announcements': [{'announcementId': keyword + market, 'adjunctUrl': 'x.pdf', 'secCode': '600000', 'announcementTitle': keyword}] if page == 1 else [], 'totalpages': 1}
    def fake_request(url, **kwargs):
        if not failed['once']:
            failed['once'] = True
            raise RuntimeError('temporary PDF failure')
        return b'%PDF-1.4 recovered'
    monkeypatch.setattr(mod, 'query', fake_query)
    monkeypatch.setattr(mod, 'request', fake_request)
    first = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',))
    key = mod.DOMAINS[next(iter(mod.DOMAINS))][0]
    broken = next(x for x in first['tasks'] if x['keyword'] == key)
    assert broken['status'] == 'partial_pages_pending'
    assert broken['completed_pages'] == []
    second = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',))
    rows = [json.loads(x) for x in (tmp_path / 'security_lifecycle_control_candidates.jsonl').read_text().splitlines()]
    assert len(rows) == sum(len(v) for v in mod.DOMAINS.values())
    assert all(x['status'] == 'candidate_rows_acquired' for x in second['tasks'])
    assert second['coverage_complete'] is False


def test_short_page_does_not_override_reported_total_pages(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    def fake_query(keyword, market, start, end, page, page_size):
        rows = [] if page > 2 else [{'announcementId': f'{keyword}-{page}', 'adjunctUrl': 'x.pdf', 'secCode': '600000', 'announcementTitle': keyword}]
        return {'announcements': rows, 'totalpages': 2}
    monkeypatch.setattr(mod, 'query', fake_query)
    monkeypatch.setattr(mod, 'request', lambda url, **kw: b'%PDF-1.4 test')
    result = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',), max_pages=5, page_size=20)
    assert all(x['status'] == 'candidate_rows_acquired' for x in result['tasks'])
    assert all(x['completed_pages'] == [1, 2] for x in result['tasks'])
    assert result['coverage_complete'] is False


def test_resume_checkpoint_is_invalidated_when_page_size_changes(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    calls=[]
    def fake_query(keyword,market,start,end,page,page_size):
        calls.append((keyword,page,page_size))
        return {"announcements":[{"announcementId":keyword+market,"adjunctUrl":"x.pdf",
            "secCode":"600000","announcementTitle":keyword,"announcementTime":"2026-12-01 10:30:00"}],
            "totalpages":1}
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request",lambda *a,**k:b"%PDF-1.4 test")
    mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),page_size=20)
    first_count=len(calls)
    mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),page_size=40)
    assert first_count == sum(len(v) for v in mod.DOMAINS.values())
    assert len(calls) == first_count * 2
    assert all(page == 1 for _,page,_ in calls)


def test_completed_task_requeries_when_lifecycle_jsonl_row_is_missing(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    calls=[]
    def fake_query(keyword,market,start,end,page,page_size):
        calls.append((keyword,page))
        return {"announcements":[{"announcementId":keyword+"-sh","adjunctUrl":"x.pdf","secCode":"600000","announcementTitle":keyword}],"totalpages":1}
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request",lambda *a,**k:b"%PDF-1.4 test")
    first=mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),max_pages=2)
    data=tmp_path/"security_lifecycle_control_candidates.jsonl"
    rows=[json.loads(x) for x in data.read_text().splitlines()]
    target=first["tasks"][0]
    data.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows
                            if not (row["dataset_id"]==target["dataset_id"] and row["announcement_id"]==target["keyword"]+"-sh")),encoding="utf-8")
    before=len(calls)
    second=mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),max_pages=2)
    restored=[json.loads(x) for x in data.read_text().splitlines()]
    assert len(calls)==before+1
    assert any(row["dataset_id"]==target["dataset_id"] and row["announcement_id"]==target["keyword"]+"-sh" for row in restored)
    assert len({(row["dataset_id"],row["announcement_id"]) for row in restored})==len(restored)
    assert all((tmp_path/row["pdf_path"]).is_file() for row in restored)
    assert all(task["status"]=="candidate_rows_acquired" for task in second["tasks"])


def test_contract_packages_include_hash_verified_coverage_evidence(tmp_path, monkeypatch):
    import hashlib, json
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    monkeypatch.setenv("GITHUB_RUN_ID","987654322")
    monkeypatch.setenv("COLLECTOR_UNIT_TESTS_PASSED","1")
    def fake_query(keyword,market,start,end,page,page_size):
        checkpoint=json.loads((tmp_path/"source"/"checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint["in_progress_task"]["task_id"]
        assert checkpoint["updated_at"]
        return {
            "announcements":[{"announcementId":keyword+"-sh","adjunctUrl":"x.pdf",
                              "secCode":"600000","secName":"浦发银行",
                              "announcementTitle":keyword,"announcementTime":"2026-12-01 10:30:00"}],
            "totalpages":1
        }
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request",lambda *a,**k:b"%PDF-1.4 test")
    package_root=tmp_path/"contract"
    mod.collect("2026-12-01","2026-12-02",tmp_path/"source",markets=("sh",),
                page_size=20,max_pages=1,contract_artifact_root=package_root)
    final_checkpoint=json.loads((tmp_path/"source"/"checkpoint.json").read_text(encoding="utf-8"))
    assert final_checkpoint["in_progress_task"] is None
    assert final_checkpoint["attempted_task_ids"]
    for domain in mod.DOMAINS:
        root=package_root/domain
        manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
        ref=manifest["coverage"]["evidence"][0]
        evidence=root/ref["path"]
        assert ref["sha256"]==hashlib.sha256(evidence.read_bytes()).hexdigest()
        assert manifest["coverage"]["complete"] is False
        assert manifest["strict_pit_ready"] is True
        normalized_rows=[json.loads(line) for line in (root/"normalized.jsonl").read_text(encoding="utf-8").splitlines()]
        assert normalized_rows
        assert normalized_rows[0]["source_public_at"]=="2026-12-01T10:30:00+08:00"
        assert normalized_rows[0]["known_at"] and normalized_rows[0]["known_at_evidence"]
        public_ref=normalized_rows[0]["source_public_at_evidence"]
        public_file=root/public_ref["path"]
        assert public_ref["sha256"]==hashlib.sha256(public_file.read_bytes()).hexdigest()



def test_cninfo_exact_zero_result_is_verified_empty(tmp_path, monkeypatch):
    import json
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    payload = {"announcements": None, "totalRecord": 0, "totalpages": 0}
    monkeypatch.setattr(mod, "request", lambda *a, **k: json.dumps(payload).encode())
    result = mod.query("不存在的公告关键词", "sh", "2026-12-01", "2026-12-02", 1, 20)
    assert result["announcements"] == []
    assert result["_longxing_exact_zero_result"] is True


def test_unexpected_cninfo_null_payload_is_not_verified_empty(monkeypatch):
    import json
    import pytest
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    payload = {"announcements": None, "totalRecord": 3, "totalpages": 0}
    monkeypatch.setattr(mod, "request", lambda *a, **k: json.dumps(payload).encode())
    with pytest.raises(RuntimeError, match="unexpected CNINFO response"):
        mod.query("关键词", "sh", "2026-12-01", "2026-12-02", 1, 20)


def test_exact_zero_result_task_is_terminal_and_query_complete(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    def fake_query(keyword, market, start, end, page, page_size):
        return {"announcements": [], "totalRecord": 0, "totalpages": 0,
                "_longxing_exact_zero_result": True}
    monkeypatch.setattr(mod, "query", fake_query)
    result = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    assert all(task["status"] == "empty_verified" for task in result["tasks"])
    assert all(task["terminal_page_verified"] for task in result["tasks"])
    assert result["query_tasks_complete"] is True
    assert result["coverage_complete"] is False



def test_verified_empty_task_is_persisted_and_not_requeried(tmp_path, monkeypatch):
    import scripts.collect_security_lifecycle_control_events_cninfo as mod
    calls = []
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append((keyword, market, page))
        return {"announcements": [], "totalRecord": 0, "totalpages": 0,
                "_longxing_exact_zero_result": True}
    monkeypatch.setattr(mod, "query", fake_query)
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    first_count = len(calls)
    assert first_count == sum(len(v) for v in mod.DOMAINS.values())
    assert all(task["status"] == "empty_verified" for task in first["tasks"])
    raw_pages = [json.loads(line) for line in (tmp_path / "cninfo_raw_pages.jsonl").read_text().splitlines()]
    assert len(raw_pages) == first_count
    assert all(page["payload"]["_longxing_exact_zero_result"] is True for page in raw_pages)

    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    assert len(calls) == first_count
    assert all(task["status"] == "empty_verified" for task in second["tasks"])
