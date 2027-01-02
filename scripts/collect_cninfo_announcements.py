#!/usr/bin/env python3
"""Archive original CNINFO announcement PDFs with source and PIT provenance.

This collector stores source metadata and original PDF bytes. It does not infer
that an absent result means no announcement; every queried month/market is
recorded, and incomplete/failed pages keep coverage_complete=false.
"""
from __future__ import annotations
import argparse, hashlib, json, os, random, time, shutil
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
BASE = "https://static.cninfo.com.cn/"
UA = "Mozilla/5.0 (compatible; LongXingResearch/1.0)"
MARKETS = ("sz", "sh", "bj")
MARKET_COLUMNS = {"sz": "szse", "sh": "sse", "bj": "bjse"}

def request_bytes(url, data=None, timeout=45, attempts=5):
    last = None
    for n in range(attempts):
        try:
            headers = {"User-Agent": UA, "Accept": "application/json,application/pdf,*/*",
                       "Referer": "https://www.cninfo.com.cn/"}
            if data is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
            req = Request(url, data=data, headers=headers)
            with urlopen(req, timeout=timeout) as r:
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
                return r.read()
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
            last = exc
            if n + 1 < attempts:
                time.sleep(min(2 ** n + random.random(), 20))
    raise RuntimeError(f"request failed after {attempts} attempts: {last}")

def month_ranges(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        lo = max(start, date(y, m, 1))
        hi = min(end, date(y + (m == 12), (m % 12) + 1, 1).fromordinal(
            date(y + (m == 12), (m % 12) + 1, 1).toordinal() - 1))
        yield lo, hi
        if m == 12: y, m = y + 1, 1
        else: m += 1

def has_more_pages(rows, total_pages=None, page=None, page_size=None):
    # Ignore totalpages and short non-empty pages; only an empty page terminates.
    return bool(rows)


def mark_bounded_page_limit(window_record):
    """Record an intentional page cap as resumable partial coverage, not a source error."""
    window_record["bounded_limit_reached"] = True
    window_record["complete"] = False
    return window_record


def prepare_window_checkpoint(window_record, page_size):
    """Never resume a page number under a different pagination size."""
    previous_page_size = window_record.get("page_size")
    next_page = int(window_record.get("next_page", 1))
    changed = previous_page_size != page_size
    legacy_unbound = previous_page_size is None and next_page > 1
    if window_record.get("complete") is not True and (changed or legacy_unbound):
        window_record["next_page"] = 1
        window_record["pages_ok"] = 0
        window_record["records_seen"] = 0
        window_record["checkpoint_reset_reason"] = (
            "page_size_changed" if previous_page_size is not None else "legacy_checkpoint_missing_page_size"
        )
    window_record["page_size"] = page_size
    return changed or legacy_unbound


CNINFO_TZ = timezone(timedelta(hours=8))

def parse_cninfo_publication_timestamp(value):
    if isinstance(value, int) and not isinstance(value, bool):
        try: return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError): return None
    raw=str(value or "").strip()
    if raw.isdigit() and len(raw)==13:
        try: return datetime.fromtimestamp(int(raw)/1000, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError): return None
    if ":" not in raw: return None
    try: parsed=datetime.fromisoformat(raw.replace("Z","+00:00"))
    except ValueError: return None
    if parsed.tzinfo is None: parsed=parsed.replace(tzinfo=CNINFO_TZ)
    return parsed.astimezone(CNINFO_TZ).isoformat()

def pit_fields(source_timestamp):
    source_public_at=parse_cninfo_publication_timestamp(source_timestamp)
    return {
        "source_publish_timestamp": source_timestamp,
        "source_public_at": source_public_at or "UNKNOWN",
        "first_public_at": source_public_at,
        "known_at": None,
        "time_semantics_verified": bool(source_public_at),
    }


def query_page(market, lo, hi, page, page_size):
    fields = {
        "column": MARKET_COLUMNS[market], "tabName": "fulltext", "pageNum": str(page),
        "pageSize": str(page_size), "columnTitle": "历史公告查询",
        "plate": "", "stock": "", "searchkey": "", "secid": "",
        "category": "", "trade": "",
        "seDate": f"{lo.isoformat()}~{hi.isoformat()}",
        "sortName": "公告时间", "sortType": "desc",
    }
    raw = request_bytes(API + "?" + urlencode({"random": str(random.random())}),
                        urlencode(fields).encode("utf-8"))
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"unexpected CNINFO schema: {type(payload)}")
    announcements = payload.get("announcements")
    total_records = payload.get("totalRecord", payload.get("totalRecordNum"))
    total_pages = payload.get("totalpages")
    # CNINFO's documented zero-result shape is null + zero totals.
    # Treat only that exact shape as an unverified empty page; other nulls remain errors.
    if announcements is None and str(total_records) == "0" and str(total_pages) == "0":
        announcements = []
    if not isinstance(announcements, list):
        raise RuntimeError(f"unexpected CNINFO announcements field: {type(announcements).__name__}")
    payload["announcements"] = announcements
    return payload

# Archive records are revalidated before their checkpoint state is trusted.
def validate_archived_pdf_records(root: Path, records):
    """Return durable, hash-valid PDF records and records requiring source re-fetch."""
    root = root.resolve()
    valid, invalid = [], []
    for record in records:
        if not isinstance(record, dict):
            invalid.append({"record": record, "reason": "record is not an object"})
            continue
        if record.get("announcementId") in (None, ""):
            invalid.append({"record": record, "reason": "announcementId missing"})
            continue
        relative = record.get("pdf_path")
        target = (root / relative).resolve() if isinstance(relative, str) and relative else None
        if target is None or root not in target.parents:
            invalid.append({"record": record, "reason": "PDF path missing or escapes archive root"})
            continue
        try:
            body = target.read_bytes()
        except OSError:
            invalid.append({"record": record, "reason": "PDF file missing or unreadable"})
            continue
        actual = hashlib.sha256(body).hexdigest()
        if not body.startswith(b"%PDF") or actual != record.get("sha256"):
            invalid.append({"record": record, "reason": "PDF signature or SHA-256 mismatch"})
            continue
        valid.append(record)
    return valid, invalid

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start-date", required=True)
    p.add_argument("--end-date", required=True)
    p.add_argument("--markets", default="sz,sh,bj")
    p.add_argument("--output", default="cninfo-announcements")
    p.add_argument("--page-size", type=int, default=30)
    p.add_argument("--max-pages", type=int, default=10000)
    p.add_argument("--delay", type=float, default=0.35)
    p.add_argument("--contract-artifact-root", default=None)
    a = p.parse_args()
    start, end = date.fromisoformat(a.start_date), date.fromisoformat(a.end_date)
    if start > end or not 1 <= a.page_size <= 100 or a.max_pages < 1:
        raise SystemExit("invalid date range/page settings")
    markets = [x.strip() for x in a.markets.split(",") if x.strip()]
    if not markets or any(x not in MARKETS for x in markets):
        raise SystemExit("markets must be a comma-separated subset of sz,sh,bj")
    root = Path(a.output); pdf_dir = root / "pdf"; pdf_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "manifest.json"
    checkpoint_path = root / "checkpoint.json"
    checkpoint_state = json.loads(checkpoint_path.read_text("utf-8")) if checkpoint_path.exists() else {
        "schema_version": 1, "completed_pages": [], "attempted_task_ids": [],
        "in_progress_task": None, "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    checkpoint_state.setdefault("completed_pages", [])
    checkpoint_state.setdefault("attempted_task_ids", [])
    manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {
        "schema_version": 1, "source": "CNINFO", "source_api": API,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "queried_windows": [], "records": [], "errors": [], "strict_pit_ready": False}
    valid_records, invalid_records = validate_archived_pdf_records(root, manifest["records"])
    if invalid_records:
        manifest["records"] = valid_records
        # Completed pages cannot be trusted if any archived PDF is missing or altered.
        # Re-scan recorded windows; valid PDFs remain and are skipped by announcement ID.
        for window_record in manifest["queried_windows"]:
            window_record["complete"] = False
            window_record["next_page"] = 1
            window_record["pages_ok"] = 0
            window_record["records_seen"] = 0
        for invalid in invalid_records:
            record = invalid["record"]
            announcement_id = record.get("announcementId") if isinstance(record, dict) else None
            if announcement_id not in (None, ""):
                error_key = f"pdf:{announcement_id}"
                if not any(e.get("error_key") == error_key and e.get("resolved") is not True for e in manifest["errors"]):
                    manifest["errors"].append({
                        "error_key": error_key, "resolved": False,
                        "announcementId": str(announcement_id),
                        "error": f"archived PDF integrity check failed: {invalid['reason']}",
                    })
    known = {str(x["announcementId"]) for x in manifest["records"]}
    windows_by_key = {(x["market"], x["start"], x["end"]): x for x in manifest["queried_windows"]}
    for market in markets:
        for lo, hi in month_ranges(start, end):
            window = (market, lo.isoformat(), hi.isoformat())
            window_record = windows_by_key.get(window)
            if window_record and window_record.get("complete") is True:
                continue
            if window_record is None:
                window_record = {"market": market, "start": window[1], "end": window[2],
                                 "page_size": a.page_size, "pages_ok": 0, "records_seen": 0,
                                 "next_page": 1, "unique_announcement_ids": [], "complete": False}
                manifest["queried_windows"].append(window_record)
                windows_by_key[window] = window_record
            try:
                prepare_window_checkpoint(window_record, a.page_size)
                page = int(window_record.get("next_page", 1))
                while page <= a.max_pages:
                    page_task_id=f"{market}|{lo.isoformat()}|{hi.isoformat()}|{page}|{a.page_size}"
                    checkpoint_state["in_progress_task"]={"task_id":page_task_id,"market":market,
                        "start":lo.isoformat(),"end":hi.isoformat(),"page":page}
                    checkpoint_state["updated_at"]=datetime.now(timezone.utc).isoformat()
                    checkpoint_path.write_text(json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+"\n","utf-8")
                    with checkpoint_path.open("rb") as checkpoint_handle: os.fsync(checkpoint_handle.fileno())
                    pause=float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS","0") or 0)
                    if pause>0: time.sleep(min(pause,30))
                    payload = query_page(market, lo, hi, page, a.page_size)
                    query_error_key = f"query:{market}:{lo}:{hi}:{page}"
                    for old_error in manifest["errors"]:
                        if old_error.get("error_key") == query_error_key:
                            old_error["resolved"] = True
                    rows = payload["announcements"]
                    total_pages = int(payload.get("totalpages") or 0)
                    window_record["pages_ok"] += 1
                    window_record["records_seen"] += len(rows)
                    page_failed = False
                    window_ids = set(window_record.get("unique_announcement_ids", []))
                    for item in rows:
                        aid = str(item.get("announcementId") or "").strip()
                        if not aid:
                            page_failed = True
                            manifest["errors"].append({"error_key": f"missing-id:{market}:{lo}:{page}", "resolved": False, "window": window, "page": page, "error": "missing announcementId"})
                            continue
                        window_ids.add(aid)
                        if aid in known:
                            continue
                        relative = str(item.get("adjunctUrl") or "").lstrip("/")
                        if not relative:
                            page_failed = True
                            manifest["errors"].append({"error_key": f"pdf:{aid}", "resolved": False, "announcementId": aid, "window": window, "page": page, "error": "missing adjunctUrl"})
                            continue
                        pdf_url = BASE + relative
                        try:
                            body = request_bytes(pdf_url, timeout=60)
                            if not body.startswith(b"%PDF"):
                                raise RuntimeError("downloaded content is not a PDF")
                            digest = hashlib.sha256(body).hexdigest()
                            name = f"{aid}_{digest[:12]}.pdf"
                            (pdf_dir / name).write_bytes(body)
                            published = item.get("announcementTime") or item.get("announcementTimeStr")
                            captured_at = datetime.now(timezone.utc).isoformat()
                            pit = pit_fields(published)
                            manifest["records"].append({
                                "announcementId": aid, "secCode": item.get("secCode"),
                                "secName": item.get("secName"), "title": item.get("announcementTitle"),
                                "publish_time_raw": published,
                                **pit,
                                "known_at": captured_at,
                                "captured_at": captured_at,
                                "pdf_path": f"pdf/{name}", "pdf_url": pdf_url,
                                "sha256": digest, "bytes": len(body), "source": "CNINFO"})
                            known.add(aid)
                            for old_error in manifest["errors"]:
                                if old_error.get("error_key") == f"pdf:{aid}":
                                    old_error["resolved"] = True
                        except Exception as exc:
                            page_failed = True
                            manifest["errors"].append({"error_key": f"pdf:{aid}", "resolved": False, "announcementId": aid, "url": pdf_url, "window": window, "page": page, "error": str(exc)})
                    window_record["unique_announcement_ids"] = sorted(window_ids)
                    checkpoint_state["attempted_task_ids"]=sorted(set(checkpoint_state.get("attempted_task_ids",[]))|{page_task_id})
                    if not page_failed:
                        checkpoint_state["completed_pages"]=sorted(set(checkpoint_state.get("completed_pages",[]))|{page_task_id})
                    checkpoint_state["in_progress_task"]=None
                    checkpoint_state["last_attempt"]={"task_id":page_task_id,"status":"partial" if page_failed else "acquired"}
                    checkpoint_state["updated_at"]=datetime.now(timezone.utc).isoformat()
                    checkpoint_path.write_text(json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+"\n","utf-8")
                    with checkpoint_path.open("rb") as checkpoint_handle: os.fsync(checkpoint_handle.fileno())
                    if not has_more_pages(rows, total_pages, page, a.page_size):
                        total_record_raw = payload.get("totalRecord", payload.get("totalRecordNum"))
                        total_record = int(total_record_raw) if total_record_raw is not None else -1
                        window_has_errors = any(e.get("window") == window and e.get("resolved") is not True for e in manifest["errors"])
                        window_record["complete"] = total_record >= 0 and len(window_ids) == total_record and not window_has_errors
                        window_record["terminal_empty_page_seen"] = True
                        for old_error in manifest["errors"]:
                            if old_error.get("error_key") == f"max-pages:{market}:{lo}:{hi}":
                                old_error["resolved"] = True
                        break
                    if page_failed:
                        window_record["next_page"] = page
                        tmp = manifest_path.with_suffix(".tmp")
                        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
                        tmp.replace(manifest_path)
                        break
                    page += 1
                    window_record["next_page"] = page
                    tmp = manifest_path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
                    tmp.replace(manifest_path)
                    time.sleep(a.delay)
                if page > a.max_pages:
                    mark_bounded_page_limit(window_record)
            except Exception as exc:
                error_page = int(window_record.get("next_page", 1))
                manifest["errors"].append({"error_key": f"query:{market}:{lo}:{hi}:{error_page}", "resolved": False, "window": window, "page": error_page, "error": str(exc)})
            manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
            manifest["strict_pit_ready"] = False
            manifest["coverage_complete"] = bool(manifest["queried_windows"]) and all(
                x["complete"] for x in manifest["queried_windows"]) and not any(e.get("resolved") is not True for e in manifest["errors"])
            tmp = manifest_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
            tmp.replace(manifest_path)
            print(json.dumps({"market": market, "window": f"{lo}~{hi}",
                              "pages": window_record["pages_ok"],
                              "seen": window_record["records_seen"],
                              "coverage_complete": manifest["coverage_complete"]}), flush=True)
    if a.contract_artifact_root:
        contract_root=Path(a.contract_artifact_root)/"announcement_fulltext_pdf_archive"
        (contract_root/"task-evidence").mkdir(parents=True,exist_ok=True)
        (contract_root/"pdf").mkdir(exist_ok=True)
        normalized_rows=[]
        raw_rows=[]
        for source_record in manifest.get("records",[]):
            aid=str(source_record.get("announcementId") or "").strip()
            if not aid:
                continue
            row=dict(source_record)
            row.update({
                "dataset_id":"announcement_fulltext_pdf_archive",
                "source_record_id":f"announcement_fulltext_pdf_archive:{aid}",
                "announcement_id":aid,
                "report_period":"UNKNOWN",
                "source_public_at":source_record.get("source_public_at") or "UNKNOWN",
                "first_public_at":source_record.get("first_public_at"),
                "known_at":source_record.get("known_at") or source_record.get("captured_at"),
                "observed_at":source_record.get("captured_at"),
            })
            source_pdf=root/str(source_record.get("pdf_path") or "")
            if source_pdf.is_file():
                target=contract_root/"pdf"/source_pdf.name
                shutil.copyfile(source_pdf,target)
                row["pdf_path"]=f"pdf/{target.name}"
            normalized_rows.append(row)
            raw_rows.append({
                "dataset_id":"announcement_fulltext_pdf_archive",
                "source_record_id":row["source_record_id"],
                "source_record":source_record,
                "source_url":API,
                "source_publish_timestamp":source_record.get("source_publish_timestamp"),
                "source_public_at_normalized":source_record.get("source_public_at"),
            })
        raw_path=contract_root/"raw.jsonl"
        normalized_path=contract_root/"normalized.jsonl"
        package_checkpoint_path=contract_root/"checkpoint.json"
        def durable_text(path,value):
            with path.open("w",encoding="utf-8") as handle:
                handle.write(value); handle.flush(); os.fsync(handle.fileno())
        durable_text(raw_path,"".join(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n" for row in raw_rows))
        raw_hashes={}
        for raw_line in raw_path.read_bytes().splitlines(keepends=True):
            if not raw_line.strip(): continue
            raw_record=json.loads(raw_line)
            raw_hashes[raw_record["source_record_id"]]=hashlib.sha256(raw_line).hexdigest()
        row_evidence_dir=contract_root/"row-evidence"
        row_evidence_dir.mkdir(parents=True,exist_ok=True)
        for row in normalized_rows:
            record_id=row["source_record_id"]
            raw_hash=raw_hashes[record_id]
            known_name="known-at-"+hashlib.sha256(record_id.encode()).hexdigest()[:20]+".json"
            known_path=row_evidence_dir/known_name
            durable_text(known_path,json.dumps({"source_url":API,"source_record_id":record_id,
                "known_at":row["known_at"],"raw_record_sha256":raw_hash},ensure_ascii=False,indent=2)+"\n")
            row["known_at_evidence"]={"path":f"row-evidence/{known_name}",
                "sha256":hashlib.sha256(known_path.read_bytes()).hexdigest()}
            if row.get("source_public_at") not in (None,"","UNKNOWN"):
                public_name="source-public-"+hashlib.sha256(record_id.encode()).hexdigest()[:20]+".json"
                public_path=row_evidence_dir/public_name
                durable_text(public_path,json.dumps({"source_url":API,"source_record_id":record_id,
                    "source_public_at":row["source_public_at"],
                    "raw_timestamp_field":"source_public_at_normalized",
                    "raw_record_sha256":raw_hash},ensure_ascii=False,indent=2)+"\n")
                row["source_public_at_evidence"]={"path":f"row-evidence/{public_name}",
                    "sha256":hashlib.sha256(public_path.read_bytes()).hexdigest()}
        durable_text(normalized_path,"".join(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n" for row in normalized_rows))
        durable_text(package_checkpoint_path,json.dumps(checkpoint_state,ensure_ascii=False,indent=2)+"\n")
        task_manifest=[]
        for index,window in enumerate(manifest.get("queried_windows",[]),1):
            evidence_path=contract_root/"task-evidence"/f"window-{index:04d}.json"
            evidence_payload={"source_url":API,"dataset_id":"announcement_fulltext_pdf_archive",
                              "window":window,"source_manifest_sha256":hashlib.sha256(manifest_path.read_bytes()).hexdigest()}
            durable_text(evidence_path,json.dumps(evidence_payload,ensure_ascii=False,indent=2)+"\n")
            task_manifest.append({
                "dataset_id":"announcement_fulltext_pdf_archive",
                "market":window.get("market"),"start":window.get("start"),"end":window.get("end"),
                "status":"completed" if window.get("complete") is True else "partial_pages_pending",
                "pages_ok":window.get("pages_ok",0),"next_page":window.get("next_page",1),
                "resumed":window.get("resumed",False),
                "evidence":{"path":f"task-evidence/{evidence_path.name}",
                            "sha256":hashlib.sha256(evidence_path.read_bytes()).hexdigest()}
            })
        expected_rows=[]
        for record in manifest.get("records",[]):
            aid=str(record.get("announcementId") or "").strip()
            if not aid: continue
            published=record.get("source_public_at")
            year=int(str(published)[:4]) if published and str(published)[:4].isdigit() else int(str(a.start_date)[:4])
            expected_rows.append({"unit_id":aid,"year":year,"entity_id":str(record.get("secCode") or "UNKNOWN")})
        for error in manifest.get("errors",[]):
            aid=str(error.get("announcementId") or "").strip()
            if aid and not any(row["unit_id"]==aid for row in expected_rows):
                expected_rows.append({"unit_id":aid,"year":int(str(a.start_date)[:4]),"entity_id":"UNKNOWN"})
        observed_ids={str(record.get("announcementId")) for record in manifest.get("records",[])}
        observed_rows=[row for row in expected_rows if row["unit_id"] in observed_ids]
        expected_units_path=contract_root/"expected-units.jsonl"
        observed_units_path=contract_root/"observed-units.jsonl"
        durable_text(expected_units_path,"".join(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n" for row in expected_rows))
        durable_text(observed_units_path,"".join(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n" for row in observed_rows))
        universe_snapshot_path=contract_root/"universe-source-snapshot.json"
        durable_text(universe_snapshot_path,json.dumps({
            "snapshot_schema":"longxing.official-universe-snapshot.v1",
            "source_url":API,"captured_at":datetime.now(timezone.utc).isoformat(),
            "scope":"bounded CNINFO query result set only; not a full historical announcement universe",
            "units":expected_rows,
        },ensure_ascii=False,indent=2)+"\n")
        coverage_evidence_path=contract_root/"coverage-evidence.json"
        durable_text(coverage_evidence_path,json.dumps({
            "coverage_schema":"longxing.coverage-reconciliation.v1","method":"cursor",
            "requested_start":a.start_date,"requested_end":a.end_date,
            "expected_units":len(expected_rows),"observed_units":len(observed_rows),
            "missing_units":len(expected_rows)-len(observed_rows),
            "expected_units_file":"expected-units.jsonl","observed_units_file":"observed-units.jsonl",
            "universe_source_snapshot":"universe-source-snapshot.json","source_url":API,
            "limitations":["Reconciliation is limited to returned CNINFO pages within the requested date range.",
                           "A bounded date range does not establish full-history coverage.",
                           "At least two years and two distinct issuers are required for full acceptance."]
        },ensure_ascii=False,indent=2)+"\n")
        shutil.copyfile(Path(__file__),contract_root/"collector.py")
        package_manifest={
            "schema":"longxing.collector-contract.v2","contract_version":"v2",
            "dataset_id":"announcement_fulltext_pdf_archive","acceptance_tier":"T1_CORE_FACTS",
            "run_id":os.environ.get("GITHUB_RUN_ID"),
            "collector_entrypoint":{"path":"collector.py","sha256":hashlib.sha256((contract_root/"collector.py").read_bytes()).hexdigest()},
            "created_at":manifest.get("updated_at") or manifest.get("created_at"),
            "source":{"name":"CNINFO","version":"historical announcement query + original static PDF archive"},
            "parameters":{"start":a.start_date,"end":a.end_date,"markets":markets,
                          "page_size":a.page_size,"max_pages":a.max_pages},
            "time_window":{"start":a.start_date,"end":a.end_date},
            "tasks":task_manifest,
            "counts":{"failed":sum(e.get("error")!="max-pages reached" for e in manifest.get("errors",[])),
                      "partial":sum(t.get("status")=="partial_pages_pending" for t in task_manifest),
                      "empty_unverified":sum(t.get("status")=="empty_unverified" for t in task_manifest),
                      "duplicate_primary_keys":0},
            "coverage":{"complete":False,"requested_window_complete":bool(manifest.get("coverage_complete")),
                        "universe":"CNINFO announcement IDs returned for each requested market-month window",
                        "evidence":[{"path":"coverage-evidence.json","sha256":hashlib.sha256(coverage_evidence_path.read_bytes()).hexdigest()}],
                        "limitations":["This run is bounded to the requested date range and markets.",
                                       "Full historical announcement universe coverage is not established.",
                                       "Coverage is complete only when every requested market-month window reconciles to CNINFO totalRecord and all PDFs are hash-valid."]},
            "pagination":{"mode":"cursor","pages_fetched":sum(int(x.get("pages_ok",0)) for x in manifest.get("queried_windows",[])),
                          "resumed":any(int(x.get("next_page",1))>1 for x in manifest.get("queried_windows",[])),
                          "resume_verified":False,
                          "checkpoint":{"path":"checkpoint.json","sha256":hashlib.sha256(package_checkpoint_path.read_bytes()).hexdigest()}},
            "files":{"raw":{"path":"raw.jsonl","sha256":hashlib.sha256(raw_path.read_bytes()).hexdigest()},
                     "normalized":{"path":"normalized.jsonl","sha256":hashlib.sha256(normalized_path.read_bytes()).hexdigest()}},
            "tests":{"unit_tests_passed":os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1",
                     "unit_test_run_id":os.environ.get("GITHUB_RUN_ID") if os.environ.get("COLLECTOR_UNIT_TESTS_PASSED")=="1" else None,
                     "live_api_passed":bool(normalized_rows) and not any(e.get("error")!="max-pages reached" for e in manifest.get("errors",[])),
                     "live_run_id":os.environ.get("GITHUB_RUN_ID"),
                     "forced_kill_resume_passed":False},
            "primary_key_fields":["dataset_id","announcement_id"],
            "strict_pit_ready":bool(normalized_rows) and all(
                row.get("source_public_at") not in (None,"","UNKNOWN")
                and row.get("source_public_at_evidence")
                and row.get("known_at_evidence") for row in normalized_rows
            )
        }
        durable_text(contract_root/"manifest.json",json.dumps(package_manifest,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"records": len(manifest["records"]), "windows": len(manifest["queried_windows"]),
                      "errors": len(manifest["errors"]), "coverage_complete": manifest["coverage_complete"],
                      "manifest": str(manifest_path)}, ensure_ascii=False))
    raise SystemExit(0 if manifest["coverage_complete"] else 2)

if __name__ == "__main__":
    main()
