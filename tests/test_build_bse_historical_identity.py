import csv,hashlib,json
from scripts.build_bse_historical_identity import build

def write_current(tmp_path, rows, complete=True):
    current=tmp_path/"current.csv"
    with current.open("w",newline="",encoding="utf-8") as handle:
        writer=csv.writer(handle)
        writer.writerow(["code","name","list_date","list_date_source_field"])
        writer.writerows(rows)
    digest=hashlib.sha256(current.read_bytes()).hexdigest()
    manifest=tmp_path/"current-manifest.json"
    manifest.write_text(json.dumps({
        "source_authenticity_verified":True,
        "current_universe_complete":complete,
        "pages_fetched":18 if complete else 17,
        "pages_expected":18,
        "page_payloads":[{"page":i,"sha256":f"{i:064x}"} for i in range(18 if complete else 17)],
        "csv":{"sha256":digest,"rows":len(rows)},
    }),encoding="utf-8")
    return current,manifest

def write_delisted(tmp_path, item=None):
    delisted=tmp_path/"delisted.jsonl"
    items=item if isinstance(item,list) else ([item] if item else [])
    body="".join(json.dumps(row,ensure_ascii=False)+"\n" for row in items).encode("utf-8")
    delisted.write_bytes(body)
    keywords=("终止上市暨摘牌","终止上市并摘牌","终止上市","终止挂牌","退市公告","摘牌公告")
    raw_dir=tmp_path/"raw-pages";raw_dir.mkdir(exist_ok=True)
    page_payloads=[];query_reports=[]
    for index,keyword in enumerate(keywords):
        raw=b"{}";name=f"page-{index}.json";(raw_dir/name).write_bytes(raw)
        page_payloads.append({"keyword":keyword,"page":1,"sha256":hashlib.sha256(raw).hexdigest(),"path":"raw-pages/"+name})
        query_reports.append({"keyword":keyword,"reported_total":0,"rows_fetched":0,"pages_fetched":1,
                              "reported_total_match":True,"pagination_complete":True,"keyword_scope_verified":True})
    manifest=tmp_path/"delisted-manifest.json"
    manifest.write_text(json.dumps({
        "source_authenticity_verified":True,"pagination_complete":True,
        "search_keywords":list(keywords),"query_reports":query_reports,"page_payloads":page_payloads,"search_scope_verified":True,
        "candidate_jsonl":{"path":"delisted.jsonl","rows":len(items),"sha256":hashlib.sha256(body).hexdigest()}
    }),encoding="utf-8")
    enrichment=(tmp_path/"bse_delisted_candidate_date_enrichment_manifest.json")
    enrichment.write_text(json.dumps({
        "input_rows":len(items),
        "output_jsonl":{"path":"delisted.jsonl","rows":len(items),"sha256":hashlib.sha256(body).hexdigest()}
    }),encoding="utf-8")
    return delisted,manifest


def write_official_delistings(tmp_path, rows=None, complete=True):
    data=tmp_path/"official-delistings.jsonl"
    body="".join(json.dumps(row,ensure_ascii=False)+"\n" for row in (rows or [])).encode("utf-8")
    data.write_bytes(body)
    digest=hashlib.sha256(body).hexdigest()
    manifest=tmp_path/"official-delistings-manifest.json"
    manifest.write_text(json.dumps({
        "source_authenticity_verified":True,"pagination_complete":complete,
        "candidate_jsonl":{"sha256":digest},
        "query_reports":[{"pagination_complete":complete,"pages_expected":1,"pages_fetched":1,
                          "page_payloads":[{"sha256":digest}]}]
    }),encoding="utf-8")
    return data,manifest

def test_bse_identity_master_verifies_current_dates_from_complete_official_roster_and_keeps_delisted_separate(tmp_path):
    current,current_manifest=write_current(tmp_path,[
        ["920000","安徽凤凰","20201223","xxgprq"],
        ["920001","纬达光电","20221227","fxssrq"],
    ])
    delisted_item={
        "code":"920680","name":"广道退","ipoDate":"2021-11-15","ipoDate_verified":True,
        "outDate":"2026-01-05","outDate_verified":True,
        "source_public_at":"2025-12-30T16:00:00+00:00","source_public_at_verified":True,
        "document_url":"https://static.cninfo.com.cn/finalpage/delist.pdf",
        "source_pdf_sha256":"a"*64,"source_pdf_pages":3,"ipoDate_evidence":[{"source_ipo_pdf_sha256":"b"*64}]
    }
    delisted,delisted_manifest=write_delisted(tmp_path,delisted_item)
    official,official_manifest=write_official_delistings(tmp_path)
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
                 official_delisting_jsonl=official,official_delisting_manifest_path=official_manifest)
    rows=[json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text(encoding="utf-8").splitlines()]
    assert report["combined_unique_codes"]==3
    assert report["delisted_lifecycle_rows_with_verified_ipo_and_out_dates"]==1
    assert report["current_roster_pages_fetched"]==18
    assert report["current_roster_pages_expected"]==18
    assert report["delisted_search_pagination_complete"] is True
    assert report["current_rows_with_verified_bse_ipoDate"]==2
    assert report["current_rows_missing_verified_bse_ipoDate"]==0
    assert report["coverage_complete"] is True
    first=next(x for x in rows if x["code"]=="920000")
    assert first["ipoDate"]=="20201223"
    assert first["ipoDate_verified"] is True
    assert first["ipo_date_source_field"]=="xxgprq"
    assert first["source_url"]=="https://www.bse.cn/nqxxController/nqxxCnzq.do"
    assert first["source_payload_sha256"]==hashlib.sha256(current.read_bytes()).hexdigest()
    assert first["source_public_at_verified"] is False

def test_incomplete_or_unhashed_current_roster_does_not_verify_listing_dates(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]],complete=False)
    delisted,delisted_manifest=write_delisted(tmp_path)
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out)
    row=json.loads((out/"bse_historical_identity.jsonl").read_text().splitlines()[0])
    assert report["current_rows_missing_verified_bse_ipoDate"]==1
    assert row["ipoDate"] is None
    assert row["ipoDate_verified"] is False

def test_bse_identity_master_retains_920xxx_kline_only_candidates_without_promoting_first_bar_to_ipo(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]],complete=False)
    delisted,delisted_manifest=write_delisted(tmp_path)
    candidates=tmp_path/"candidates.jsonl"
    candidates.write_text(json.dumps({"code":"920305","first_bar_date":"2021-08-26",
                                      "last_bar_date":"2026-07-29","source_payload_sha256":"a"*64})+"\n",
                         encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete":False}),encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest)
    rows=[json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text().splitlines()]
    candidate=next(x for x in rows if x["code"]=="920305")
    assert report["historical_kline_candidate_rows"]==1
    assert report["historical_kline_range_scan_complete"] is False
    assert candidate["row_status"]=="historical_kline_candidate"
    assert candidate["first_observed_bar_date"]=="2021-08-26"
    assert candidate["ipoDate"] is None
    assert candidate["ipoDate_verified"] is False
    assert candidate["source_public_at"] is None

def test_bse_identity_master_attaches_verified_cninfo_ipo_pdf_to_range_candidate(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]],complete=False)
    delisted,delisted_manifest=write_delisted(tmp_path)
    candidates=tmp_path/"candidates.jsonl"
    candidates.write_text(json.dumps({"code":"920305","first_bar_date":"2021-08-26",
                                      "last_bar_date":"2026-07-29","source_payload_sha256":"a"*64})+"\n",
                         encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    ipo=tmp_path/"ipo.jsonl"
    ipo.write_text(json.dumps({"code":"920305","name":"历史候选","ipoDate":"2021-08-26",
        "ipoDate_verified":True,"source_public_at":"2021-08-20T02:00:00+00:00",
        "source_public_at_verified":True,"source_publication_evidence":{"published_at":"2021-08-20T02:00:00+00:00",
            "document_id":"IPO305","publisher":"cninfo","source_field":"announcementTime",
            "url":"https://static.cninfo.com.cn/IPO305.pdf","source_payload_sha256":"d"*64},
        "source_pdf_sha256":"c"*64,"document_url":"https://static.cninfo.com.cn/IPO305.pdf"})+"\n",
        encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
        range_candidates_jsonl=candidates,range_manifest_path=range_manifest,range_ipo_jsonl=ipo)
    row=next(json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text().splitlines()
             if json.loads(x)["code"]=="920305")
    assert report["historical_kline_candidates_with_verified_ipoDate"]==1
    assert row["ipoDate"]=="2021-08-26"
    assert row["first_observed_bar_date"]=="2021-08-26"
    assert row["source_public_at_verified"] is True


def test_repeated_unverified_ipo_notices_for_same_issuer_are_aggregated(tmp_path):
    current, current_manifest = write_current(tmp_path, [["920000", "安徽凤凰", "20201223", "xxgprq"]], complete=False)
    delisted, delisted_manifest = write_delisted(tmp_path)
    candidates = tmp_path / "candidates.jsonl"
    candidates.write_text(json.dumps({"code": "920316", "first_bar_date": "2026-12-25",
                                      "last_bar_date": "2026-12-25", "source_payload_sha256": "a" * 64}) + "\n",
                         encoding="utf-8")
    range_manifest = tmp_path / "range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete": True}), encoding="utf-8")
    ipo = tmp_path / "ipo.jsonl"
    notices = [
        {"code": "920316", "announcement_id": "doc-1", "name": "鑫巨宏", "ipoDate": None,
         "ipoDate_verified": False, "source_public_at": "2026-12-13T16:00:00+00:00",
         "source_public_at_verified": True, "document_url": "https://static.cninfo.com.cn/doc-1.pdf",
         "source_pdf_sha256": "b" * 64, "source_publication_evidence": {"document_id": "doc-1", "published_at": "2026-12-13T16:00:00+00:00", "publisher": "cninfo", "url": "https://static.cninfo.com.cn/doc-1.pdf", "source_payload_sha256": "d" * 64}},
        {"code": "920316", "announcement_id": "doc-2", "name": "鑫巨宏", "ipoDate": None,
         "ipoDate_verified": False, "source_public_at": "2026-12-24T16:00:00+00:00",
         "source_public_at_verified": True, "document_url": "https://static.cninfo.com.cn/doc-2.pdf",
         "source_pdf_sha256": "c" * 64, "source_publication_evidence": {"document_id": "doc-2", "published_at": "2026-12-24T16:00:00+00:00", "publisher": "cninfo", "url": "https://static.cninfo.com.cn/doc-2.pdf", "source_payload_sha256": "e" * 64}},
    ]
    ipo.write_text("".join(json.dumps(x) + "\n" for x in notices), encoding="utf-8")
    out = tmp_path / "out"
    report = build(current, current_manifest, delisted, delisted_manifest, out,
                   range_candidates_jsonl=candidates, range_manifest_path=range_manifest,
                   range_ipo_jsonl=ipo)
    row = next(json.loads(x) for x in (out / "bse_historical_identity.jsonl").read_text().splitlines()
               if json.loads(x)["code"] == "920316")
    assert report["historical_kline_candidates_with_verified_ipoDate"] == 0
    assert report["range_ipo_duplicate_evidence_codes"] == ["920316"]
    assert row["ipoDate"] is None
    assert row["ipoDate_verified"] is False
    assert row["source_public_at_verified"] is True
    assert row["source_publication_evidence"]["document_id"] == "doc-2"
    assert len(row["range_ipo_evidence_documents"]) == 2


def test_conflicting_verified_ipo_dates_are_not_promoted(tmp_path):
    current, current_manifest = write_current(tmp_path, [["920000", "安徽凤凰", "20201223", "xxgprq"]], complete=False)
    delisted, delisted_manifest = write_delisted(tmp_path)
    candidates = tmp_path / "candidates.jsonl"
    candidates.write_text(json.dumps({"code": "920316", "first_bar_date": "2026-12-25",
                                      "last_bar_date": "2026-12-25", "source_payload_sha256": "a" * 64}) + "\n",
                         encoding="utf-8")
    range_manifest = tmp_path / "range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete": True}), encoding="utf-8")
    ipo = tmp_path / "ipo.jsonl"
    notices = [
        {"code": "920316", "announcement_id": "doc-1", "ipoDate": "2026-12-20",
         "ipoDate_verified": True, "source_public_at": "2026-12-13T16:00:00+00:00",
         "source_pdf_sha256": "b" * 64, "document_url": "https://static.cninfo.com.cn/doc-1.pdf"},
        {"code": "920316", "announcement_id": "doc-2", "ipoDate": "2026-12-21",
         "ipoDate_verified": True, "source_public_at": "2026-12-24T16:00:00+00:00",
         "source_pdf_sha256": "c" * 64, "document_url": "https://static.cninfo.com.cn/doc-2.pdf"},
    ]
    ipo.write_text("".join(json.dumps(x) + "\n" for x in notices), encoding="utf-8")
    out = tmp_path / "out"
    report = build(current, current_manifest, delisted, delisted_manifest, out,
                   range_candidates_jsonl=candidates, range_manifest_path=range_manifest,
                   range_ipo_jsonl=ipo)
    row = next(json.loads(x) for x in (out / "bse_historical_identity.jsonl").read_text().splitlines()
               if json.loads(x)["code"] == "920316")
    assert report["historical_kline_candidates_with_verified_ipoDate"] == 0
    assert report["range_ipo_conflicting_verified_date_codes"] == ["920316"]
    assert row["ipoDate"] is None
    assert row["ipoDate_verified"] is False
    assert row["range_ipo_date_conflict"] is True
    assert row["range_ipo_conflicting_dates"] == ["2026-12-20", "2026-12-21"]


def test_current_bse_roster_date_wins_over_later_refinancing_pdf_date(tmp_path):
    current, current_manifest = write_current(
        tmp_path, [["920174", "五新智能", "20210820", "xxgprq"]]
    )
    delisted, delisted_manifest = write_delisted(tmp_path)
    ipo = tmp_path / "current-ipo.jsonl"
    ipo.write_text(json.dumps({
        "code": "920174", "name": "五新智能", "ipoDate": "2026-02-05",
        "ipoDate_verified": True, "source_public_at": "2026-01-29T16:00:00+00:00",
        "source_public_at_verified": True,
        "source_url": "https://static.cninfo.com.cn/refinancing.pdf",
        "source_pdf_sha256": "a" * 64,
        "source_publication_evidence": {"document_id": "REFI", "publisher": "cninfo"},
    }) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    build(current, current_manifest, delisted, delisted_manifest, out,
          current_ipo_jsonl=ipo)
    row = json.loads((out / "bse_historical_identity.jsonl").read_text().splitlines()[0])
    assert row["ipoDate"] == "20210820"
    assert row["ipoDate_verified"] is True
    assert row["ipo_date_source_field"] == "xxgprq"
    assert row["cninfo_reported_ipo_date"] == "2026-02-05"
    assert row["cninfo_ipo_date_conflicts_with_bse_roster"] is True
    assert row["source_url"] == "https://www.bse.cn/nqxxController/nqxxCnzq.do"
    assert row["source_public_at"] is None
    assert row["source_public_at_verified"] is False
    assert row["source_ipo_pdf_sha256"] is None
    assert row["cninfo_candidate_pdf_sha256"] == "a" * 64

def test_complete_bounded_bse_scope_can_pass_when_all_lifecycle_sources_are_verified(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]])
    delisted,delisted_manifest=write_delisted(tmp_path)
    official,official_manifest=write_official_delistings(tmp_path)
    candidates=tmp_path/"range-candidates.jsonl"
    candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json"
    range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest,
                 official_delisting_jsonl=official,official_delisting_manifest_path=official_manifest)
    assert report["current_lifecycle_complete"] is True
    assert report["delisted_lifecycle_complete"] is True
    assert report["range_lifecycle_complete"] is True
    assert report["coverage_complete"] is True

def test_current_issuer_delisting_risk_warning_is_not_promoted_to_delisted_identity(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920023","ST田野","20210101","xxgprq"]])
    warning={
        "code":"920023","name":"ST田野","announcement_title":"关于公司股票可能被实施重大违法强制退市的风险提示公告",
        "ipoDate":None,"ipoDate_verified":False,"outDate":None,"outDate_verified":False,
        "document_url":"https://static.cninfo.com.cn/risk.pdf","source_pdf_sha256":"a"*64
    }
    delisted,delisted_manifest=write_delisted(tmp_path,warning)
    official,official_manifest=write_official_delistings(tmp_path,[{
        "code":"920023","title":"关于公司股票可能被实施重大违法强制退市的风险提示公告"
    }])
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json";range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest,
                 official_delisting_jsonl=official,official_delisting_manifest_path=official_manifest)
    rows=[json.loads(x) for x in (out/"bse_historical_identity.jsonl").read_text().splitlines()]
    assert len(rows)==1 and rows[0]["row_status"]=="current"
    assert report["delisted_candidate_rows"]==0
    assert report["delisting_notice_candidates_not_promoted_to_issuer_lifecycle"]==1
    assert report["coverage_complete"] is True


def test_unverified_final_delisting_notice_keeps_lifecycle_coverage_blocked(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]])
    notice={"code":"920680","name":"退市候选","announcement_title":"关于终止上市的公告",
            "ipoDate":None,"ipoDate_verified":False,"outDate":None,"outDate_verified":False,
            "document_url":"https://static.cninfo.com.cn/delist.pdf","source_pdf_sha256":"a"*64}
    delisted,delisted_manifest=write_delisted(tmp_path,notice)
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json";range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    report=build(current,current_manifest,delisted,delisted_manifest,tmp_path/"out",
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest)
    assert report["unverified_final_delistings"][0]["code"]=="920680"
    assert report["coverage_complete"] is False

def test_complete_cninfo_delisting_pagination_replaces_unneeded_per_code_kline_scan(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]])
    delisted,delisted_manifest=write_delisted(tmp_path)
    official,official_manifest=write_official_delistings(tmp_path)
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    out=tmp_path/"out"
    report=build(current,current_manifest,delisted,delisted_manifest,out,
                 range_candidates_jsonl=candidates,
                 official_delisting_jsonl=official,official_delisting_manifest_path=official_manifest)
    assert report["range_discovery_complete"] is True
    assert report["range_lifecycle_complete"] is True
    assert report["coverage_complete"] is True

def test_historical_delisting_risk_warning_is_not_treated_as_effective_delisting(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]])
    warning={"code":"920777","name":"历史候选","announcement_title":"关于公司股票可能被实施退市风险警示的公告",
             "ipoDate":None,"ipoDate_verified":False,"outDate":None,"outDate_verified":False,
             "document_url":"https://static.cninfo.com.cn/warning.pdf","source_pdf_sha256":"b"*64}
    delisted,delisted_manifest=write_delisted(tmp_path,warning)
    official,official_manifest=write_official_delistings(tmp_path)
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json";range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    report=build(current,current_manifest,delisted,delisted_manifest,tmp_path/"out",
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest,
                 official_delisting_jsonl=official,official_delisting_manifest_path=official_manifest)
    assert report["unverified_final_delistings"]==[]
    assert report["delisting_notice_candidates_not_promoted_to_issuer_lifecycle"]==1

def test_verified_lifecycle_document_resolves_duplicate_unparsed_final_notice(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]])
    verified={"code":"920778","name":"已退市","announcement_title":"终止上市公告",
              "ipoDate":"2021-11-15","ipoDate_verified":True,"outDate":"2024-06-30","outDate_verified":True,
              "document_url":"https://static.cninfo.com.cn/final.pdf","source_pdf_sha256":"c"*64}
    duplicate={"code":"920778","name":"已退市","announcement_title":"关于终止上市的公告",
               "ipoDate":None,"ipoDate_verified":False,"outDate":None,"outDate_verified":False,
               "document_url":"https://static.cninfo.com.cn/duplicate.pdf","source_pdf_sha256":"d"*64}
    delisted,delisted_manifest=write_delisted(tmp_path,[verified,duplicate])
    official,official_manifest=write_official_delistings(tmp_path,[{"code":"920778","title":"终止上市公告"}])
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json";range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    report=build(current,current_manifest,delisted,delisted_manifest,tmp_path/"out",
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest,
                 official_delisting_jsonl=official,official_delisting_manifest_path=official_manifest)
    assert report["unverified_final_delistings"]==[]
    assert report["delisted_lifecycle_complete"] is True

def test_incomplete_or_unverified_cninfo_search_scope_blocks_historical_lifecycle_coverage(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920000","安徽凤凰","20201223","xxgprq"]])
    delisted,delisted_manifest=write_delisted(tmp_path)
    manifest=json.loads(delisted_manifest.read_text(encoding="utf-8"))
    manifest["search_scope_verified"]=False
    manifest["query_reports"][2]["keyword_scope_verified"]=False
    delisted_manifest.write_text(json.dumps(manifest),encoding="utf-8")
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json";range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    report=build(current,current_manifest,delisted,delisted_manifest,tmp_path/"out",
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest)
    assert report["cninfo_delisted_search_evidence_complete"] is False
    assert report["delisted_lifecycle_complete"] is False
    assert report["coverage_complete"] is False

def test_unverified_final_delisting_notice_conflicts_with_current_roster_and_blocks_c2(tmp_path):
    current,current_manifest=write_current(tmp_path,[["920023","ST田野","20210101","xxgprq"]])
    notice={"code":"920023","name":"ST田野","announcement_title":"关于公司股票终止上市的公告",
            "ipoDate":None,"ipoDate_verified":False,"outDate":None,"outDate_verified":False,
            "document_url":"https://static.cninfo.com.cn/final.pdf","source_pdf_sha256":"e"*64}
    delisted,delisted_manifest=write_delisted(tmp_path,notice)
    candidates=tmp_path/"range-candidates.jsonl";candidates.write_text("",encoding="utf-8")
    range_manifest=tmp_path/"range-manifest.json";range_manifest.write_text(json.dumps({"range_scan_complete":True}),encoding="utf-8")
    report=build(current,current_manifest,delisted,delisted_manifest,tmp_path/"out",
                 range_candidates_jsonl=candidates,range_manifest_path=range_manifest)
    assert "920023" in report["delisted_code_conflicts"]
    assert report["coverage_complete"] is False



def test_ipo_date_after_delisting_date_cannot_complete_lifecycle(tmp_path):
    current, current_manifest = write_current(tmp_path, [["920000", "安徽凤凰", "20201223", "xxgprq"]])
    invalid = {
        "code": "920778", "name": "错误日期顺序",
        "announcement_title": "关于公司股票终止上市的公告",
        "ipoDate": "2025-01-01", "ipoDate_verified": True,
        "outDate": "2024-12-31", "outDate_verified": True,
        "document_url": "https://static.cninfo.com.cn/final.pdf",
        "source_pdf_sha256": "f" * 64,
    }
    delisted, delisted_manifest = write_delisted(tmp_path, invalid)
    out = tmp_path / "out"
    report = build(current, current_manifest, delisted, delisted_manifest, out)
    rows = [json.loads(line) for line in (out / "bse_historical_identity.jsonl").read_text().splitlines()]
    assert report["delisted_lifecycle_rows_with_invalid_date_order"] == 1
    assert report["delisted_lifecycle_complete"] is False
    assert report["coverage_complete"] is False
    assert any(x["code"] == "920778" and x["status"] == "ipo_date_after_effective_delisting"
               for x in report["unverified_final_delistings"])
    assert not any(x["code"] == "920778" and x["row_status"] == "delisted" for x in rows)
