#!/usr/bin/env python3
"""Low-volume connectivity probe for CNINFO's public announcement query endpoint.

This is a probe only: it requests page 1 for a single day per exchange column,
records response shape and sample metadata, and never downloads PDFs or backfills history.
"""
from __future__ import annotations
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests

URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
COLUMNS = ("szse", "sse", "bjse")
DATES = ("2024-03-20", "2026-12-21")


def probe(session: requests.Session, column: str, day: str) -> dict:
    payload = {
        "pageNum": 1,
        "pageSize": 5,
        "column": column,
        "tabName": "fulltext",
        "plate": "",
        "stock": "",
        "searchkey": "",
        "secid": "",
        "category": "",
        "trade": "",
        "seDate": f"{day}~{day}",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }
    response = session.post(URL, data=payload, timeout=25)
    result = {
        "column": column,
        "date": day,
        "http_status": response.status_code,
        "content_type": response.headers.get("content-type"),
        "response_bytes": len(response.content),
    }
    response.raise_for_status()
    try:
        body = response.json()
    except Exception as exc:
        result.update({"json": False, "error": repr(exc), "body_prefix": response.text[:300]})
        return result
    announcements = body.get("announcements") or []
    result.update({
        "json": True,
        "top_level_keys": sorted(body.keys()),
        "total_record": body.get("totalRecord"),
        "total_pages": body.get("totalpages"),
        "returned_rows": len(announcements),
        "sample_fields": sorted(announcements[0].keys()) if announcements else [],
        "sample": [{
            "secCode": row.get("secCode"),
            "secName": row.get("secName"),
            "announcementTitle": row.get("announcementTitle"),
            "announcementTime": row.get("announcementTime"),
            "adjunctUrl": row.get("adjunctUrl"),
            "announcementId": row.get("announcementId"),
        } for row in announcements[:2]],
    })
    if not isinstance(body.get("totalRecord"), (int, float)) or not isinstance(announcements, list):
        result["schema_warning"] = "Expected totalRecord and announcements[] were not present"
    return result


def main() -> int:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (compatible; LongXingDataProbe/1.0)",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.cninfo.com.cn",
        "Referer": "https://www.cninfo.com.cn/new/disclosure",
    })
    results = []
    for column in COLUMNS:
        for day in DATES:
            try:
                results.append(probe(session, column, day))
            except Exception as exc:
                results.append({"column": column, "date": day, "ok": False, "error": repr(exc)})
            time.sleep(1.2)
    report = {
        "probe": "cninfo_announcement_query",
        "endpoint": URL,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "scope": "six single-day page-1 requests; page_size=5; no PDF downloads",
        "results": results,
        "connectivity_successes": sum(1 for x in results if x.get("http_status") == 200 and x.get("json")),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    os.makedirs("artifacts", exist_ok=True)
    with open("artifacts/cninfo-api-probe.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return 0 if report["connectivity_successes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
