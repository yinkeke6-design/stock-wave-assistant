#!/usr/bin/env python3
"""Acquire official CNINFO disclosure candidates for historical BSE delistings.

This is a candidate-discovery probe, not a complete historical identity master:
announcement publication time is retained, while IPO/out dates stay UNKNOWN
unless the official source supplies an explicit effective date.
"""
from __future__ import annotations
import argparse, hashlib, html, json, re, socket, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENDPOINT = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
REFERER = "https://www.cninfo.com.cn/new/commonUrl?url=disclosure/list/notice"
KEYWORDS = ("终止上市暨摘牌", "终止上市并摘牌", "终止上市", "终止挂牌", "退市公告", "摘牌公告")
PAGE_SIZE = 30
# CNINFO silently wraps pageNum > 100 back to page 1 for broad searches.
# Partition broad historical searches by calendar year to keep every query bounded.
# The Beijing Stock Exchange began trading on 2021-11-15. Earlier CNINFO
# disclosure pages describe NEEQ-era history, not BSE issuer delistings.
DATE_WINDOWS = tuple(
    (
        "2021-11-15" if year == 2021 else f"{year}-01-01",
        f"{year}-12-31" if year < datetime.now().year else datetime.now().date().isoformat(),
    )
    for year in range(2021, datetime.now().year + 1)
)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": REFERER,
    "Accept": "application/json, text/plain, */*",
}

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def normalize_response_payload(payload: object) -> dict:
    """Normalize CNINFO empty-search shape without hiding malformed responses."""
    if not isinstance(payload, dict) or "announcements" not in payload:
        keys = sorted(payload) if isinstance(payload, dict) else type(payload).__name__
        raise ValueError(f"CNINFO response lacks announcements field; payload_keys={keys}")
    rows = payload.get("announcements")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        raise ValueError(f"CNINFO announcements is not a list: {type(rows).__name__}")
    normalized = dict(payload)
    normalized["announcements"] = rows
    if normalized.get("totalRecord") is None and normalized.get("totalRecordNum") is not None:
        normalized["totalRecord"] = normalized.get("totalRecordNum")
    return normalized


def request_page(keyword: str, page: int, start_date: str = "2000-01-01", end_date: str | None = None, attempts: int = 4) -> dict:
    params = {
        "pageNum": str(page), "pageSize": str(PAGE_SIZE), "column": "bj",
        "tabName": "fulltext", "stock": "", "searchkey": keyword,
        "seDate": f"{start_date}~{end_date or datetime.now().date().isoformat()}", "category": "", "isHLtitle": "true",
    }
    last = None
    for attempt in range(1, attempts + 1):
        try:
            req = Request(ENDPOINT + "?" + urlencode(params), headers=HEADERS, method="GET")
            # CNINFO endpoint expects POST form; build the same form as the official web UI.
            body = urlencode(params).encode("utf-8")
            req = Request(ENDPOINT, data=body, headers={**HEADERS,
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}, method="POST")
            with urlopen(req, timeout=25) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return normalize_response_payload(payload)
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
            if attempt < attempts:
                time.sleep(min(attempt * 2, 8))
    raise RuntimeError(f"CNINFO page {page} keyword={keyword!r} failed after {attempts} attempts: {last}")

def normalize_title(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", str(value or ""))).replace("\u3000", " ").strip()


def title_matches_search_keyword(keyword: str, title: str) -> bool:
    title=normalize_title(title)
    if keyword in title:
        return True
    if keyword in ("终止上市暨摘牌", "终止上市并摘牌"):
        return "终止上市" in title and "摘牌" in title
    if keyword == "退市公告":
        return "退市" in title and "公告" in title
    if keyword == "摘牌公告":
        return "摘牌" in title and "公告" in title
    return False


def is_bse_lifecycle_candidate_title(title: str) -> bool:
    normalized = normalize_title(title)
    # CNINFO's Beijing column also returns NEEQ-only delistings. They are not
    # BSE issuer lifecycle events and must not enter the BSE historical roster.
    if any(term in normalized for term in ("全国中小企业股份转让系统", "新三板", "股转系统")):
        return False
    # "公开摘牌方式收购" describes an M&A transaction, not a security delisting.
    if any(term in normalized for term in ("公开摘牌方式收购", "公开摘牌收购", "摘牌方式收购")):
        return False
    return any(term in normalized for term in ("终止上市", "终止挂牌", "摘牌", "退市"))


def publication_time(row: dict):
    raw = row.get("announcementTime")
    try:
        stamp = int(raw)
        if stamp <= 0:
            return None
        return datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None

def collect(output: Path, max_pages_per_keyword: int = 2) -> dict:
    """Acquire CNINFO candidates in year-bounded partitions with durable checkpoints."""
    output.mkdir(parents=True, exist_ok=True)
    page_dir = output / "raw-pages"
    page_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output / "checkpoint.json"
    candidates_path = output / "bse_delisted_candidates.jsonl"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    schema = "longxing.bse-delisted-cninfo-checkpoint.v2"
    # v1 checkpoints contain broad unbounded searches that can loop forever at
    # page 101. They are not valid pagination evidence for the partitioned v2 run.
    if checkpoint.get("schema") not in (None, schema):
        checkpoint = {}
    if checkpoint.get("search_keywords") not in (None, list(KEYWORDS)):
        checkpoint = {}
    expected_date_windows = [{"start": a, "end": b} for a, b in DATE_WINDOWS]
    if checkpoint.get("date_windows") not in (None, expected_date_windows):
        checkpoint = {}
    progress = checkpoint.get("keywords", {})
    candidates = {}
    if checkpoint.get("schema") == schema and candidates_path.exists():
        for line in candidates_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                candidates[(row["code"], row["announcement_id"])] = row
    page_hashes = list(checkpoint.get("page_payloads", []))
    errors = list(checkpoint.get("errors", []))
    query_reports = []

    def persist():
        rows = sorted(candidates.values(), key=lambda r: (r["code"], r["source_public_at"] or "", r["announcement_id"]))
        body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")
        tmp = candidates_path.with_suffix(".jsonl.tmp")
        tmp.write_bytes(body)
        tmp.replace(candidates_path)
        state = {
            "schema": schema,
            "search_keywords": list(KEYWORDS),
            "date_windows": [{"start": a, "end": b} for a, b in DATE_WINDOWS],
            "keywords": progress,
            "page_payloads": page_hashes,
            "errors": errors,
            "candidate_jsonl_sha256": sha256(body),
            "candidate_rows": len(rows),
        }
        raw = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        tmp_state = checkpoint_path.with_suffix(".json.tmp")
        tmp_state.write_bytes(raw)
        tmp_state.replace(checkpoint_path)

    for keyword_index, keyword in enumerate(KEYWORDS, 1):
        for start_date, end_date in DATE_WINDOWS:
            query_id = f"{keyword}|{start_date}~{end_date}"
            state = progress.get(query_id, {})
            if state.get("stalled") is not True:
                # A transient HTTP failure is retried from next_page on the next
                # workflow iteration. Clear only that query's old error before retry.
                errors = [
                    item for item in errors
                    if not (item.get("keyword") == keyword and item.get("date_range") == [start_date, end_date])
                ]
            if state.get("stalled") is True:
                query_reports.append({
                    "keyword": query_id, "search_keyword": keyword, "date_range": [start_date, end_date],
                    "reported_total": state.get("reported_total"), "rows_fetched": state.get("rows_fetched", 0),
                    "pages_fetched": state.get("pages_fetched", 0),
                    "reported_total_match": False, "terminated_by_short_page": False,
                    "pagination_complete": False, "resumed_from_checkpoint": True,
                    "keyword_scope_verified": state.get("keyword_scope_verified") is True,
                })
                continue
            page = int(state.get("next_page", 1))
            expected_total = state.get("reported_total")
            fetched = int(state.get("rows_fetched", 0))
            terminated = bool(state.get("terminated_by_short_page", False))
            title_keyword_hits = int(state.get("title_keyword_hits", 0))
            if state.get("complete") is True:
                query_reports.append({
                    "keyword": query_id, "search_keyword": keyword, "date_range": [start_date, end_date],
                    "reported_total": expected_total, "rows_fetched": fetched,
                    "pages_fetched": state.get("pages_fetched", 0),
                    "reported_total_match": expected_total is not None and fetched == expected_total,
                    "terminated_by_short_page": terminated, "pagination_complete": True,
                    "resumed_from_checkpoint": True,
                    "keyword_scope_verified": state.get("keyword_scope_verified") is True,
                })
                continue
            page_limit = min(100, page + max(1, max_pages_per_keyword) - 1)
            while page <= page_limit:
                try:
                    payload = request_page(keyword, page, start_date, end_date)
                except Exception as exc:
                    error_text = str(exc)
                    errors.append({"keyword": keyword, "date_range": [start_date, end_date], "page": page, "error": error_text})
                    # Persist the failed page and stop this run. A later workflow
                    # invocation can retry from this exact checkpoint; do not loop
                    # through the same unavailable endpoint for the full job timeout.
                    progress[query_id] = {
                        "next_page": page, "reported_total": expected_total,
                        "rows_fetched": fetched, "pages_fetched": int(state.get("pages_fetched", 0)),
                        "terminated_by_short_page": False, "complete": False,
                        "retryable_failure": True, "last_error": error_text,
                        "title_keyword_hits": title_keyword_hits,
                        "keyword_scope_verified": False,
                    }
                    persist()
                    break
                rows = payload.get("announcements") or []
                total = payload.get("totalRecord")
                if total is None:
                    total = payload.get("totalRecords")
                try:
                    total = int(total) if total is not None else None
                except (TypeError, ValueError):
                    total = None
                if expected_total is None:
                    expected_total = total
                elif total == 0 and not rows and expected_total is not None and fetched == expected_total:
                    # CNINFO sometimes resets totalRecord to zero on the first
                    # empty page after the exact reported result count has been
                    # fetched. Treat that response as the terminal page, not
                    # as a contradictory result-set mutation.
                    total = expected_total
                elif total is not None and expected_total is not None and total != expected_total:
                    errors.append({"keyword": keyword, "date_range": [start_date, end_date], "page": page,
                                   "error": f"CNINFO totalRecord changed {expected_total}->{total}"})
                    progress[query_id] = {
                        "next_page": page, "reported_total": expected_total,
                        "rows_fetched": fetched, "pages_fetched": page - 1,
                        "terminated_by_short_page": False, "complete": False,
                        "stalled": True, "title_keyword_hits": title_keyword_hits,
                        "keyword_scope_verified": False,
                    }
                    persist()
                    break
                raw_bytes = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
                digest = sha256(raw_bytes)
                prior_same_query = [item for item in page_hashes if item.get("keyword") == query_id]
                prior_same_keyword_other_windows = [
                    item for item in page_hashes
                    if item.get("search_keyword") == keyword
                    and int(item.get("page") or 0) == 1
                    and item.get("date_range") != [start_date, end_date]
                ]
                if page == 1 and any(
                    item.get("sha256") == digest and int(item.get("rows") or 0) > 0
                    for item in prior_same_keyword_other_windows
                ):
                    errors.append({"keyword": keyword, "date_range": [start_date, end_date], "page": page,
                                   "error": "CNINFO pagination stalled: seDate date filter not applied; identical first-page payload across year windows"})
                    progress[query_id] = {
                        "next_page": page, "reported_total": expected_total,
                        "rows_fetched": fetched, "pages_fetched": 0,
                        "terminated_by_short_page": False, "complete": False, "stalled": True,
                        "title_keyword_hits": title_keyword_hits, "keyword_scope_verified": False,
                    }
                    persist()
                    break
                if any(item.get("sha256") == digest and int(item.get("rows") or 0) > 0 for item in prior_same_query):
                    errors.append({"keyword": keyword, "date_range": [start_date, end_date], "page": page,
                                   "error": "CNINFO pagination stalled: repeated non-empty page payload; pageNum is not advancing"})
                    progress[query_id] = {
                        "next_page": page, "reported_total": expected_total,
                        "rows_fetched": fetched, "pages_fetched": page - 1,
                        "terminated_by_short_page": False, "complete": False, "stalled": True,
                        "title_keyword_hits": title_keyword_hits, "keyword_scope_verified": title_keyword_hits > 0,
                    }
                    persist()
                    break
                page_name = f"{keyword_index:02d}-{start_date[:4]}-{keyword[:12]}-page-{page:04d}.json"
                page_path = page_dir / page_name
                tmp_page = page_path.with_suffix(".json.tmp")
                tmp_page.write_bytes(raw_bytes)
                tmp_page.replace(page_path)
                page_hashes.append({
                    "keyword": query_id, "search_keyword": keyword, "date_range": [start_date, end_date],
                    "page": page, "sha256": digest, "rows": len(rows),
                    "reported_total": total, "path": str(page_path.relative_to(output)),
                })
                fetched += len(rows)
                for row in rows:
                    raw_title = str(row.get("announcementTitle") or "")
                    title = normalize_title(raw_title)
                    title_relevant = is_bse_lifecycle_candidate_title(title)
                    if title_matches_search_keyword(keyword, title):
                        title_keyword_hits += 1
                    if not title_relevant:
                        continue
                    code = str(row.get("secCode") or "").strip()
                    if len(code) != 6 or not code.isdigit() or not code.startswith(("4", "8", "92")):
                        continue
                    announcement_id = str(row.get("announcementId") or "").strip()
                    if not announcement_id:
                        continue
                    key = (code, announcement_id)
                    candidates[key] = {
                        "code": code, "name": str(row.get("secName") or "").strip(),
                        "market": "bj", "ipoDate": None, "outDate": None,
                        "source_public_at": publication_time(row),
                        "source_public_at_raw": row.get("announcementTime"),
                        "source_url": "https://www.cninfo.com.cn",
                        "document_url": "https://static.cninfo.com.cn/" + str(row.get("adjunctUrl") or "").lstrip("/"),
                        "announcement_id": announcement_id, "announcement_title": title,
                        "announcement_title_raw": raw_title, "search_keyword": keyword,
                        "search_date_range": [start_date, end_date],
                        "source_field": "announcementTime", "source_payload_sha256": digest,
                        "source_public_at_verified": bool(publication_time(row)),
                    }
                short_page = not rows or len(rows) < PAGE_SIZE
                complete = bool(short_page and (expected_total is None or fetched >= expected_total))
                progress[query_id] = {
                    "next_page": page + 1, "reported_total": expected_total,
                    "rows_fetched": fetched, "pages_fetched": page,
                    "terminated_by_short_page": short_page, "complete": complete,
                    "title_keyword_hits": title_keyword_hits,
                    "keyword_scope_verified": (expected_total == 0 or title_keyword_hits > 0 or (fetched == 0 and short_page)),
                }
                persist()
                if complete:
                    terminated = short_page
                    break
                page += 1
            state = progress.get(query_id, {})
            query_reports.append({
                "keyword": query_id, "search_keyword": keyword, "date_range": [start_date, end_date],
                "reported_total": expected_total, "rows_fetched": fetched,
                "pages_fetched": state.get("pages_fetched", 0),
                "reported_total_match": expected_total is not None and fetched == expected_total,
                "terminated_by_short_page": state.get("terminated_by_short_page", False),
                "pagination_complete": state.get("complete") is True,
                "keyword_scope_verified": state.get("keyword_scope_verified") is True,
                "title_keyword_hits": title_keyword_hits,
                "resumed_from_checkpoint": page > 1,
                "retryable_failure": state.get("retryable_failure") is True,
                "last_error": state.get("last_error"),
            })
            # A repeated page means the server is not advancing the cursor.
            # Stop the whole search suite rather than issuing the same broken
            # query for every remaining year/keyword.
            if progress.get(query_id, {}).get("stalled") is True or progress.get(query_id, {}).get("retryable_failure") is True:
                break
        if any(bool(item.get("stalled") or item.get("retryable_failure")) for item in progress.values()):
            break
    # Persist cleared transient errors even when every remaining query resumed
    # from an already-complete checkpoint and no new page was fetched.
    persist()
    out_rows = sorted(candidates.values(), key=lambda r: (r["code"], r["source_public_at"] or "", r["announcement_id"]))
    jsonl = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in out_rows).encode("utf-8")
    (output / "bse_delisted_candidates.jsonl").write_bytes(jsonl)
    complete = bool(query_reports) and all(q["pagination_complete"] for q in query_reports) and not errors
    search_scope_verified = bool(query_reports) and all(q.get("keyword_scope_verified") is True for q in query_reports)
    manifest = {
        "schema": "longxing.bse-delisted-cninfo-candidates.v2",
        "source": "CNINFO official issuer disclosure search", "source_url": ENDPOINT,
        "source_authenticity_verified": True, "query_reports": query_reports,
        "candidate_rows": len(out_rows), "candidate_unique_codes": len({r["code"] for r in out_rows}),
        "candidate_delisted_codes": len({r["code"] for r in out_rows}),
        "candidate_rows_with_official_publication_time": sum(bool(r["source_public_at_verified"]) for r in out_rows),
        "pagination_complete": complete,
        "pagination_blocked": any("pagination stalled" in str(item.get("error") or "").lower() for item in errors),
        "retryable_failure": any(item.get("retryable_failure") is True for item in progress.values()),
        "search_scope_verified": search_scope_verified,
        "coverage_complete": False, "historical_identity_complete": False, "ipo_out_dates_verified": False,
        "search_keywords": [q["keyword"] for q in query_reports],
        "date_windows": [{"start": a, "end": b} for a, b in DATE_WINDOWS],
        "limitation": "Year-partitioned CNINFO title search candidates; pagination is bounded per year. These candidates are not proof of an exhaustive historical BSE roster; IPO and effective delisting dates require issuer-PDF verification.",
        "page_payloads": page_hashes, "errors": errors,
        "checkpoint": {
            "path": "checkpoint.json",
            "completed_keywords": [k for k, v in progress.items() if v.get("complete")],
            "next_pages": {k: v.get("next_page", 1) for k, v in progress.items() if not v.get("complete")},
            "candidate_jsonl_sha256": sha256(jsonl),
        },
        "candidate_jsonl": {"path": "bse_delisted_candidates.jsonl", "rows": len(out_rows), "sha256": sha256(jsonl)},
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (output / "bse_delisted_candidates_manifest.json").write_bytes(manifest_bytes)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--max-pages-per-keyword", type=int, default=2,
                        help="Bound each Actions run while preserving the next-page checkpoint")
    args = parser.parse_args()
    socket.setdefaulttimeout(30)
    report = collect(Path(args.output), max_pages_per_keyword=args.max_pages_per_keyword)
    return 0 if report["pagination_complete"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
