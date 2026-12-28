#!/usr/bin/env python3
"""Bounded live CNINFO suspension/resumption announcement and PDF smoke.

Searches a bounded date range and a small number of pages for an actual
suspension/resumption/delisting announcement title, then downloads its original
PDF. This proves a real event-relevant source path, not full-history coverage.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import random
import time
from urllib.error import HTTPError, URLError
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
PDF_BASE = "https://static.cninfo.com.cn/"
UA = "Mozilla/5.0 (compatible; LongXingResearch/1.0)"
CANDIDATE_TERMS = ("停牌", "复牌", "暂停交易", "恢复交易", "暂停上市", "恢复上市", "退市", "终止上市")


def fetch(url, data=None, timeout=45, retries=3, sleep_seconds=1.0):
    """Fetch CNINFO content with bounded retries for transient gateway/network errors."""
    headers = {"User-Agent": UA, "Accept": "application/json,application/pdf,*/*",
               "Referer": "https://www.cninfo.com.cn/"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    if retries < 1:
        raise ValueError("retries must be >= 1")
    req = Request(url, data=data, headers=headers)
    for attempt in range(1, retries + 1):
        try:
            with urlopen(req, timeout=timeout) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                return response.read()
        except HTTPError as exc:
            if exc.code not in {408, 425, 429, 500, 502, 503, 504} or attempt == retries:
                raise
        except (URLError, TimeoutError, OSError):
            if attempt == retries:
                raise
        time.sleep(sleep_seconds * attempt)
    raise RuntimeError("CNINFO fetch exhausted retries")


def is_candidate_title(title):
    title = str(title or "")
    return any(term in title for term in CANDIDATE_TERMS)


def query_page(start, end, searchkey, page):
    fields = {
        "column": "szse", "tabName": "fulltext", "pageNum": str(page),
        "pageSize": "30", "columnTitle": "历史公告查询", "plate": "",
        "stock": "", "searchkey": searchkey, "secid": "", "category": "", "trade": "",
        "seDate": f"{start}~{end}", "sortName": "公告时间", "sortType": "desc",
    }
    payload = json.loads(fetch(
        API + "?" + urlencode({"random": str(random.random())}),
        urlencode(fields).encode("utf-8")
    ).decode("utf-8-sig"))
    rows = payload.get("announcements")
    if rows is None and str(payload.get("totalRecord")) == "0":
        rows = []
    if not isinstance(rows, list):
        raise RuntimeError("CNINFO response missing announcements list")
    return payload, rows


def run_smoke(start: str, end: str, output: Path, max_pages: int = 5):
    start_day, end_day = date.fromisoformat(start), date.fromisoformat(end)
    if start_day > end_day or max_pages < 1:
        raise ValueError("invalid date window or max_pages")
    output.mkdir(parents=True, exist_ok=True)
    selected = None
    selected_page = None
    selected_term = None
    pages_seen = 0
    last_payload = {}
    for term in ("停牌", "复牌"):
        for page in range(1, max_pages + 1):
            payload, rows = query_page(start, end, term, page)
            pages_seen += 1
            last_payload = payload
            matches = [row for row in rows if is_candidate_title(row.get("announcementTitle"))]
            if matches:
                selected, selected_page, selected_term = matches[0], page, term
                break
            if not rows:
                break
        if selected:
            break
    if not selected:
        raise RuntimeError(
            f"CNINFO bounded search found no suspension/resumption title in {pages_seen} pages; "
            "do not substitute unrelated announcements"
        )
    aid = str(selected.get("announcementId") or "")
    relative = str(selected.get("adjunctUrl") or "").lstrip("/")
    if not aid or not relative:
        raise RuntimeError("CNINFO selected event announcement lacks announcementId or adjunctUrl")
    pdf_url = PDF_BASE + relative
    body = fetch(pdf_url, timeout=60)
    if not body.startswith(b"%PDF"):
        raise RuntimeError("CNINFO original announcement download is not a PDF")
    digest = hashlib.sha256(body).hexdigest()
    filename = f"{aid}_{digest[:12]}.pdf"
    (output / filename).write_bytes(body)
    published = selected.get("announcementTime") or selected.get("announcementTimeStr")
    record = {
        "announcementId": aid, "secCode": selected.get("secCode"),
        "secName": selected.get("secName"), "title": selected.get("announcementTitle"),
        "publish_time_raw": published, "first_public_at": None, "known_at": None,
        "time_semantics_verified": False,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "pdf_path": filename, "pdf_url": pdf_url, "sha256": digest,
        "bytes": len(body), "source": "CNINFO", "title_candidate": True,
    }
    manifest = {
        "schema_version": 2, "source": "CNINFO",
        "source_api": API, "query_start": start_day.isoformat(),
        "query_end": end_day.isoformat(), "market": "sz",
        "searchkey": selected_term, "pages_seen": pages_seen,
        "selected_page": selected_page,
        "total_record": last_payload.get("totalRecord"),
        "total_pages": last_payload.get("totalpages"),
        "records": [record], "errors": [],
        "coverage_complete": False, "strict_pit_ready": False,
        "source_public_at": "UNKNOWN", "known_at": "UNKNOWN",
        "limitation": "bounded keyword search over a limited page count; not full historical coverage; source timestamp semantics unverified",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "PASS", "query_start": manifest["query_start"],
        "query_end": manifest["query_end"], "searchkey": selected_term,
        "pages_seen": pages_seen, "selected_page": selected_page,
        "announcement_title": record["title"], "security_code": record["secCode"],
        "pdf_sha256": digest, "strict_pit_ready": False, "coverage_complete": False,
    }, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start-date", default="2020-01-01")
    p.add_argument("--end-date", default="2026-12-25")
    p.add_argument("--max-pages", type=int, default=5)
    p.add_argument("--output-dir", required=True, type=Path)
    a = p.parse_args()
    run_smoke(a.start_date, a.end_date, a.output_dir, a.max_pages)


if __name__ == "__main__":
    main()
