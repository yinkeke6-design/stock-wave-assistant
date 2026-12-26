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
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": REFERER,
    "Accept": "application/json, text/plain, */*",
}

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def request_page(keyword: str, page: int, attempts: int = 4) -> dict:
    params = {
        "pageNum": str(page), "pageSize": str(PAGE_SIZE), "column": "bj",
        "tabName": "fulltext", "stock": "", "searchkey": keyword,
        "seDate": "", "category": "", "isHLtitle": "true",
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
            if not isinstance(payload, dict) or not isinstance(payload.get("announcements"), list):
                raise ValueError("CNINFO response lacks announcements array")
            return payload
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
    """Paginate CNINFO with durable per-keyword checkpoints.

    The previous implementation restarted all six broad full-text searches from
    page one after a timeout. Persist each successful page and cursor atomically
    so bounded Actions runs make cumulative progress instead of repeating work.
    """
    output.mkdir(parents=True, exist_ok=True)
    page_dir = output / "raw-pages"
    page_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output / "checkpoint.json"
    candidates_path = output / "bse_delisted_candidates.jsonl"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    if checkpoint.get("schema") not in (None, "longxing.bse-delisted-cninfo-checkpoint.v1"):
        raise ValueError("unexpected CNINFO delisted checkpoint schema")
    if checkpoint.get("search_keywords") not in (None, list(KEYWORDS)):
        raise ValueError("CNINFO search keywords changed; refusing stale checkpoint")
    progress = checkpoint.get("keywords", {})
    candidates = {}
    if candidates_path.exists():
        for line in candidates_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                candidates[(row["code"], row["announcement_id"])] = row
    page_hashes = list(checkpoint.get("page_payloads", []))
    errors = []
    query_reports = []

    def page_signature(rows):
        # CNINFO occasionally ignores pageNum and repeats the same first-page
        # payload while returning a full page. Treat this as a source pagination
        # failure, never as additional historical coverage.
        return tuple(sorted(
            str(row.get("announcementId") or row.get("adjunctUrl") or
                (str(row.get("secCode") or "") + "|" + str(row.get("announcementTitle") or "")))
            for row in rows
        ))

    def persist():
        rows = sorted(candidates.values(), key=lambda r: (r["code"], r["source_public_at"] or "", r["announcement_id"]))
        body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")
        tmp = candidates_path.with_suffix(".jsonl.tmp")
        tmp.write_bytes(body)
        tmp.replace(candidates_path)
        state = {
            "schema": "longxing.bse-delisted-cninfo-checkpoint.v1",
            "search_keywords": list(KEYWORDS),
            "keywords": progress,
            "page_payloads": page_hashes,
            "candidate_jsonl_sha256": sha256(body),
            "candidate_rows": len(rows),
        }
        raw = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        tmp_state = checkpoint_path.with_suffix(".json.tmp")
        tmp_state.write_bytes(raw)
        tmp_state.replace(checkpoint_path)

    for keyword in KEYWORDS:
        state = progress.get(keyword, {})
        page = int(state.get("next_page", 1))
        expected_total = state.get("reported_total")
        fetched = int(state.get("rows_fetched", 0))
        terminated = bool(state.get("terminated_by_short_page", False))
        title_keyword_hits = int(state.get("title_keyword_hits", 0))
        # Rebuild page signatures from hash-verified checkpoint files. This
        # also quarantines legacy checkpoints that already contain repeated pages.
        seen_page_signatures = set()
        repeated_checkpoint_page = False
        for page_meta in page_hashes:
            if page_meta.get("keyword") != keyword:
                continue
            raw_page = output / str(page_meta.get("path") or "")
            if not raw_page.is_file() or sha256(raw_page.read_bytes()) != page_meta.get("sha256"):
                continue
            cached_payload = json.loads(raw_page.read_text(encoding="utf-8"))
            signature = page_signature(cached_payload.get("announcements") or [])
            if signature and signature in seen_page_signatures:
                repeated_checkpoint_page = True
                break
            if signature:
                seen_page_signatures.add(signature)
        if repeated_checkpoint_page:
            state["complete"] = False
            state["pagination_blocker"] = "repeated_page_signature_in_checkpoint"
            progress[keyword] = state
            errors.append({"keyword": keyword, "page": state.get("next_page"),
                           "error": "repeated page signature already present in durable checkpoint; pagination is not trusted"})
            persist()
            query_reports.append({
                "keyword": keyword, "reported_total": expected_total,
                "rows_fetched": fetched, "pages_fetched": state.get("pages_fetched", 0),
                "reported_total_match": False, "terminated_by_short_page": False,
                "pagination_complete": False, "pagination_blocker": state["pagination_blocker"],
                "resumed_from_checkpoint": True,
                "keyword_scope_verified": state.get("keyword_scope_verified") is True,
            })
            break
        if state.get("pagination_blocker"):
            query_reports.append({
                "keyword": keyword, "reported_total": expected_total,
                "rows_fetched": fetched, "pages_fetched": state.get("pages_fetched", 0),
                "reported_total_match": False, "terminated_by_short_page": False,
                "pagination_complete": False, "pagination_blocker": state["pagination_blocker"],
                "resumed_from_checkpoint": True,
                "keyword_scope_verified": state.get("keyword_scope_verified") is True,
            })
            continue
        if state.get("complete") is True:
            if "keyword_scope_verified" not in state:
                # Upgrade older durable checkpoints by auditing the retained raw pages,
                # rather than trusting a completed pagination cursor with unknown query scope.
                recovered_hits=0
                for page_meta in page_hashes:
                    if page_meta.get("keyword")!=keyword:
                        continue
                    raw_page=output/str(page_meta.get("path") or "")
                    if not raw_page.is_file() or sha256(raw_page.read_bytes())!=page_meta.get("sha256"):
                        continue
                    cached_payload=json.loads(raw_page.read_text(encoding="utf-8"))
                    for block in cached_payload.get("announcements") or []:
                        title=str(block.get("announcementTitle") or "")
                        if any(term in title for term in ("终止上市","终止挂牌","摘牌","退市")):
                            recovered_hits+=1
                state["title_keyword_hits"]=recovered_hits
                state["keyword_scope_verified"]=(expected_total==0 or recovered_hits>0)
                progress[keyword]=state
                persist()
            query_reports.append({
                "keyword": keyword, "reported_total": expected_total,
                "rows_fetched": fetched, "pages_fetched": state.get("pages_fetched", 0),
                "reported_total_match": expected_total is not None and fetched == expected_total,
                "terminated_by_short_page": terminated, "pagination_complete": True,
                "resumed_from_checkpoint": True,
                "keyword_scope_verified": state.get("keyword_scope_verified") is True,
            })
            continue
        page_limit = min(1000, page + max(1, max_pages_per_keyword) - 1)
        while page <= page_limit:
            try:
                payload = request_page(keyword, page)
            except Exception as exc:
                errors.append({"keyword": keyword, "page": page, "error": str(exc)})
                break
            rows = payload.get("announcements") or []
            signature = page_signature(rows)
            if signature and signature in seen_page_signatures:
                blocker = "repeated_page_signature"
                progress[keyword] = {
                    "next_page": page, "reported_total": expected_total,
                    "rows_fetched": fetched, "pages_fetched": state.get("pages_fetched", page - 1),
                    "terminated_by_short_page": False, "complete": False,
                    "title_keyword_hits": title_keyword_hits,
                    "keyword_scope_verified": (expected_total == 0 or title_keyword_hits > 0),
                    "pagination_blocker": blocker,
                }
                errors.append({"keyword": keyword, "page": page,
                               "error": "CNINFO returned an identical non-empty page payload; pageNum pagination is not advancing"})
                persist()
                break
            if signature:
                seen_page_signatures.add(signature)
            total = payload.get("totalRecord")
            if total is None:
                total = payload.get("totalRecords")
            try:
                total = int(total) if total is not None else None
            except (TypeError, ValueError):
                total = None
            if expected_total is None:
                expected_total = total
            raw_bytes = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            digest = sha256(raw_bytes)
            # CNINFO can silently ignore pageNum and return page 1 repeatedly.
            # Do not checkpoint hundreds of identical full pages as if they were
            # historical coverage: that creates an endless false pagination run.
            prior_same_keyword = [item for item in page_hashes if item.get("keyword") == keyword]
            if any(item.get("sha256") == digest and int(item.get("rows") or 0) > 0
                   for item in prior_same_keyword):
                raise RuntimeError(
                    f"CNINFO pagination stalled for {keyword!r}: page {page} repeats an earlier "
                    "non-empty payload; pageNum is not advancing, coverage remains incomplete"
                )
            page_name = f"{len(page_hashes) + 1:05d}-{keyword[:12]}-page-{page:04d}.json"
            page_path = page_dir / page_name
            tmp_page = page_path.with_suffix(".json.tmp")
            tmp_page.write_bytes(raw_bytes)
            tmp_page.replace(page_path)
            page_hashes.append({
                "keyword": keyword, "page": page, "sha256": digest,
                "rows": len(rows), "reported_total": total,
                "path": str(page_path.relative_to(output)),
            })
            fetched += len(rows)
            for row in rows:
                raw_title = str(row.get("announcementTitle") or "")
                title = normalize_title(raw_title)
                title_relevant = any(term in title for term in ("终止上市", "终止挂牌", "摘牌", "退市"))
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
                    "announcement_id": announcement_id,
                    "announcement_title": title,
                    "announcement_title_raw": raw_title,
                    "search_keyword": keyword, "source_field": "announcementTime",
                    "source_payload_sha256": digest,
                    "source_public_at_verified": bool(publication_time(row)),
                }
            short_page = not rows or len(rows) < PAGE_SIZE
            complete = bool(short_page and (expected_total is None or fetched >= expected_total))
            progress[keyword] = {
                "next_page": page + 1, "reported_total": expected_total,
                "rows_fetched": fetched, "pages_fetched": page,
                "terminated_by_short_page": short_page, "complete": complete,
                "title_keyword_hits": title_keyword_hits,
                "keyword_scope_verified": (expected_total == 0 or title_keyword_hits > 0),
            }
            persist()
            if complete:
                terminated = short_page
                break
            page += 1
        query_reports.append({
            "keyword": keyword, "reported_total": expected_total,
            "rows_fetched": fetched, "pages_fetched": progress.get(keyword, {}).get("pages_fetched", 0),
            "reported_total_match": expected_total is not None and fetched == expected_total,
            "terminated_by_short_page": terminated,
            "pagination_complete": progress.get(keyword, {}).get("complete") is True,
            "keyword_scope_verified": progress.get(keyword, {}).get("keyword_scope_verified") is True,
            "pagination_blocker": progress.get(keyword, {}).get("pagination_blocker"),
            "title_keyword_hits": progress.get(keyword, {}).get("title_keyword_hits", 0),
            "resumed_from_checkpoint": page > 1,
        })
        if progress.get(keyword, {}).get("pagination_blocker"):
            break

    out_rows = sorted(candidates.values(), key=lambda r: (r["code"], r["source_public_at"] or "", r["announcement_id"]))
    jsonl = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in out_rows).encode("utf-8")
    (output / "bse_delisted_candidates.jsonl").write_bytes(jsonl)
    complete = bool(query_reports) and all(q["pagination_complete"] for q in query_reports) and not errors
    search_scope_verified = bool(query_reports) and all(q.get("keyword_scope_verified") is True for q in query_reports)
    manifest = {
        "schema": "longxing.bse-delisted-cninfo-candidates.v1",
        "source": "CNINFO official issuer disclosure search",
        "source_url": ENDPOINT, "source_authenticity_verified": True,
        "query_reports": query_reports, "candidate_rows": len(out_rows),
        "candidate_unique_codes": len({r["code"] for r in out_rows}),
        "candidate_delisted_codes": len({r["code"] for r in out_rows}),
        "candidate_rows_with_official_publication_time": sum(bool(r["source_public_at_verified"]) for r in out_rows),
        "pagination_complete": complete,
        "pagination_blocked": any(bool(v.get("pagination_blocker")) for v in progress.values()),
        "search_scope_verified": search_scope_verified, "coverage_complete": False,
        "historical_identity_complete": False, "ipo_out_dates_verified": False,
        "search_keywords": list(KEYWORDS),
        "limitation": "Search results cover six official CNINFO title phrases within the Beijing market column. They are candidate disclosures, not proof of an exhaustive historical BSE roster; IPO dates and effective delisting dates remain UNKNOWN until verified from official PDFs.",
        "page_payloads": page_hashes, "errors": errors,
        "checkpoint": {
            "path": "checkpoint.json", "completed_keywords": [k for k,v in progress.items() if v.get("complete")],
            "next_pages": {k:v.get("next_page",1) for k,v in progress.items() if not v.get("complete")},
            "candidate_jsonl_sha256": sha256(jsonl),
        },
        "candidate_jsonl": {"path": "bse_delisted_candidates.jsonl", "rows": len(out_rows), "sha256": sha256(jsonl)},
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (output / "bse_delisted_candidates_manifest.json").write_bytes(manifest_bytes)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    if manifest["pagination_blocked"]:
        raise RuntimeError("pagination stalled: repeated CNINFO page payload; pageNum is not advancing")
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
