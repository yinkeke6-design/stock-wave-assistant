#!/usr/bin/env python3
"""Low-volume CNINFO historical announcement coverage probe; metadata only."""
from __future__ import annotations
import argparse, json, time, re
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ENDPOINT = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
UA = "Mozilla/5.0 (compatible; MainWaveResearch/1.0)"
# Short windows sampled across the historical period; no bulk PDF downloads.
WINDOWS = [
    ("2012-07-01", "2012-07-07"),
    ("2014-09-22", "2014-09-24"),
    ("2016-06-01", "2016-06-07"),
    ("2018-10-08", "2018-10-14"),
    ("2020-03-02", "2020-03-08"),
    ("2022-08-01", "2022-08-07"),
    ("2024-04-08", "2024-04-14"),
    ("2026-06-01", "2026-06-07"),
]
PROFILES = [("szse", "sz"), ("sse", "sh")]

def build_payload(column, plate, start, end, page=1, page_size=30):
    return {
        "pageNum": str(page), "pageSize": str(page_size),
        "column": column, "tabName": "fulltext", "plate": plate,
        "stock": "", "searchkey": "", "secid": "", "category": "",
        "trade": "", "seDate": f"{start}~{end}",
        "sortName": "", "sortType": "", "isHLtitle": "true",
    }

def request_page(column, plate, start, end, page=1, timeout=25):
    body = urlencode(build_payload(column, plate, start, end, page)).encode()
    req = Request(ENDPOINT, data=body, headers={
        "User-Agent": UA, "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": "https://www.cninfo.com.cn/",
        "Origin": "https://www.cninfo.com.cn",
    })
    with urlopen(req, timeout=timeout) as response:
        raw = response.read()
        return response.status, json.loads(raw.decode("utf-8"))

def normalize_record(x):
    ms = x.get("announcementTime")
    try:
        stamp = int(ms) if ms is not None else None
    except (TypeError, ValueError):
        stamp = None
    adjunct = x.get("adjunctUrl")
    local_dt = datetime.fromtimestamp(stamp / 1000, ZoneInfo("Asia/Shanghai")) if stamp is not None else None
    pdf_match = re.search(r"finalpage/(\\d{4}-\\d{2}-\\d{2})/", adjunct or "")
    pdf_date = pdf_match.group(1) if pdf_match else None
    local_date = local_dt.date().isoformat() if local_dt else None
    local_time = local_dt.strftime("%H:%M:%S") if local_dt else None
    return {
        "secCode": x.get("secCode"), "secName": x.get("secName"),
        "title": x.get("announcementTitle") or x.get("title"),
        "announcementTime_ms": stamp,
        "announcementTime_shanghai": local_dt.isoformat() if local_dt else None,
        "time_quality": ("MISSING" if local_dt is None else
                         "DATE_ONLY_MIDNIGHT" if local_time == "00:00:00" else
                         "CLOCK_TIME_UNVERIFIED"),
        "pdf_path_date": pdf_date,
        "shanghai_date_matches_pdf_path": (local_date == pdf_date) if pdf_date else None,
        "adjunctUrl": adjunct,
        "announcementId": x.get("announcementId"),
        "orgId": x.get("orgId"),
    }

def probe(output, windows=WINDOWS, delay=0.7):
    result = {"status": "METADATA_COVERAGE_PROBE_ONLY", "endpoint": ENDPOINT,
              "windows": [], "limitations": [
                  "Small date-window sample, not proof of complete archive coverage.",
                  "No PDF body downloads; announcementTime semantics and timezone require separate validation.",
                  "No causal or strategy-performance inference."
              ]}
    for start, end in windows:
        for column, plate in PROFILES:
            item = {"start": start, "end": end, "column": column, "plate": plate}
            try:
                status, payload = request_page(column, plate, start, end, 1)
                records = payload.get("announcements") or []
                total = payload.get("totalAnnouncement") or payload.get("totalRecordNum") or payload.get("total") or 0
                pages = payload.get("totalpages") or payload.get("totalPages") or 1
                item.update({"http_status": status, "total_hits": int(total),
                             "reported_pages": int(pages), "page1_count": len(records),
                             "page1_records": [normalize_record(x) for x in records[:30]],
                             "response_keys": sorted(payload.keys())})
                # Probe page 2 only when API reports more pages; cap requests.
                if int(pages) > 1:
                    time.sleep(delay)
                    status2, payload2 = request_page(column, plate, start, end, 2)
                    rec2 = payload2.get("announcements") or []
                    item["page2_http_status"] = status2
                    item["page2_count"] = len(rec2)
                    item["page2_first_record"] = normalize_record(rec2[0]) if rec2 else None
            except HTTPError as e:
                item.update({"http_status": e.code, "error": e.read(500).decode("utf-8", "replace")})
            except (URLError, TimeoutError, ValueError, TypeError) as e:
                item.update({"error": f"{type(e).__name__}: {e}"})
            result["windows"].append(item)
            print(f"[{start} {column}/{plate}] hits={item.get('total_hits')} page1={item.get('page1_count')} error={item.get('error')}", flush=True)
            time.sleep(delay)
    ok = [x for x in result["windows"] if x.get("http_status") == 200 and "error" not in x]
    sampled = [r for x in ok for r in x.get("page1_records", [])]
    result["summary"] = {
        "queries": len(result["windows"]), "http_200_queries": len(ok),
        "nonempty_queries": sum(x.get("total_hits", 0) > 0 for x in ok),
        "total_hits_sum_sampled_windows": sum(x.get("total_hits", 0) for x in ok),
        "page1_records_sampled": len(sampled),
        "timestamped_records_on_page1": sum(1 for r in sampled if r.get("announcementTime_ms") is not None),
        "date_only_midnight_records": sum(1 for r in sampled if r.get("time_quality") == "DATE_ONLY_MIDNIGHT"),
        "clock_time_unverified_records": sum(1 for r in sampled if r.get("time_quality") == "CLOCK_TIME_UNVERIFIED"),
        "shanghai_date_matches_pdf_path": sum(1 for r in sampled if r.get("shanghai_date_matches_pdf_path") is True),
        "shanghai_date_mismatches_pdf_path": sum(1 for r in sampled if r.get("shanghai_date_matches_pdf_path") is False),
        "warning": "Non-midnight times remain unverified; do not use as precise PIT publication times until validated against original filings or exchange timestamps."
    }
    path = Path(output); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False), flush=True)
    return result

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="cninfo-probe/CNINFO-HISTORICAL-COVERAGE.json")
    args = p.parse_args()
    report = probe(args.output)
    if report["summary"]["http_200_queries"] == 0:
        raise SystemExit("All CNINFO metadata probes failed")
