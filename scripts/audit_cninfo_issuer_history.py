#!/usr/bin/env python3
"""Auditable issuer-level CNINFO metadata export; completeness is relative to API totals."""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import time
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

BASE = "https://www.cninfo.com.cn"
UA = "Mozilla/5.0 (compatible; MainWaveResearch/1.0)"


def exchange_for_code(code: str) -> tuple[str, str]:
    digits = re.sub(r"\\D", "", str(code))
    if len(digits) != 6:
        raise ValueError("证券代码必须是6位数字或带交易所前缀")
    if digits.startswith(("600", "601", "603", "605", "688", "689")):
        return digits, "sse"
    if digits.startswith(("000", "001", "002", "003", "300", "301")):
        return digits, "szse"
    if digits.startswith(("4", "8")):
        return digits, "bse"
    raise ValueError(f"无法识别交易所: {code}")


def pagination_plan(total: int, reported_pages: int, page_size: int, max_pages: int) -> dict:
    if page_size <= 0 or max_pages <= 0:
        raise ValueError("page_size/max_pages必须为正数")
    expected = math.ceil(max(0, total) / page_size)
    target = max(expected, max(0, reported_pages))
    return {
        "expected_pages_from_total": expected,
        "reported_pages": max(0, reported_pages),
        "planned_pages": min(target, max_pages),
        "cap_reached": target > max_pages,
    }


def normalize_record(row: dict) -> dict:
    raw_ms = row.get("announcementTime")
    try:
        stamp = int(raw_ms) if raw_ms not in (None, "") else None
        local = datetime.fromtimestamp(stamp / 1000, ZoneInfo("Asia/Shanghai")) if stamp is not None else None
    except (TypeError, ValueError, OverflowError, OSError):
        stamp, local = None, None
    adjunct = str(row.get("adjunctUrl") or "").strip()
    match = re.search(r"finalpage/(\\d{4}-\\d{2}-\\d{2})/", adjunct)
    pdf_date = match.group(1) if match else None
    pub_date = local.date().isoformat() if local else None
    return {
        "announcementId": str(row.get("announcementId") or "").strip() or None,
        "secCode": row.get("secCode"),
        "secName": row.get("secName"),
        "title": row.get("announcementTitle") or row.get("title"),
        "announcementTime_ms": stamp,
        "published_shanghai": local.isoformat() if local else None,
        "published_date": pub_date,
        "time_quality": ("MISSING" if local is None else
                         "DATE_ONLY_MIDNIGHT" if local.strftime("%H:%M:%S") == "00:00:00" else
                         "CLOCK_TIME_UNVERIFIED"),
        "pdf_path_date": pdf_date,
        "pdf_date_matches_timestamp": (pub_date == pdf_date) if pdf_date else None,
        "adjunctUrl": adjunct or None,
        "url": f"https://static.cninfo.com.cn/{adjunct.lstrip('/')}" if adjunct else None,
        "orgId": row.get("orgId"),
    }


def _post_json(url: str, data: dict, timeout: int = 25) -> tuple[int, dict]:
    body = urlencode(data).encode()
    req = Request(url, data=body, headers={
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": BASE + "/",
        "Origin": BASE,
    })
    with urlopen(req, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def lookup_org(code: str) -> dict:
    status, payload = _post_json(BASE + "/new/information/topSearch/query",
                                 {"keyWord": code, "maxNum": 5})
    if status != 200 or not isinstance(payload, list):
        raise RuntimeError(f"CNINFO org lookup failed: HTTP {status}")
    for item in payload:
        if str(item.get("code") or "").strip() == code and item.get("orgId"):
            return item
    raise RuntimeError(f"CNINFO orgId not found for {code}")


def audit_issuer(code: str, start: str, end: str, *, page_size: int = 30,
                 max_pages: int = 100, delay: float = 0.35) -> dict:
    start_d, end_d = date.fromisoformat(start), date.fromisoformat(end)
    if start_d > end_d:
        raise ValueError("start_date不能晚于end_date")
    digits, column = exchange_for_code(code)
    org = lookup_org(digits)
    org_id = str(org["orgId"])
    se_date = f"{start_d.isoformat()}~{end_d.isoformat()}"
    pages, rows_by_id, idless, request_errors = [], {}, [], []
    total = None
    reported_pages = 0
    for page in range(1, max_pages + 1):
        try:
            status, payload = _post_json(BASE + "/new/hisAnnouncement/query", {
                "stock": f"{digits},{org_id}", "tabName": "fulltext",
                "pageSize": str(page_size), "pageNum": str(page),
                "column": column, "category": "", "seDate": se_date,
                "isHLtitle": "false",
            })
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            anns = payload.get("announcements") or []
            if total is None:
                total = int(payload.get("totalAnnouncement") or 0)
                reported_pages = int(payload.get("totalpages") or payload.get("totalPages") or 0)
            new_ids = 0
            for raw in anns:
                item = normalize_record(raw)
                aid = item["announcementId"]
                if not aid:
                    idless.append(item)
                elif aid not in rows_by_id:
                    rows_by_id[aid] = item
                    new_ids += 1
            pages.append({"page": page, "http_status": status, "row_count": len(anns),
                          "new_unique_ids": new_ids, "duplicate_or_repeated_rows": len(anns)-new_ids-len([x for x in anns if not x.get("announcementId")])})
            if total == 0 or len(rows_by_id) + len(idless) >= total:
                break
            if not anns:
                break
        except (HTTPError, URLError, TimeoutError, ValueError, TypeError, RuntimeError) as exc:
            request_errors.append({"page": page, "error": f"{type(exc).__name__}: {exc}"[:300]})
            break
        time.sleep(delay)

    plan = pagination_plan(total or 0, reported_pages, page_size, max_pages)
    records = sorted(list(rows_by_id.values()) + idless,
                     key=lambda x: (x.get("published_date") or "", x.get("announcementId") or ""))
    unique_ids = len(rows_by_id)
    missing_time = sum(not x.get("announcementTime_ms") for x in records)
    pdf_mismatch = sum(x.get("pdf_date_matches_timestamp") is False for x in records)
    target_reached = len(pages) >= plan["planned_pages"]
    count_closed = unique_ids == (total or 0) and not idless
    integrity_ok = missing_time == 0 and pdf_mismatch == 0
    if plan["cap_reached"]:
        status = "TRUNCATED"
    elif request_errors or not target_reached or not count_closed:
        status = "INCOMPLETE"
    elif not integrity_ok:
        status = "INCOMPLETE"
    else:
        status = "METADATA_COMPLETE"
    return {
        "status": status,
        "scope": "API_TOTAL_RELATIVE_NOT_PROOF_OF_ARCHIVE_ABSOLUTE_COMPLETENESS",
        "code": digits, "name": org.get("zwjc"), "orgId": org_id,
        "start_date": start_d.isoformat(), "end_date": end_d.isoformat(),
        "page_size": page_size, "max_pages": max_pages,
        "api_total_announcement": total, **plan,
        "pages_fetched": len(pages), "page_audit": pages,
        "unique_announcement_ids": unique_ids, "idless_rows": len(idless),
        "records_returned": len(records), "missing_timestamp_records": missing_time,
        "pdf_path_timestamp_date_mismatches": pdf_mismatch,
        "request_errors": request_errors, "records": records,
    }


def write_outputs(result: dict, output: str) -> None:
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    csv_path = target.with_suffix(".csv")
    fields = ["announcementId", "secCode", "secName", "title", "announcementTime_ms",
              "published_shanghai", "published_date", "time_quality", "pdf_path_date",
              "pdf_date_matches_timestamp", "adjunctUrl", "url", "orgId"]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(result["records"])
    print(json.dumps({k: v for k, v in result.items() if k != "records"}, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default="600584")
    parser.add_argument("--start", default="2012-01-01")
    parser.add_argument("--end", default="2014-01-06")
    parser.add_argument("--page-size", type=int, default=30)
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--delay", type=float, default=0.35)
    parser.add_argument("--output", default="output/CHANGDIAN-CNINFO-METADATA-AUDIT.json")
    args = parser.parse_args()
    result = audit_issuer(args.code, args.start, args.end, page_size=args.page_size,
                          max_pages=args.max_pages, delay=args.delay)
    write_outputs(result, args.output)
    if result["status"] != "METADATA_COMPLETE":
        raise SystemExit(f"CNINFO metadata audit not complete: {result['status']}")


if __name__ == "__main__":
    main()
