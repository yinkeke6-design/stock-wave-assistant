#!/usr/bin/env python3
"""Bounded live CNINFO API/PDF smoke for suspension-domain evidence integration.

This intentionally queries one date and one page only. It proves endpoint/PDF
availability, not historical coverage or PIT semantics.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import random
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
PDF_BASE = "https://static.cninfo.com.cn/"
UA = "Mozilla/5.0 (compatible; LongXingResearch/1.0)"
CANDIDATE_TERMS = ("停牌", "复牌", "暂停交易", "恢复交易", "暂停上市", "恢复上市", "退市", "终止上市")


def fetch(url, data=None, timeout=45):
    headers = {"User-Agent": UA, "Accept": "application/json,application/pdf,*/*",
               "Referer": "https://www.cninfo.com.cn/"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    req = Request(url, data=data, headers=headers)
    with urlopen(req, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        return response.read()


def run_smoke(day: str, output: Path):
    parsed = date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:8]}")
    fields = {
        "column": "szse", "tabName": "fulltext", "pageNum": "1",
        "pageSize": "100", "columnTitle": "历史公告查询", "plate": "",
        "stock": "", "searchkey": "", "secid": "", "category": "", "trade": "",
        "seDate": f"{parsed.isoformat()}~{parsed.isoformat()}",
        "sortName": "公告时间", "sortType": "desc",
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
    output.mkdir(parents=True, exist_ok=True)
    candidates = [row for row in rows if any(
        term in str(row.get("announcementTitle") or "") for term in CANDIDATE_TERMS
    )]
    selected = candidates[:1] or rows[:1]
    records = []
    for row in selected:
        aid = str(row.get("announcementId") or "")
        relative = str(row.get("adjunctUrl") or "").lstrip("/")
        if not aid or not relative:
            raise RuntimeError("CNINFO selected row lacks announcementId or adjunctUrl")
        pdf_url = PDF_BASE + relative
        body = fetch(pdf_url, timeout=60)
        if not body.startswith(b"%PDF"):
            raise RuntimeError("CNINFO original announcement download is not a PDF")
        digest = hashlib.sha256(body).hexdigest()
        filename = f"{aid}_{digest[:12]}.pdf"
        (output / filename).write_bytes(body)
        published = row.get("announcementTime") or row.get("announcementTimeStr")
        title = row.get("announcementTitle")
        records.append({
            "announcementId": aid, "secCode": row.get("secCode"),
            "secName": row.get("secName"), "title": title,
            "publish_time_raw": published, "first_public_at": None, "known_at": None,
            "time_semantics_verified": False,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "pdf_path": filename, "pdf_url": pdf_url, "sha256": digest,
            "bytes": len(body), "source": "CNINFO",
            "title_candidate": any(term in str(title or "") for term in CANDIDATE_TERMS),
        })
    manifest = {
        "schema_version": 1, "source": "CNINFO",
        "source_api": API, "query_date": parsed.isoformat(),
        "market": "sz", "page": 1, "page_size": 100,
        "total_record": payload.get("totalRecord"),
        "total_pages": payload.get("totalpages"),
        "page_rows": len(rows), "selected_pdf_count": len(records),
        "candidate_title_count_in_page": len(candidates),
        "records": records, "errors": [],
        "coverage_complete": False, "strict_pit_ready": False,
        "source_public_at": "UNKNOWN", "known_at": "UNKNOWN",
        "limitation": "single-date single-page live smoke only; not historical coverage; source timestamp semantics unverified",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not rows or not records:
        raise RuntimeError("CNINFO live smoke returned no announcement/PDF evidence")
    print(json.dumps({
        "status": "PASS", "query_date": manifest["query_date"],
        "page_rows": len(rows), "total_record": manifest["total_record"],
        "selected_pdf_count": len(records),
        "candidate_title_count_in_page": len(candidates),
        "pdf_sha256": records[0]["sha256"],
        "strict_pit_ready": False, "coverage_complete": False,
    }, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date", default="20261225")
    p.add_argument("--output-dir", required=True, type=Path)
    a = p.parse_args()
    run_smoke(a.date, a.output_dir)


if __name__ == "__main__":
    main()
