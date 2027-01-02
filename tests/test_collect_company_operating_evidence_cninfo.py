import json
from scripts.collect_company_operating_evidence_cninfo import collect

def test_collects_and_classifies_candidate_pdfs(tmp_path,monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    def fake_query(keyword,market,start,end,page,page_size):
        return {'announcements':[{'announcementId':keyword+market,'adjunctUrl':'x.pdf','secCode':'600000','secName':'浦发银行','announcementTitle':keyword+'公告','announcementTime':'2026-12-01'}],'totalpages':1}
    monkeypatch.setattr(mod,'query',fake_query)
    monkeypatch.setattr(mod,'request_bytes',lambda url,**kw:b'%PDF-1.4 test')
    monkeypatch.setattr(mod,'extract_pdf_text',lambda body:{'text':'[PAGE 1] 客户订单与产能证据','pages':1,'status':'extracted'})
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',),page_size=30)
    rows=[json.loads(x) for x in (tmp_path/'company_operating_evidence.jsonl').read_text().splitlines()]
    assert len(rows)==sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())
    assert set(x['dataset_id'] for x in rows)==set(mod.DOMAIN_KEYWORDS)
    assert all(x['first_public_at'] is None and x['source_public_at'] == 'UNKNOWN' and x['known_at'] for x in rows)
    assert all(x['text_extraction_status']=='extracted' and x['text_path'] for x in rows)
    raw_pages=[json.loads(line) for line in (tmp_path/'cninfo_raw_pages.jsonl').read_text().splitlines()]
    assert len(raw_pages)==sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())
    assert all('payload' in page and page['source']=='CNINFO' for page in raw_pages)
    assert all((tmp_path/x['text_path']).exists() for x in rows)
    assert r['strict_pit_ready'] is False

def test_terminal_empty_search_is_verified(tmp_path,monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    monkeypatch.setattr(mod,'query',lambda *a,**k:{'announcements':[],'totalpages':0})
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(t['status']=='empty_verified' for t in r['tasks'])

def test_rejects_invalid_market(tmp_path):
    try: collect('2026-12-01','2026-12-02',tmp_path,markets=('xx',))
    except ValueError: pass
    else: assert False

def test_cninfo_null_announcements_zero_total_is_verified_empty(tmp_path,monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    monkeypatch.setattr(mod,'request_bytes',lambda *a,**k:b'{"announcements":null,"totalRecordNum":0,"totalpages":0}')
    r=collect('2026-12-01','2026-12-02',tmp_path,markets=('sh',))
    assert all(t['status']=='empty_verified' for t in r['tasks'])
    assert r['coverage_complete'] is False


def test_failed_tasks_resume_without_recollecting_completed_tasks(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    calls={}
    failed_once={"value":False}
    def fake_query(keyword,market,start,end,page,page_size):
        key=(keyword,market)
        calls[key]=calls.get(key,0)+1
        if not failed_once["value"]:
            failed_once["value"]=True
            raise RuntimeError("temporary CNINFO schema/network failure")
        return {"announcements":[{"announcementId":keyword+market,"adjunctUrl":"x.pdf",
            "secCode":"600000","secName":"浦发银行","announcementTitle":keyword+"公告",
            "announcementTime":"2026-12-01"}],"totalpages":1}
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request_bytes",lambda url,**kw:b"%PDF-1.4 test")
    monkeypatch.setattr(mod,"extract_pdf_text",lambda body:{"text":"订单证据","pages":1,"status":"extracted"})
    first=mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",))
    assert sum(t["status"]=="failed" for t in first["tasks"])==1
    first_success_calls=sum(v for v in calls.values())
    second=mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",))
    rows=[json.loads(x) for x in (tmp_path/"company_operating_evidence.jsonl").read_text().splitlines()]
    assert all(t["status"]=="candidate_rows_acquired" for t in second["tasks"])
    assert len(rows)==sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())
    assert len({(x["dataset_id"],x["announcement_id"]) for x in rows})==len(rows)
    # The 14 completed keyword-market tasks were skipped on the second run.
    assert sum(calls.values())==first_success_calls+1
    assert second["query_tasks_complete"] is True
    assert second["coverage_complete"] is False


def test_pdf_text_extraction_uses_real_page_separators(monkeypatch):
    import sys
    from types import SimpleNamespace
    import scripts.collect_company_operating_evidence_cninfo as mod

    class FakePage:
        def __init__(self, value): self.value = value
        def extract_text(self): return self.value

    class FakeReader:
        def __init__(self, stream, strict=False):
            self.pages = [FakePage("第一页文本"), FakePage("第二页文本")]

    monkeypatch.setitem(sys.modules, "pypdf", SimpleNamespace(PdfReader=FakeReader))
    result = mod.extract_pdf_text(b"%PDF-test")
    assert result["status"] == "extracted"
    assert result["text"] == "[PAGE 1]\n第一页文本\n[PAGE 2]\n第二页文本"

def test_cninfo_market_routes_use_market_specific_column(monkeypatch):
    from urllib.parse import parse_qs
    import scripts.collect_company_operating_evidence_cninfo as mod
    expected = {'sz': 'szse', 'sh': 'sse', 'bj': 'bjse'}
    for market, column in expected.items():
        captured = {}
        def fake_request(url, data=None, **kwargs):
            captured.update(parse_qs(data.decode('utf-8'), keep_blank_values=True))
            return b'{"announcements":null,"totalRecordNum":0,"totalpages":0}'
        monkeypatch.setattr(mod, 'request_bytes', fake_request)
        result = mod.query('测试', market, '2026-12-01', '2026-12-02', 1, 20)
        assert result['announcements'] == []
        assert captured['column'] == [column]
        assert captured['plate'] == ['']


def test_short_page_does_not_claim_end_of_history(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    calls = []
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append((keyword, market, page))
        return {'announcements': [{'announcementId': f'{keyword}-p{page}', 'adjunctUrl': 'x.pdf',
            'secCode': '600000', 'secName': '浦发银行', 'announcementTitle': keyword,
            'announcementTime': '2026-12-01'}], 'totalpages': 2}
    monkeypatch.setattr(mod, 'query', fake_query)
    monkeypatch.setattr(mod, 'request_bytes', lambda url, **kw: b'%PDF-1.4 test')
    monkeypatch.setattr(mod, 'extract_pdf_text', lambda body: {'text': '公告文本', 'pages': 1, 'status': 'extracted'})
    result = mod.collect('2026-12-01', '2026-12-02', tmp_path, markets=('sh',), page_size=2, max_pages=5)
    assert len(calls) == 2 * sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())
    assert all(task['status'] == 'candidate_rows_acquired' for task in result['tasks'])
    assert all(task['terminal_page_verified'] is True for task in result['tasks'])
    assert all(task['pages_ok'] == 2 for task in result['tasks'])
    assert result['query_tasks_complete'] is True
    assert result['coverage_complete'] is False


def test_page_checkpoint_survives_mid_task_failure_and_resumes_without_duplicate_rows(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    calls = {}
    failed = {"done": False}
    def fake_query(keyword, market, start, end, page, page_size):
        key = (keyword, market, page)
        calls[key] = calls.get(key, 0) + 1
        if page == 2 and not failed["done"]:
            failed["done"] = True
            raise RuntimeError("simulated process interruption after page 1 checkpoint")
        return {"announcements": [{
            "announcementId": f"{keyword}-{market}-p{page}", "adjunctUrl": "x.pdf",
            "secCode": "600000", "secName": "浦发银行", "announcementTitle": f"{keyword} {page}",
            "announcementTime": "2026-12-01"
        }], "totalpages": 2}
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request_bytes", lambda url, **kw: b"%PDF-1.4 test")
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {"text": "公告", "pages": 1, "status": "extracted"})
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), max_pages=5)
    interrupted = next(t for t in first["tasks"] if t["keyword"] == mod.DOMAIN_KEYWORDS[next(iter(mod.DOMAIN_KEYWORDS))][0])
    assert interrupted["status"] == "failed"
    assert interrupted["completed_pages"] == [1]
    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), max_pages=5)
    rows = [json.loads(line) for line in (tmp_path / "company_operating_evidence.jsonl").read_text().splitlines()]
    assert all(t["status"] == "candidate_rows_acquired" for t in second["tasks"])
    assert len({(r["dataset_id"], r["announcement_id"]) for r in rows}) == len(rows)
    assert calls[(interrupted["keyword"], "sh", 1)] == 1
    assert calls[(interrupted["keyword"], "sh", 2)] == 2

    
def test_manifest_separates_query_completion_from_domain_coverage(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    monkeypatch.setattr(mod, "query", lambda *a, **k: {"announcements": [], "totalpages": 0})
    result = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    assert result["query_tasks_complete"] is True
    assert result["coverage_complete"] is False
    assert result["strict_pit_ready"] is False


def test_pdf_and_text_artifacts_are_fsynced(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    import os
    calls = []
    real_fsync = os.fsync
    def tracking_fsync(fd):
        calls.append(fd)
        return real_fsync(fd)
    monkeypatch.setattr(mod.os, "fsync", tracking_fsync)
    monkeypatch.setattr(mod, "query", lambda keyword, market, start, end, page, page_size: {
        "announcements": [{"announcementId": keyword + market, "adjunctUrl": "x.pdf",
            "secCode": "600000", "announcementTitle": keyword}] if page == 1 else [],
        "totalpages": 1
    })
    monkeypatch.setattr(mod, "request_bytes", lambda *a, **k: b"%PDF-1.4 test")
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {
        "text": "[PAGE 1] 原文", "pages": 1, "status": "extracted"
    })
    mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    assert len(calls) >= 4 * sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())

    
def test_pdf_failure_does_not_checkpoint_page_and_retry_recovers_candidate(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    failed = {"once": False}
    def fake_query(keyword, market, start, end, page, page_size):
        checkpoint=json.loads((tmp_path/"checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint["in_progress_task"]["task_id"]
        assert checkpoint["updated_at"]
        return {"announcements": [{"announcementId": keyword + market, "adjunctUrl": "x.pdf",
            "secCode": "600000", "announcementTitle": keyword}] if page == 1 else [],
            "totalpages": 1}
    def fake_download(url, **kwargs):
        if not failed["once"]:
            failed["once"] = True
            raise RuntimeError("temporary PDF download failure")
        return b"%PDF-1.4 recovered"
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request_bytes", fake_download)
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {
        "text": "[PAGE 1] recovered", "pages": 1, "status": "extracted"
    })
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    failed_task = next(task for task in first["tasks"] if task["keyword"] == mod.DOMAIN_KEYWORDS[next(iter(mod.DOMAIN_KEYWORDS))][0])
    assert failed_task["status"] == "partial_pages_pending", failed_task.get("error")
    assert failed_task["completed_pages"] == []
    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    rows = [json.loads(line) for line in (tmp_path / "company_operating_evidence.jsonl").read_text().splitlines()]
    assert len(rows) == sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())
    assert all(task["status"] == "candidate_rows_acquired" for task in second["tasks"])
    assert second["coverage_complete"] is False


def test_resume_checkpoint_is_invalidated_when_page_size_changes(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    calls=[]
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append((keyword, page, page_size))
        return {"announcements":[{"announcementId":keyword+market,"adjunctUrl":"x.pdf",
            "secCode":"600000","announcementTitle":keyword}],"totalpages":1}
    monkeypatch.setattr(mod,"query",fake_query)
    monkeypatch.setattr(mod,"request_bytes",lambda *a,**k:b"%PDF-1.4 test")
    monkeypatch.setattr(mod,"extract_pdf_text",lambda body:{"text":"[PAGE 1] evidence","pages":1,"status":"extracted"})
    mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),page_size=30)
    first_count=len(calls)
    mod.collect("2026-12-01","2026-12-02",tmp_path,markets=("sh",),page_size=40)
    assert first_count == sum(len(v) for v in mod.DOMAIN_KEYWORDS.values())
    assert len(calls) == first_count * 2
    assert all(page == 1 for _,page,_ in calls)


def test_completed_task_requeries_when_jsonl_output_row_is_missing(tmp_path, monkeypatch):
    import scripts.collect_company_operating_evidence_cninfo as mod
    calls = []
    def fake_query(keyword, market, start, end, page, page_size):
        calls.append((keyword, market, page))
        return {"announcements": [{
            "announcementId": keyword + market, "adjunctUrl": "x.pdf",
            "secCode": "600000", "secName": "浦发银行",
            "announcementTitle": keyword, "announcementTime": "2026-12-01"
        }], "totalpages": 1}
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request_bytes", lambda url, **kw: b"%PDF-1.4 durable")
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {
        "text": "[PAGE 1] evidence", "pages": 1, "status": "extracted"
    })
    first = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    target = first["tasks"][0]
    data = tmp_path / "company_operating_evidence.jsonl"
    rows = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines()]
    missing = next(row for row in rows if row["dataset_id"] == target["dataset_id"]
                   and row["announcement_id"] == target["keyword"] + "sh")
    kept = [row for row in rows if row is not missing]
    data.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept),
                    encoding="utf-8")
    before = len(calls)
    second = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",))
    restored = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines()]
    assert len(calls) == before + 1
    assert any(row["dataset_id"] == target["dataset_id"]
               and row["announcement_id"] == target["keyword"] + "sh" for row in restored)
    assert len({(row["dataset_id"], row["announcement_id"]) for row in restored}) == len(restored)
    assert all((tmp_path / row["pdf_path"]).is_file() for row in restored)
    assert all(task["status"] == "candidate_rows_acquired" for task in second["tasks"])


def test_cninfo_epoch_publication_time_has_hashed_raw_record_evidence(tmp_path, monkeypatch):
    import hashlib
    import scripts.collect_company_operating_evidence_cninfo as mod
    source_ms = 1798019169000
    def fake_query(keyword, market, start, end, page, page_size):
        return {"announcements": [{
            "announcementId": keyword + market, "adjunctUrl": "x.pdf",
            "secCode": "600000", "secName": "浦发银行", "announcementTitle": keyword,
            "announcementTime": source_ms
        }], "totalpages": 1}
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request_bytes", lambda url, **kw: b"%PDF-1.4 test")
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {
        "text": "[PAGE 1] source evidence", "pages": 1, "status": "extracted"
    })
    mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), page_size=30)
    rows = [json.loads(line) for line in (tmp_path / "company_operating_evidence.jsonl").read_text().splitlines()]
    row = next(item for item in rows if item["source_public_at"] != "UNKNOWN")
    raw_lines = (tmp_path / "cninfo_raw_announcements.jsonl").read_text().splitlines()
    raw = next(json.loads(line) for line in raw_lines if json.loads(line)["source_record_id"] == row["source_record_id"])
    evidence = json.loads((tmp_path / row["source_public_at_evidence"]["path"]).read_text())
    assert raw["announcementTime"] == source_ms
    assert row["source_public_at"] == row["first_public_at"]
    assert evidence["raw_timestamp_field"] == "announcementTime"
    assert evidence["raw_record_sha256"] == hashlib.sha256(
        (next(line for line in raw_lines if json.loads(line)["source_record_id"] == row["source_record_id"]) + "\n").encode()
    ).hexdigest()
    assert row["known_at"] == evidence["known_at"]


def test_contract_artifacts_keep_pit_provenance_but_block_incomplete_coverage(tmp_path, monkeypatch):
    import hashlib
    import scripts.collect_company_operating_evidence_cninfo as mod
    monkeypatch.setenv("GITHUB_RUN_ID", "123456789")
    def fake_query(keyword, market, start, end, page, page_size):
        return {"announcements": [{
            "announcementId": keyword + market, "adjunctUrl": "x.pdf",
            "secCode": "600000", "secName": "浦发银行", "announcementTitle": keyword,
            "announcementTime": 1798019169000
        }], "totalpages": 1}
    monkeypatch.setattr(mod, "query", fake_query)
    monkeypatch.setattr(mod, "request_bytes", lambda url, **kw: b"%PDF-1.4 test")
    monkeypatch.setattr(mod, "extract_pdf_text", lambda body: {
        "text": "[PAGE 1] source evidence", "pages": 1, "status": "extracted"
    })
    contract_root = tmp_path / "collectors"
    mod.collect("2026-12-01", "2026-12-02", tmp_path / "smoke",
                markets=("sh",), page_size=30, max_pages=1,
                contract_artifact_root=contract_root)
    final_checkpoint=json.loads((tmp_path/"smoke"/"checkpoint.json").read_text(encoding="utf-8"))
    assert final_checkpoint["in_progress_task"] is None
    assert final_checkpoint["completed_pages"]
    manifest_path = contract_root / "company_product_patent_certification_history" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["contract_version"] == "v2"
    assert manifest["strict_pit_ready"] is True
    assert manifest["coverage"]["complete"] is False
    domain_root = manifest_path.parent
    raw_path = domain_root / manifest["files"]["raw"]["path"]
    normalized_path = domain_root / manifest["files"]["normalized"]["path"]
    checkpoint_path = domain_root / manifest["pagination"]["checkpoint"]["path"]
    assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == manifest["files"]["raw"]["sha256"]
    assert hashlib.sha256(normalized_path.read_bytes()).hexdigest() == manifest["files"]["normalized"]["sha256"]
    assert hashlib.sha256(checkpoint_path.read_bytes()).hexdigest() == manifest["pagination"]["checkpoint"]["sha256"]
    normalized_row = json.loads(normalized_path.read_text(encoding="utf-8").splitlines()[0])
    for field in ("source_public_at_evidence", "known_at_evidence"):
        evidence_ref = normalized_row[field]
        evidence_path = domain_root / evidence_ref["path"]
        assert evidence_path.is_file()
        assert hashlib.sha256(evidence_path.read_bytes()).hexdigest() == evidence_ref["sha256"]
    assert all(task["evidence"]["path"] and (domain_root / task["evidence"]["path"]).is_file()
               for task in manifest["tasks"])


def test_terminal_empty_keyword_window_is_verified_empty(tmp_path, monkeypatch):
    import json
    import scripts.collect_company_operating_evidence_cninfo as mod

    def fake_query(keyword, market, start, end, page, page_size):
        return {"announcements": [], "totalpages": 0}

    monkeypatch.setattr(mod, "query", fake_query)
    result = mod.collect("2026-12-01", "2026-12-02", tmp_path, markets=("sh",), page_size=30)
    assert all(task["terminal_page_verified"] is True for task in result["tasks"])
    assert all(task["status"] == "empty_verified" for task in result["tasks"])
    assert result["query_tasks_complete"] is True
    assert all(task["status"] != "empty_unverified" for task in result["tasks"])
