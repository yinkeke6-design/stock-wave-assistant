import json
from scripts.collect_announcement_correction_restatement_history import collect

def test_collects_both_candidate_domains(tmp_path,monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setattr(mod,'query',lambda keyword,market,start,end,page,page_size:{'announcements':[{'announcementId':keyword+market,'adjunctUrl':'a.pdf','secCode':'600000','announcementTitle':keyword,'announcementTime':'2026-12-01'}] if page==1 else [],'totalpages':1})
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
    assert r['query_tasks_complete'] is True
    assert r['coverage_complete'] is False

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
        if page == 2 and not failed_once["value"]:
            failed_once["value"] = True
            raise RuntimeError("temporary CNINFO page-2 failure")
        if page == 1:
            return {"announcements": [{"announcementId": keyword + market, "adjunctUrl": "a.pdf",
                    "secCode": "600000", "announcementTitle": keyword, "announcementTime": "2026-12-01"}],
                    "totalpages": 1}
        return {"announcements": [], "totalpages": 0}

    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request", lambda url, **kw: b"%PDF-1.4 test")
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    assert sum(t["status"] == "failed" for t in first["tasks"]) == 1
    first_key = (next(iter(mod.SEARCHES.values()))[0], "sh")
    saved_tasks = [json.loads(line) for line in (tmp_path / "tasks.jsonl").read_text().splitlines()]
    first_task = [task for task in saved_tasks if (task["keyword"], task["market"]) == first_key][-1]
    assert first_task["next_page"] == 2
    first_calls = sum(calls.values())

    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    rows = [json.loads(x) for x in (tmp_path / "correction_restatement_candidates.jsonl").read_text().splitlines()]
    assert all(t["status"] == "candidate_rows_acquired" for t in second["tasks"])
    assert len(rows) == sum(len(v) for v in mod.SEARCHES.values())
    assert len({(x["dataset_id"], x["announcement_id"]) for x in rows}) == len(rows)
    assert sum(calls.values()) == first_calls + 1
    assert second["query_tasks_complete"] is True
    assert second["coverage_complete"] is False


def test_query_routes_each_market_to_its_exchange_column(monkeypatch):
    from urllib.parse import parse_qs
    import scripts.collect_announcement_correction_restatement_history as mod
    seen = []
    def fake_request(url, data=None, **kwargs):
        seen.append(parse_qs(data.decode("utf-8"), keep_blank_values=True))
        return b'{"announcements":[],"totalRecordNum":0,"totalpages":0}'
    monkeypatch.setattr(mod, "request", fake_request)
    for market in ("sz", "sh", "bj"):
        mod.query("更正公告", market, "2026-12-01", "2026-12-02", 1, 30)
    assert [item["column"][0] for item in seen] == ["szse", "sse", "bjse"]
    assert all(item["plate"] == [""] for item in seen)


def test_short_page_does_not_end_pagination_before_empty_page(tmp_path, monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    calls = []
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append(page)
        if page == 1:
            return {"announcements": [{"announcementId": keyword + market, "adjunctUrl": "a.pdf",
                    "secCode": "600000", "announcementTitle": keyword}], "totalpages": 1}
        return {"announcements": [], "totalpages": 1}
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request", lambda url, **kw: b"%PDF-1.4 test")
    result = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), page_size=30)
    assert calls.count(2) == len(calls) // 2
    assert all(task["terminal_empty_page_seen"] for task in result["tasks"])


def test_pdf_text_and_unlinked_version_provenance_are_preserved(tmp_path, monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setattr(mod, 'query', lambda keyword,market,start,end,page,page_size: {'announcements':[{'announcementId':keyword+market,'adjunctUrl':'a.pdf','secCode':'600000','secName':'浦发银行','announcementTitle':keyword,'announcementTime':'2026-12-01'}] if page==1 else [],'totalpages':1})
    monkeypatch.setattr(mod, 'request', lambda url,**kw:b'%PDF-1.4 test')
    monkeypatch.setattr(mod, 'extract_pdf_text', lambda body:{'text':'[PAGE 1] 更正内容原文','pages':1,'status':'extracted'})
    result=mod.collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    rows=[json.loads(line) for line in (tmp_path/'correction_restatement_candidates.jsonl').read_text().splitlines()]
    assert len(rows)==sum(len(v) for v in mod.SEARCHES.values())
    for row in rows:
        assert row['text_extraction_status']=='extracted'
        assert row['text_pages']==1
        assert (tmp_path/row['text_path']).read_text()=='[PAGE 1] 更正内容原文'
        assert row['version_link_status']=='unlinked_candidate'
        assert row['corrects_announcement_id'] is None
        assert row['supersedes_announcement_id'] is None
        assert row['version_relation_evidence']==[]
        assert row['first_public_at'] is None
        assert row['source_public_at'] == 'UNKNOWN'
        assert row['known_at'] and __import__('datetime').datetime.fromisoformat(row['known_at']).tzinfo is not None
    assert result['strict_pit_ready'] is False


def test_pdf_extraction_reports_no_text_and_failure_without_fabricating_text(monkeypatch):
    import sys
    from types import SimpleNamespace
    import scripts.collect_announcement_correction_restatement_history as mod
    class EmptyPage:
        def extract_text(self): return ''
    class EmptyReader:
        def __init__(self,*args,**kwargs): self.pages=[EmptyPage()]
    monkeypatch.setitem(sys.modules,'pypdf',SimpleNamespace(PdfReader=EmptyReader))
    assert mod.extract_pdf_text(b'%PDF-test')['status']=='no_text'
    class BrokenReader:
        def __init__(self,*args,**kwargs): raise RuntimeError('broken pdf')
    monkeypatch.setitem(sys.modules,'pypdf',SimpleNamespace(PdfReader=BrokenReader))
    result=mod.extract_pdf_text(b'%PDF-test')
    assert result['status']=='failed' and result['text']==''


def test_resume_checkpoint_is_invalidated_when_page_size_changes(tmp_path, monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    calls=[]
    def fake_query(keyword,market,start,end,page,page_size):
        calls.append((keyword,page,page_size))
        rows = [{"announcementId":keyword+market,"adjunctUrl":"a.pdf",
            "secCode":"600000","announcementTitle":keyword,"announcementTime":"2026-12-01"}] if page == 1 else []
        return {"announcements":rows,"totalpages":1}
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request",lambda *a,**k:b"%PDF-1.4 test")
    monkeypatch.setattr(mod,"extract_pdf_text",lambda body:{"text":"[PAGE 1] correction","pages":1,"status":"extracted"})
    mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),page_size=30)
    first_count=len(calls)
    mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),page_size=40)
    assert first_count == 2 * sum(len(v) for v in mod.SEARCHES.values())
    assert len(calls) == first_count * 2
    task_count = sum(len(v) for v in mod.SEARCHES.values())
    assert all(page in (1, 2) for _,page,_ in calls)
    assert sum(page == 1 for _,page,_ in calls) == task_count * 2
    assert sum(page == 2 for _,page,_ in calls) == task_count * 2


def test_completed_task_requeries_when_jsonl_row_is_missing(tmp_path, monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    calls=[]
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append((keyword, page))
        rows=[{"announcementId":keyword+market,"adjunctUrl":"a.pdf","secCode":"600000","announcementTitle":keyword}] if page==1 else []
        return {"announcements":rows,"totalpages":1}
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request",lambda *a,**k:b"%PDF-1.4 test")
    monkeypatch.setattr(mod,"extract_pdf_text",lambda body:{"text":"[PAGE 1] corrected","pages":1,"status":"extracted"})
    first=mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",))
    data=tmp_path/"correction_restatement_candidates.jsonl"
    rows=[json.loads(x) for x in data.read_text().splitlines()]
    target=first["tasks"][0]
    data.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows
                            if not (row["dataset_id"]==target["dataset_id"] and row["announcement_id"]==target["keyword"]+"sh")),encoding="utf-8")
    before=len(calls)
    second=mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",))
    restored=[json.loads(x) for x in data.read_text().splitlines()]
    assert len(calls)==before+2
    assert any(row["dataset_id"]==target["dataset_id"] and row["announcement_id"]==target["keyword"]+"sh" for row in restored)
    assert len({(row["dataset_id"],row["announcement_id"]) for row in restored})==len(restored)
    assert all((tmp_path/row["pdf_path"]).is_file() for row in restored)
    assert all((tmp_path/row["text_path"]).is_file() for row in restored if row["text_path"])
    assert all(task["status"]=="candidate_rows_acquired" for task in second["tasks"])


def test_repair_rewrite_keeps_jsonl_records_separated(tmp_path):
    import hashlib
    from scripts.collect_announcement_correction_restatement_history import _load_verified_output
    root = tmp_path
    data = root / 'rows.jsonl'
    rows = [
        {'dataset_id': 'd', 'announcement_id': '1', 'pdf_path': 'missing.pdf', 'sha256': 'bad'},
        {'dataset_id': 'd', 'announcement_id': '2', 'pdf_path': 'ok.pdf', 'sha256': hashlib.sha256(b'%PDF-ok').hexdigest()},
    ]
    (root / 'ok.pdf').write_bytes(b'%PDF-ok')
    data.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
    seen = _load_verified_output(root, data)
    lines = data.read_text(encoding='utf-8').splitlines()
    assert seen == {('d', '2')}
    assert len(lines) == 1
    assert json.loads(lines[0])['announcement_id'] == '2'


def test_contract_artifacts_are_isolated_and_fail_closed(tmp_path, monkeypatch):
    import hashlib
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setenv("GITHUB_RUN_ID", "987654321")
    monkeypatch.setenv("COLLECTOR_UNIT_TESTS_PASSED", "1")

    def fake_query(keyword, market, start, end, page, page_size):
        checkpoint=json.loads((tmp_path/"smoke"/"checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint["in_progress_task"]["task_id"]
        assert checkpoint["updated_at"]
        return {"announcements": [{
            "announcementId": keyword + market,
            "adjunctUrl": "sample.pdf",
            "secCode": "600000",
            "secName": "浦发银行",
            "announcementTitle": keyword,
            "announcementTime": 1798019169000,
        }], "totalpages": 1}

    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request", lambda url, **kwargs: b"%PDF-1.4 test")
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {
        "text": "[PAGE 1] candidate text", "pages": 1, "status": "extracted"
    })
    contract_root = tmp_path / "collectors"
    mod.collect("2026-12-01", "2026-12-02", tmp_path / "smoke",
                markets=("sh",), page_size=1, max_pages=1,
                contract_artifact_root=contract_root)
    final_checkpoint=json.loads((tmp_path/"smoke"/"checkpoint.json").read_text(encoding="utf-8"))
    assert final_checkpoint["in_progress_task"] is None
    assert final_checkpoint["completed_pages"]

    for dataset_id in (
        "announcement_correction_version_history",
        "financial_statement_restatement_versions",
    ):
        package = contract_root / dataset_id
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        raw = [json.loads(line) for line in (package / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
        normalized = [json.loads(line) for line in (package / "normalized.jsonl").read_text(encoding="utf-8").splitlines()]
        assert manifest["contract_version"] == "v2"
        assert manifest["strict_pit_ready"] is False
        assert manifest["coverage"]["complete"] is False
        assert manifest["collector_entrypoint"]["sha256"] == hashlib.sha256(
            (package / "collector.py").read_bytes()
        ).hexdigest()
        assert manifest["files"]["raw"]["sha256"] == hashlib.sha256(
            (package / "raw.jsonl").read_bytes()
        ).hexdigest()
        assert manifest["files"]["normalized"]["sha256"] == hashlib.sha256(
            (package / "normalized.jsonl").read_bytes()
        ).hexdigest()
        assert raw and normalized
        assert all(row["source_record_id"].startswith(dataset_id + ":") for row in raw + normalized)
        assert all(row["source_public_at"] == "UNKNOWN" for row in normalized)
        assert all(row["first_public_at"] is None for row in normalized)
        assert all(row["known_at"] and row.get("known_at_evidence") for row in normalized)
        assert all(not row.get("source_public_at_evidence") for row in normalized)
        for row in normalized:
            for field in ("known_at_evidence",):
                ref=row[field]
                evidence=package/ref["path"]
                assert evidence.is_file()
                assert ref["sha256"]==hashlib.sha256(evidence.read_bytes()).hexdigest()
        assert all(raw_row["announcementTime_normalized"]=="2026-12-23T09:46:09+00:00" for raw_row in raw)
        assert manifest["tests"]["unit_tests_passed"] is True
        assert manifest["tests"]["live_api_passed"] is True


def test_cninfo_announcement_time_is_preserved_but_not_promoted_to_first_public(tmp_path, monkeypatch):
    import scripts.collect_announcement_correction_restatement_history as mod
    monkeypatch.setattr(
        mod, "query",
        lambda keyword, market, start, end, page, page_size: {
            "announcements": [{
                "announcementId": keyword + market,
                "adjunctUrl": "a.pdf",
                "secCode": "600000",
                "announcementTitle": keyword,
                "announcementTimeStr": "2026-12-01 18:30:00",
            }] if page == 1 else [],
            "totalpages": 1,
        },
    )
    monkeypatch.setattr(mod, "request", lambda url, **kw: b"%PDF-1.4 test")
    result = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    rows = [json.loads(line) for line in (tmp_path / "correction_restatement_candidates.jsonl").read_text().splitlines()]
    assert rows
    for row in rows:
        assert row["source_published_at_raw"] == "2026-12-01 18:30:00"
        assert row["source_public_at"] == "UNKNOWN"
        assert row["first_public_at"] is None
    assert result["strict_pit_ready"] is False
