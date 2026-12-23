import gzip, importlib.util, json
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("cninfo_collector",Path(__file__).with_name("collect_cninfo_announcements.py"))
m=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(m)

def test_normalize_preserves_raw_epoch_and_does_not_claim_pit():
    row={"announcementId":"x1","announcementTime":1732000000000,"adjunctUrl":"a/b.pdf"}
    got=m.normalize(row,code="600584",org={"orgId":"gssh0600584"},captured="now")
    assert got["announcement_time_epoch_ms"]==1732000000000
    assert got["first_public_at"] is None
    assert got["strict_pit_ready"] is False
    assert got["pdf_url"].endswith("a/b.pdf")

def test_resolve_org_requires_unambiguous_exact_code():
    class Fake:
        def post(self,*a,**kw):
            class R:
                def raise_for_status(self): pass
                def json(self): return [{"code":"600584","orgId":"gssh0600584","category":"A股"}]
            return R()
    assert m.resolve_org(Fake(),"600584")["orgId"]=="gssh0600584"

def test_pagination_ignores_underreported_totalpages_and_stops_on_empty(tmp_path,monkeypatch):
    pages={1:{"totalAnnouncement":2,"totalpages":1,"announcements":[{"announcementId":"a"},{"announcementId":"b"}]},
           2:{"announcements":[{"announcementId":"c"}]},3:{"announcements":[]}}
    monkeypatch.setattr(m,"make_session",lambda:object())
    monkeypatch.setattr(m,"resolve_org",lambda s,c:{"orgId":"org1"})
    def fake_fetch(s,**kw): return pages[kw["page"]]
    monkeypatch.setattr(m,"fetch_page",fake_fetch)
    result=m.collect("600584","2014-01-01","2014-12-31",tmp_path,"sse",30,0,False)
    assert result["reported_totalpages"]==1
    assert result["unique_ids_seen"]==3
    assert result["empty_terminating_page"]==3
    assert result["strict_pit_ready"] is False
    with gzip.open(result["data_file"],"rt",encoding="utf-8") as f:
        assert len([json.loads(x) for x in f])==3

def test_pdf_requires_pdf_magic(tmp_path):
    class Fake:
        def get(self,*a,**kw):
            class R:
                headers={"content-type":"text/html"}
                def __enter__(self): return self
                def __exit__(self,*a): pass
                def raise_for_status(self): pass
                def iter_content(self,n): yield b"<html>not pdf</html>"
            return R()
    got=m.download_pdf(Fake(),"https://example.invalid/x",tmp_path/"x.pdf")
    assert got["status"]=="invalid_pdf"

def test_checkpoint_without_data_file_does_not_suppress_records(tmp_path,monkeypatch):
    code_dir=tmp_path/"600584"
    code_dir.mkdir()
    (code_dir/"checkpoint.json").write_text(json.dumps({
        "completed_pages":[1],"seen_ids":["old-id"],
        "page_fingerprints":{"1":"old-fingerprint"}
    }),encoding="utf-8")
    monkeypatch.setattr(m,"make_session",lambda:object())
    monkeypatch.setattr(m,"resolve_org",lambda s,c:{"orgId":"org1"})
    pages={
        1:{"totalAnnouncement":1,"totalpages":1,"announcements":[
            {"announcementId":"a1","announcementTitle":"年度报告"}]},
        2:{"announcements":[]}
    }
    monkeypatch.setattr(m,"fetch_page",lambda s,**kw:pages[kw["page"]])
    result=m.collect("600584","2014-01-01","2014-12-31",tmp_path,"sse",30,0,False)
    with gzip.open(result["data_file"],"rt",encoding="utf-8") as f:
        rows=[json.loads(x) for x in f]
    assert len(rows)==1
    assert result["unique_ids_seen"]==1


def test_same_announcement_id_revised_payload_is_preserved_as_new_version(tmp_path,monkeypatch):
    monkeypatch.setattr(m,"make_session",lambda:object())
    monkeypatch.setattr(m,"resolve_org",lambda s,c:{"orgId":"org1"})
    pages={
        1:{"totalAnnouncement":1,"totalpages":1,"announcements":[
            {"announcementId":"a1","announcementTitle":"原始公告"}]},
        2:{"announcements":[
            {"announcementId":"a1","announcementTitle":"更正公告"}]},
        3:{"announcements":[]}
    }
    monkeypatch.setattr(m,"fetch_page",lambda s,**kw:pages[kw["page"]])
    result=m.collect("600584","2014-01-01","2014-12-31",tmp_path,"sse",30,0,False)
    with gzip.open(result["data_file"],"rt",encoding="utf-8") as f:
        rows=[json.loads(x) for x in f]
    assert len(rows)==2
    assert result["unique_ids_seen"]==1
    assert result["unique_source_versions_seen"]==2
    assert result["duplicate_conflict_count"]==1


def test_corrupt_checkpoint_rebuilds_seen_keys_from_valid_archive(tmp_path,monkeypatch):
    code_dir=tmp_path/"600584"
    code_dir.mkdir()
    data_path=code_dir/"announcements_600584_2014-01-01_2014-12-31.jsonl.gz"
    raw={"announcementId":"a1","announcementTitle":"年度报告"}
    record=m.normalize(raw,code="600584",org={"orgId":"org1"},captured="now")
    with gzip.open(data_path,"wt",encoding="utf-8") as f:
        f.write(json.dumps(record)+"\\n")
    (code_dir/"checkpoint.json").write_text("{broken json",encoding="utf-8")
    monkeypatch.setattr(m,"make_session",lambda:object())
    monkeypatch.setattr(m,"resolve_org",lambda s,c:{"orgId":"org1"})
    pages={1:{"announcements":[raw]},2:{"announcements":[]}}
    monkeypatch.setattr(m,"fetch_page",lambda s,**kw:pages[kw["page"]])
    result=m.collect("600584","2014-01-01","2014-12-31",tmp_path,"sse",30,0,False)
    with gzip.open(result["data_file"],"rt",encoding="utf-8") as f:
        rows=[json.loads(x) for x in f]
    assert len(rows)==1
    assert result["unique_ids_seen"]==1
    assert result["new_rows_this_run"]==0

