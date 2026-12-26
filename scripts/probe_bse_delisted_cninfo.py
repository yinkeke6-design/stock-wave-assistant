#!/usr/bin/env python3
"""Acquire official CNINFO disclosure candidates for historical BSE delistings.

This is a candidate-discovery probe, not a complete historical identity master:
announcement publication time is retained, while IPO/out dates stay UNKNOWN
unless the official source supplies an explicit effective date.
"""
from __future__ import annotations
import argparse, hashlib, json, socket, time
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

def publication_time(row: dict):
    raw = row.get("announcementTime")
    try:
        stamp = int(raw)
        if stamp <= 0:
            return None
        return datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None

def collect(output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    candidates = {}
    query_reports = []
    page_hashes = []
    errors = []
    for keyword in KEYWORDS:
        page = 1
        expected_total = None
        fetched = 0
        terminated_by_short_page = False
        while page <= 1000:
            try:
                payload = request_page(keyword, page)
            except Exception as exc:
                errors.append({"keyword": keyword, "page": page, "error": str(exc)})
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
            raw_bytes = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            page_hashes.append({"keyword": keyword, "page": page, "sha256": sha256(raw_bytes),
                                "rows": len(rows), "reported_total": total})
            (output / f"page-{len(page_hashes):04d}.json").write_bytes(raw_bytes)
            fetched += len(rows)
            for row in rows:
                code = str(row.get("secCode") or "").strip()
                if len(code) != 6 or not code.isdigit() or not code.startswith(("4", "8", "92")):
                    continue
                announcement_id = str(row.get("announcementId") or "").strip()
                if not announcement_id:
                    continue
                key = (code, announcement_id)
                candidates[key] = {
                    "code": code,
                    "name": str(row.get("secName") or "").strip(),
                    "market": "bj",
                    "ipoDate": None,
                    "outDate": None,
                    "source_public_at": publication_time(row),
                    "source_public_at_raw": row.get("announcementTime"),
                    "source_url": "https://www.cninfo.com.cn",
                    "document_url": "https://static.cninfo.com.cn/" + str(row.get("adjunctUrl") or "").lstrip("/"),
                    "announcement_id": announcement_id,
                    "announcement_title": str(row.get("announcementTitle") or "").strip(),
                    "search_keyword": keyword,
                    "source_field": "announcementTime",
                    "source_payload_sha256": sha256(raw_bytes),
                    "source_public_at_verified": bool(publication_time(row)),
                }
            if not rows or len(rows) < PAGE_SIZE:
                terminated_by_short_page = True
                break
            page += 1
        query_reports.append({
            "keyword": keyword, "reported_total": expected_total,
            "rows_fetched": fetched, "pages_fetched": page if fetched else 0,
            "reported_total_match": expected_total is not None and fetched == expected_total,
            "terminated_by_short_page": terminated_by_short_page,
            "pagination_complete": (expected_total is not None and fetched == expected_total or terminated_by_short_page) and not any(
                e["keyword"] == keyword for e in errors
            ),
        })
    out_rows = sorted(candidates.values(), key=lambda r: (r["code"], r["source_public_at"] or "", r["announcement_id"]))
    jsonl = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in out_rows).encode("utf-8")
    (output / "bse_delisted_candidates.jsonl").write_bytes(jsonl)
    complete = bool(query_reports) and all(q["pagination_complete"] for q in query_reports) and not errors
    manifest = {
        "schema": "longxing.bse-delisted-cninfo-candidates.v1",
        "source": "CNINFO official issuer disclosure search",
        "source_url": ENDPOINT,
        "source_authenticity_verified": True,
        "query_reports": query_reports,
        "candidate_rows": len(out_rows),
        "candidate_unique_codes": len({r["code"] for r in out_rows}),
        "candidate_delisted_codes": len({r["code"] for r in out_rows}),
        "candidate_rows_with_official_publication_time": sum(bool(r["source_public_at_verified"]) for r in out_rows),
        "pagination_complete": complete,
        "coverage_complete": False,
        "historical_identity_complete": False,
        "ipo_out_dates_verified": False,
        "search_keywords": list(KEYWORDS),
        "limitation": "Search results cover six official CNINFO title phrases within the Beijing market column. They are candidate disclosures, not proof of an exhaustive historical BSE roster; IPO dates and effective delisting dates remain UNKNOWN until verified from official PDFs.",
        "page_payloads": page_hashes,
        "errors": errors,
        "candidate_jsonl": {"path": "bse_delisted_candidates.jsonl", "rows": len(out_rows), "sha256": sha256(jsonl)},
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (output / "bse_delisted_candidates_manifest.json").write_bytes(manifest_bytes)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    socket.setdefaulttimeout(30)
    report = collect(Path(args.output))
    return 0 if report["pagination_complete"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
