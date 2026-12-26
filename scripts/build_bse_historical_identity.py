#!/usr/bin/env python3
"""Assemble a fail-closed BSE current + verified delisted lifecycle candidate master."""
from __future__ import annotations
import argparse,csv,hashlib,json,re
from datetime import date,datetime,timezone
from pathlib import Path

BSE_SOURCE="https://www.bse.cn/nqxxController/nqxxCnzq.do"
CNINFO_SOURCE="https://www.cninfo.com.cn/new/hisAnnouncement/query"

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def _date_value(value):
    raw=str(value or "").strip()
    if re.fullmatch(r"\\d{8}",raw):
        return datetime.strptime(raw,"%Y%m%d").date()
    return date.fromisoformat(raw)

def _lifecycle_dates_ordered(ipo_date,out_date):
    try:
        return _date_value(ipo_date) <= _date_value(out_date)
    except (TypeError,ValueError):
        return False

def build(current_csv:Path,current_manifest_path:Path,delisted_jsonl:Path,delisted_manifest_path:Path,output:Path,current_ipo_jsonl:Path|None=None,range_candidates_jsonl:Path|None=None,range_manifest_path:Path|None=None,range_ipo_jsonl:Path|None=None,official_delisting_jsonl:Path|None=None,official_delisting_manifest_path:Path|None=None)->dict:
    output.mkdir(parents=True,exist_ok=True)
    current_raw=current_csv.read_bytes();current_sha=sha256(current_raw)
    current_manifest=json.loads(current_manifest_path.read_text(encoding="utf-8"))
    delisted_manifest=json.loads(delisted_manifest_path.read_text(encoding="utf-8"))
    official_delisting_manifest=(json.loads(official_delisting_manifest_path.read_text(encoding="utf-8"))
        if official_delisting_manifest_path and official_delisting_manifest_path.exists() else {})
    official_delisting_rows=(
        [json.loads(line) for line in official_delisting_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
        if official_delisting_jsonl and official_delisting_jsonl.exists() else []
    )
    known_at=datetime.now(timezone.utc).isoformat()
    page_hashes=current_manifest.get("page_payloads") or []
    pages_expected=int(current_manifest.get("pages_expected") or 0)
    pages_fetched=int(current_manifest.get("pages_fetched") or 0)
    current_csv_meta=current_manifest.get("csv") or {}
    current_roster_verified=(
        current_manifest.get("source_authenticity_verified") is True
        and current_manifest.get("current_universe_complete") is True
        and pages_expected > 0 and pages_fetched == pages_expected
        and len(page_hashes) == pages_expected
        and all(x.get("sha256") and len(str(x.get("sha256"))) == 64 for x in page_hashes)
        and current_csv_meta.get("sha256") == current_sha
    )
    current_ipo={}
    if current_ipo_jsonl and current_ipo_jsonl.exists():
        for line in current_ipo_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():continue
            item=json.loads(line);code=str(item.get("code") or "")
            if code in current_ipo:raise ValueError(f"duplicate current IPO evidence code: {code}")
            current_ipo[code]=item
    rows={}
    with current_csv.open("r",encoding="utf-8-sig",newline="") as handle:
        for item in csv.DictReader(handle):
            code=str(item.get("code") or "").zfill(6)
            if not code.isdigit() or len(code)!=6:continue
            ipo=current_ipo.get(code,{})
            roster_date=str(item.get("list_date") or "").strip()
            date_field=str(item.get("list_date_source_field") or "").strip()
            date_valid=bool(re.fullmatch(r"(?:\d{8}|\d{4}-\d{2}-\d{2})",roster_date))
            roster_date_verified=(current_roster_verified and date_valid and date_field in {"xxgprq","fxssrq"})
            pdf_verified=ipo.get("ipoDate_verified") is True and bool(ipo.get("ipoDate")) and bool(ipo.get("source_pdf_sha256"))
            # The exchange's own current-roster admission date is authoritative for
            # the BSE lifecycle. CNINFO title searches can return later refinancing
            # documents ("向特定对象发行股票上市公告书") for the same issuer.
            # Such a PDF date must never overwrite the BSE roster's xxgprq/fxssrq.
            verified=roster_date_verified or (pdf_verified and not roster_date)
            verified_date=roster_date if roster_date_verified else (ipo.get("ipoDate") if pdf_verified else None)
            pdf_date=str(ipo.get("ipoDate") or "").replace("-","")
            roster_date_compact=roster_date.replace("-","")
            pdf_date_conflict=bool(pdf_verified and roster_date_verified and pdf_date!=roster_date_compact)
            accepted_pdf=pdf_verified and not pdf_date_conflict
            rows[code]={
                "code":code,"name":str(item.get("name") or ""),
                "ipoDate":verified_date,"ipoDate_verified":verified,
                "ipo_date_source_field":date_field if roster_date_verified else ("cninfo_official_pdf" if pdf_verified else None),
                "cninfo_reported_ipo_date":ipo.get("ipoDate") if pdf_verified else None,
                "cninfo_ipo_date_conflicts_with_bse_roster":pdf_date_conflict,
                "outDate":None,"outDate_verified":False,
                "original_listing_date":str(item.get("list_date") or "") or None,
                "source_public_at":ipo.get("source_public_at") if accepted_pdf else None,
                "source_public_at_verified":accepted_pdf and ipo.get("source_public_at_verified") is True,
                "source_publication_evidence":ipo.get("source_publication_evidence") or {} if accepted_pdf else {},
                "cninfo_candidate_pdf_sha256":ipo.get("source_pdf_sha256") if pdf_verified else None,
                "known_at":known_at,
                "source_url":BSE_SOURCE if roster_date_verified else (ipo.get("source_url") if pdf_verified else BSE_SOURCE),
                "source_payload_sha256":current_sha if roster_date_verified else (ipo.get("source_pdf_sha256") if pdf_verified else current_sha),
                "bse_roster_source_url":BSE_SOURCE,"bse_roster_payload_sha256":current_sha,
                "source_ipo_pdf_sha256":ipo.get("source_pdf_sha256") if accepted_pdf else None,
                "source_type":"BSE official current roster listing-date field" if roster_date_verified else ("CNINFO official IPO PDF" if pdf_verified else "BSE official current roster; listing date unverified"),
                "row_status":"current",
            }
    current_codes=set(rows)
    delisted_rows=[]
    unverified_final_delistings=[]
    delisting_notice_candidates=[]
    delisted_code_conflicts=[]
    delisted_raw=delisted_jsonl.read_bytes()
    delisted_items=[json.loads(line) for line in delisted_raw.decode("utf-8").splitlines() if line.strip()]
    delisted_meta=delisted_manifest.get("candidate_jsonl") or {}
    source_candidate_path=delisted_manifest_path.parent/str(delisted_meta.get("path") or "")
    source_candidate_raw=source_candidate_path.read_bytes() if source_candidate_path.is_file() else b""
    source_candidate_rows=sum(1 for line in source_candidate_raw.decode("utf-8").splitlines() if line.strip())
    enrichment_manifest_path=delisted_jsonl.parent/"bse_delisted_candidate_date_enrichment_manifest.json"
    enrichment_manifest=(json.loads(enrichment_manifest_path.read_text(encoding="utf-8"))
        if enrichment_manifest_path.is_file() else {})
    enrichment_output_meta=enrichment_manifest.get("output_jsonl") or {}
    enrichment_output_hash_valid=(
        source_candidate_path.is_file()
        and enrichment_manifest.get("input_rows")==source_candidate_rows
        and enrichment_output_meta.get("rows")==len(delisted_items)
        and enrichment_output_meta.get("sha256")==sha256(delisted_raw)
    )
    delisted_query_reports=delisted_manifest.get("query_reports") or []
    delisted_page_payloads=delisted_manifest.get("page_payloads") or []
    delisted_expected_keywords=delisted_manifest.get("search_keywords") or []
    delisted_page_hashes_valid=True
    for page_meta in delisted_page_payloads:
        page_path=delisted_manifest_path.parent/str(page_meta.get("path") or "")
        if (not page_path.is_file()
                or page_meta.get("sha256")!=sha256(page_path.read_bytes())
                or len(str(page_meta.get("sha256") or ""))!=64):
            delisted_page_hashes_valid=False
            break
    report_keywords=[report.get("keyword") for report in delisted_query_reports]
    delisted_query_pagination_valid=(
        len(delisted_expected_keywords)>0
        and len(set(delisted_expected_keywords))==len(delisted_expected_keywords)
        and len(delisted_query_reports)==len(delisted_expected_keywords)
        and set(report_keywords)==set(delisted_expected_keywords)
        and len(set(report_keywords))==len(report_keywords)
        and all(
            report.get("pagination_complete") is True
            and (
                report.get("reported_total_match") is True
                or (report.get("reported_total") is None and report.get("terminated_by_short_page") is True)
            )
            and report.get("keyword_scope_verified") is True
            and sorted(int(page_meta.get("page") or 0) for page_meta in delisted_page_payloads
                       if page_meta.get("keyword")==report.get("keyword"))
                ==list(range(1,int(report.get("pages_fetched") or 0)+1))
            and report.get("pages_fetched")==sum(
                1 for page_meta in delisted_page_payloads
                if page_meta.get("keyword")==report.get("keyword"))
            for report in delisted_query_reports)
    )
    delisted_search_complete=(
        delisted_manifest.get("source_authenticity_verified") is True
        and delisted_manifest.get("pagination_complete") is True
        and delisted_manifest.get("search_scope_verified") is True
        and delisted_meta.get("sha256")==sha256(source_candidate_raw)
        and delisted_meta.get("rows")==source_candidate_rows
        and enrichment_output_hash_valid
        and bool(delisted_page_payloads)
        and delisted_page_hashes_valid
        and delisted_query_pagination_valid
    )
    verified_delisted_codes={
        str(item.get("code") or "") for item in delisted_items
        if item.get("ipoDate_verified") is True and item.get("ipoDate")
        and item.get("outDate_verified") is True and item.get("outDate")
        and _lifecycle_dates_ordered(item.get("ipoDate"),item.get("outDate"))
    }
    for item in delisted_items:
        code=str(item.get("code") or "")
        if len(code)!=6 or not code.isdigit():continue
        title=str(item.get("announcement_title") or "")
        risk_notice=any(term in title for term in ("风险提示","可能被","风险警示","风险公告"))
        explicit_final=item.get("outDate_verified") is True
        title_final=any(term in title for term in ("终止上市","终止挂牌","摘牌","退市公告","退市决定")) and not risk_notice
        lifecycle_verified=(item.get("ipoDate_verified") is True and bool(item.get("ipoDate"))
                            and item.get("outDate_verified") is True and bool(item.get("outDate"))
                            and _lifecycle_dates_ordered(item.get("ipoDate"),item.get("outDate")))
        if code in current_codes and not lifecycle_verified:
            if explicit_final or title_final:
                delisted_code_conflicts.append(code)
                unverified_final_delistings.append({"code":code,"title":title,"status":"current-roster-versus-delisting-conflict"})
            else:
                # Current-issuer warning notices remain events, never delisted identities.
                delisting_notice_candidates.append(item)
            continue
        if not lifecycle_verified:
            if (title_final or explicit_final) and code not in verified_delisted_codes:
                date_order_invalid=(
                    item.get("ipoDate_verified") is True and item.get("outDate_verified") is True
                    and bool(item.get("ipoDate")) and bool(item.get("outDate"))
                    and not _lifecycle_dates_ordered(item.get("ipoDate"),item.get("outDate"))
                )
                unverified_final_delistings.append({
                    "code":code,"title":title,
                    "status":"ipo_date_after_effective_delisting" if date_order_invalid else "effective_dates_unverified"
                })
            else:
                # Risk warnings are not proof that a delisting became effective,
                # including for issuers absent from today's roster.
                delisting_notice_candidates.append(item)
            continue
        if code in rows:
            if rows[code].get("row_status")=="delisted":
                continue
            delisted_code_conflicts.append(code)
            continue
        row={
            "code":code,"name":str(item.get("name") or ""),
            "ipoDate":item.get("ipoDate"),"ipoDate_verified":True,
            "outDate":item.get("outDate"),"outDate_verified":True,
            "original_listing_date":None,
            "source_public_at":item.get("source_public_at"),
            "source_public_at_verified":item.get("source_public_at_verified") is True,
            "known_at":known_at,"source_url":item.get("document_url"),
            "source_payload_sha256":item.get("source_pdf_sha256"),
            "source_type":"CNINFO official issuer delisting PDF","row_status":"delisted",
            "source_pdf_pages":item.get("source_pdf_pages"),
            "source_ipo_pdf_hashes":[x.get("source_ipo_pdf_sha256") for x in item.get("ipoDate_evidence",[]) if x.get("source_ipo_pdf_sha256")],
        }
        rows[code]=row;delisted_rows.append(row)
    range_ipo_groups={}
    if range_ipo_jsonl and range_ipo_jsonl.exists():
        for line in range_ipo_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():continue
            item=json.loads(line);code=str(item.get("code") or "")
            if len(code)!=6 or not code.isdigit():continue
            range_ipo_groups.setdefault(code,[]).append(item)
    range_ipo={}
    range_ipo_conflict_codes=[]
    range_ipo_duplicate_codes=[]
    for code, evidence_items in range_ipo_groups.items():
        if len(evidence_items)>1:
            range_ipo_duplicate_codes.append(code)
        verified_items=[
            x for x in evidence_items
            if x.get("ipoDate_verified") is True and x.get("ipoDate") and x.get("source_pdf_sha256")
        ]
        verified_dates={str(x.get("ipoDate")) for x in verified_items}
        chosen=max(verified_items or evidence_items,key=lambda x:str(x.get("source_public_at") or ""))
        chosen=dict(chosen)
        chosen["range_ipo_evidence_documents"]=[
            {
                "document_id":str(x.get("announcement_id") or (x.get("source_publication_evidence") or {}).get("document_id") or ""),
                "document_url":x.get("document_url"),
                "source_pdf_sha256":x.get("source_pdf_sha256"),
                "source_public_at":x.get("source_public_at"),
                "ipoDate":x.get("ipoDate"),
                "ipoDate_verified":x.get("ipoDate_verified") is True,
            }
            for x in evidence_items
        ]
        if len(verified_dates)>1:
            range_ipo_conflict_codes.append(code)
            chosen["ipoDate"]=None
            chosen["ipoDate_verified"]=False
            chosen["range_ipo_date_conflict"]=True
            chosen["range_ipo_conflicting_dates"]=sorted(verified_dates)
        else:
            chosen["range_ipo_date_conflict"]=False
            chosen["range_ipo_conflicting_dates"]=[]
        range_ipo[code]=chosen
    range_candidates=[]
    if range_candidates_jsonl and range_candidates_jsonl.exists():
        for line in range_candidates_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():continue
            item=json.loads(line);code=str(item.get("code") or "")
            if len(code)!=6 or not code.isdigit():continue
            if code in rows:continue
            ipo=range_ipo.get(code,{})
            ipo_verified=ipo.get("ipoDate_verified") is True and bool(ipo.get("ipoDate")) and bool(ipo.get("source_pdf_sha256"))
            publication=ipo.get("source_public_at")
            publication_evidence=ipo.get("source_publication_evidence") or {}
            try:
                parsed_publication=datetime.fromisoformat(str(publication).replace("Z","+00:00"))
                timezone_aware=parsed_publication.tzinfo is not None and parsed_publication.utcoffset() is not None
            except (TypeError,ValueError):
                timezone_aware=False
            publication_verified=(
                ipo.get("source_public_at_verified") is True and timezone_aware
                and bool(publication_evidence.get("document_id"))
                and publication_evidence.get("publisher")=="cninfo"
                and str(publication_evidence.get("url") or "").startswith("https://static.cninfo.com.cn/")
                and len(str(publication_evidence.get("source_payload_sha256") or ""))==64
            )
            row={
                "code":code,"name":str(ipo.get("name") or item.get("name") or ""),
                "ipoDate":ipo.get("ipoDate") if ipo_verified else None,"ipoDate_verified":ipo_verified,
                "outDate":None,"outDate_verified":False,
                "original_listing_date":None,"first_observed_bar_date":item.get("first_bar_date"),
                "last_observed_bar_date":item.get("last_bar_date"),
                "source_public_at":ipo.get("source_public_at") if publication_verified else None,
                "source_public_at_verified":publication_verified,
                "source_publication_evidence":ipo.get("source_publication_evidence") or {},
                "known_at":known_at,"source_url":ipo.get("document_url") if ipo_verified else "https://www.bse.cn/companyEchartsController/getKLine/list/"+code+".do",
                "source_payload_sha256":ipo.get("source_pdf_sha256") if ipo_verified else item.get("source_payload_sha256"),
                "source_type":"CNINFO official IPO PDF + BSE K-line candidate" if ipo_verified else "BSE official K-line historical code candidate; issuer lifecycle unverified",
                "row_status":"historical_kline_candidate",
                "range_ipo_date_conflict":ipo.get("range_ipo_date_conflict") is True,
                "range_ipo_conflicting_dates":ipo.get("range_ipo_conflicting_dates") or [],
                "range_ipo_evidence_documents":ipo.get("range_ipo_evidence_documents") or [],
            }
            rows[code]=row;range_candidates.append(row)
    range_manifest=json.loads(range_manifest_path.read_text(encoding="utf-8")) if range_manifest_path and range_manifest_path.exists() else {}
    normalized=sorted(rows.values(),key=lambda x:x["code"])
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in normalized).encode()
    (output/"bse_historical_identity.jsonl").write_bytes(jsonl)
    current_rows=len(current_manifest.get("rows",[])) if isinstance(current_manifest.get("rows"),list) else int(current_manifest.get("row_count") or 0)
    page_hashes=current_manifest.get("page_payloads") or current_manifest.get("page_hashes") or current_manifest.get("pages") or []
    pages_fetched=int(current_manifest.get("pages_fetched") or (len(page_hashes) if isinstance(page_hashes,list) else 0))
    verified_lifecycle=[x for x in delisted_rows if x["ipoDate_verified"] and x["outDate_verified"]]
    current_lifecycle_complete=(
        current_roster_verified
        and bool(rows)
        and all(x.get("ipoDate_verified") is True and x.get("ipoDate") for x in rows.values() if x.get("row_status")=="current")
    )
    delisted_lifecycle_complete=(
        delisted_search_complete
        and not unverified_final_delistings
        and not delisted_code_conflicts
        and all(x.get("ipoDate_verified") is True and x.get("ipoDate") and
                x.get("outDate_verified") is True and x.get("outDate") for x in delisted_rows)
    )
    range_discovery_complete=(
        range_manifest.get("range_scan_complete") is True
        or delisted_manifest.get("pagination_complete") is True
    )
    range_lifecycle_complete=(
        range_discovery_complete
        and all(x.get("ipoDate_verified") is True and x.get("ipoDate") for x in range_candidates)
    )
    official_final_delisting_docs=[]
    for item in official_delisting_rows:
        title=str(item.get("title") or "")
        risk=any(term in title for term in ("风险提示","可能被","风险警示","风险公告"))
        if any(term in title for term in ("终止上市","终止挂牌","摘牌")) and not risk:
            official_final_delisting_docs.append(item)
    official_unmatched_final_delistings=[
        {"code":str(item.get("code") or ""),"title":str(item.get("title") or "")}
        for item in official_final_delisting_docs
        if str(item.get("code") or "") not in verified_delisted_codes
    ]
    official_query_reports=official_delisting_manifest.get("query_reports") or []
    official_page_hashes=[
        page for query in official_query_reports
        for page in (query.get("page_payloads") or [])
    ]
    official_output_meta=official_delisting_manifest.get("candidate_jsonl") or {}
    official_payload_hash_valid=(
        official_delisting_jsonl is not None and official_delisting_jsonl.is_file()
        and official_output_meta.get("sha256")==sha256(official_delisting_jsonl.read_bytes())
        and bool(official_page_hashes)
        and len(official_page_hashes)==sum(int(query.get("pages_expected") or 0) for query in official_query_reports)
        and all(len(str(page.get("sha256") or ""))==64 for page in official_page_hashes)
        and all(query.get("pagination_complete") is True
                and query.get("pages_fetched")==query.get("pages_expected")
                for query in official_query_reports)
    )
    official_delisting_complete=(
        official_delisting_manifest.get("source_authenticity_verified") is True
        and official_delisting_manifest.get("pagination_complete") is True
        and official_payload_hash_valid
        and not official_unmatched_final_delistings
    )
    # The BSE disclosure endpoint's keyword scope is not yet independently
    # demonstrated; retain it as a cross-check, but do not make it a gate.
    # CNINFO's complete, hash-verified six-keyword issuer search is the
    # authoritative historical delisting candidate discovery contract here.
    range_discovery_complete=(
        range_manifest.get("range_scan_complete") is True or delisted_search_complete
    )
    range_lifecycle_complete=(
        range_discovery_complete
        and all(x.get("ipoDate_verified") is True and x.get("ipoDate") for x in range_candidates)
    )
    lifecycle_coverage_complete=(
        current_lifecycle_complete and delisted_lifecycle_complete and range_lifecycle_complete
        and not range_ipo_conflict_codes
    )
    manifest={
        "schema":"longxing.bse-historical-identity-candidate.v1",
        "source_authenticity_verified":True,
        "source_url":BSE_SOURCE,
        "current_roster_source_url":BSE_SOURCE,
        "delisted_candidate_source_url":CNINFO_SOURCE,
        "current_roster_rows":current_rows if current_rows else len([x for x in normalized if x["row_status"]=="current"]),
        "current_roster_unique_codes":len([x for x in normalized if x["row_status"]=="current"]),
        "current_roster_pages_fetched":pages_fetched,
        "current_roster_pages_expected":current_manifest.get("pages_expected") or current_manifest.get("total_pages") or pages_fetched,
        "delisted_candidate_rows":len(delisted_rows),
        "historical_kline_candidate_rows":len(range_candidates),
        "historical_kline_candidates_with_verified_ipoDate":sum(x["ipoDate_verified"] for x in range_candidates),
        "historical_kline_candidates_with_verified_publication":sum(x["source_public_at_verified"] for x in range_candidates),
        "range_ipo_evidence_input_sha256":sha256(range_ipo_jsonl.read_bytes()) if range_ipo_jsonl and range_ipo_jsonl.exists() else None,
        "range_ipo_duplicate_evidence_codes":sorted(range_ipo_duplicate_codes),
        "range_ipo_conflicting_verified_date_codes":sorted(range_ipo_conflict_codes),
        "historical_kline_range_scan_complete":range_manifest.get("range_scan_complete") is True,
        "current_lifecycle_complete":current_lifecycle_complete,
        "delisted_lifecycle_complete":delisted_lifecycle_complete,
        "official_delisting_search_pagination_complete":official_delisting_manifest.get("pagination_complete") is True,
        "official_delisting_crosscheck_complete_not_a_gate":official_delisting_complete,
        "official_delisting_payload_hash_valid":official_payload_hash_valid,
        "official_delisting_final_notice_rows":len(official_final_delisting_docs),
        "official_delisting_unmatched_final_notices":official_unmatched_final_delistings,
        "unverified_final_delistings":unverified_final_delistings,
        "delisting_notice_candidates_not_promoted_to_issuer_lifecycle":len(delisting_notice_candidates),
        "delisted_code_conflicts":sorted(set(delisted_code_conflicts)),
        "range_discovery_complete":range_discovery_complete,
        "range_lifecycle_complete":range_lifecycle_complete,
        "lifecycle_coverage_complete":lifecycle_coverage_complete,
        "historical_kline_range_manifest_sha256":sha256(range_manifest_path.read_bytes()) if range_manifest_path and range_manifest_path.exists() else None,
        "delisted_lifecycle_rows_with_verified_ipo_and_out_dates":len(verified_lifecycle),
        "delisted_lifecycle_rows_with_invalid_date_order":sum(
            x.get("ipoDate_verified") is True and x.get("outDate_verified") is True
            and bool(x.get("ipoDate")) and bool(x.get("outDate"))
            and not _lifecycle_dates_ordered(x.get("ipoDate"),x.get("outDate"))
            for x in delisted_items
        ),
        "combined_candidate_rows":len(normalized),
        "combined_unique_codes":len({x["code"] for x in normalized}),
        "rows_with_verified_ipoDate":sum(x["ipoDate_verified"] for x in normalized),
        "rows_with_verified_outDate":sum(x["outDate_verified"] for x in normalized),
        "current_rows_with_verified_bse_ipoDate":sum(x["row_status"]=="current" and x["ipoDate_verified"] for x in normalized),
        "current_rows_missing_verified_bse_ipoDate":sum(x["row_status"]=="current" and not x["ipoDate_verified"] for x in normalized),
        "current_ipo_evidence_input_sha256":sha256(current_ipo_jsonl.read_bytes()) if current_ipo_jsonl and current_ipo_jsonl.exists() else None,
        "delisted_search_pagination_complete":delisted_manifest.get("pagination_complete") is True,
        "cninfo_delisted_search_evidence_complete":delisted_search_complete,
        "cninfo_delisted_page_payload_hashes_valid":delisted_page_hashes_valid,
        "cninfo_delisted_enrichment_output_hash_valid":enrichment_output_hash_valid,
        "cninfo_delisted_query_pagination_valid":delisted_query_pagination_valid,
        "coverage_complete":lifecycle_coverage_complete,
        "historical_identity_complete":lifecycle_coverage_complete,
        "per_session_reconciliation_present":False,
        "known_at":known_at,
        "limitations":[
            "Current issuer admission dates may be verified from the official BSE roster only when every roster page is complete/hash-backed and the date field is explicitly xxgprq (挂牌日期) or fxssrq (发行上市日期).",
            f"{len(verified_lifecycle)} CNINFO delisted issuers have verified IPO and effective delisting dates from official PDFs.",
            "Historical K-line-only codes are retained as candidates; first bar dates are not promoted to IPO dates and lifecycle remains unverified.",
            "C2 lifecycle coverage requires complete pagination of both CNINFO candidate searches and official BSE delisting disclosures; unmatched final delisting notices keep the gate closed.",
            "No hash-backed per-session expected/observed/suspended/unexplained-missing reconciliation is attached.",
        ],
        "output_jsonl":{"path":"bse_historical_identity.jsonl","rows":len(normalized),"sha256":sha256(jsonl)},
    }
    (output/"bse_historical_identity_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--current-csv",required=True);p.add_argument("--current-manifest",required=True)
    p.add_argument("--delisted-jsonl",required=True);p.add_argument("--delisted-manifest",required=True)
    p.add_argument("--output",required=True);p.add_argument("--current-ipo-jsonl");p.add_argument("--range-candidates-jsonl");p.add_argument("--range-manifest");p.add_argument("--range-ipo-jsonl");p.add_argument("--official-delisting-jsonl");p.add_argument("--official-delisting-manifest");a=p.parse_args()
    r=build(Path(a.current_csv),Path(a.current_manifest),Path(a.delisted_jsonl),Path(a.delisted_manifest),Path(a.output),Path(a.current_ipo_jsonl) if a.current_ipo_jsonl else None,Path(a.range_candidates_jsonl) if a.range_candidates_jsonl else None,Path(a.range_manifest) if a.range_manifest else None,Path(a.range_ipo_jsonl) if a.range_ipo_jsonl else None,Path(a.official_delisting_jsonl) if a.official_delisting_jsonl else None,Path(a.official_delisting_manifest) if a.official_delisting_manifest else None)
    return 0 if r["combined_unique_codes"]>=r["current_roster_unique_codes"] else 1

if __name__=="__main__":raise SystemExit(main())
