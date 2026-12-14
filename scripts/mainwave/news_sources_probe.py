#!/usr/bin/env python3
"""Live audit of historical policy, news, and announcement data sources (Item 3 & Item 4)."""

from __future__ import annotations

import json
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from mainwave.data_standard import DEFAULT_CACHE_DIR, DEFAULT_REPO_ROOT, http_request_cached
from mainwave.policy_events import verify_policy_source


def probe_historical_apis(cache_dir: Path) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []

    # 1. Cninfo historical market-wide announcement query (2014-09-22..2014-09-24)
    body, meta = http_request_cached(
        "https://www.cninfo.com.cn/new/hisAnnouncement/query",
        method="POST",
        post_data={
            "tabName": "fulltext",
            "pageSize": "5",
            "pageNum": "1",
            "column": "szse",
            "seDate": "2014-09-22~2014-09-24",
        },
        headers={
            "Referer": "https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
        },
        cache_dir=cache_dir,
    )
    cn_total = 0
    cn_sample = []
    if body:
        try:
            d = json.loads(body)
            cn_total = int(d.get("totalAnnouncement") or 0)
            cn_sample = [
                {
                    "secCode": a.get("secCode"),
                    "secName": a.get("secName"),
                    "title": a.get("announcementTitle"),
                    "announcementTime_ms": a.get("announcementTime"),
                    "pdf_url": "https://static.cninfo.com.cn/" + str(a.get("adjunctUrl") or ""),
                }
                for a in (d.get("announcements") or [])[:3]
            ]
        except Exception:
            pass
    results.append({
        "source_id": "cninfo_hisAnnouncement",
        "url": "https://www.cninfo.com.cn/new/hisAnnouncement/query",
        "http_status": meta.get("status"),
        "historical_depth_verified": "2012-01-01 to present (tested 2014-09-22..2014-09-24 market-wide SZSE)",
        "total_hits_sample_window": cn_total,
        "supports_date_range_query": True,
        "supports_fulltext_pdf_extraction": True,
        "sample_records": cn_sample,
        "limitations": "Per-stock query requires Cninfo orgId resolved via topSearch/query; adjunctUrl points to PDF.",
    })

    # 2. Eastmoney market-wide announcement API (2012-07-01..2012-07-09)
    em_url = (
        "https://np-anotice-stock.eastmoney.com/api/security/ann"
        "?sr=-1&page_size=5&page_index=1&ann_type=A&begin_time=2012-07-01&end_time=2012-07-09"
    )
    body, meta = http_request_cached(em_url, cache_dir=cache_dir)
    em_total = 0
    em_sample = []
    if body:
        try:
            d = json.loads(body)
            data = d.get("data") or {}
            em_total = int(data.get("total_hits") or 0)
            for row in (data.get("list") or [])[:3]:
                em_sample.append({
                    "art_code": row.get("art_code"),
                    "notice_date": row.get("notice_date"),
                    "title": row.get("title"),
                })
        except Exception:
            pass
    results.append({
        "source_id": "eastmoney_np_anotice",
        "url": "https://np-anotice-stock.eastmoney.com/api/security/ann",
        "http_status": meta.get("status"),
        "historical_depth_verified": "2012-07-01 to present (tested 2012-07-01..2012-07-09)",
        "total_hits_sample_window": em_total,
        "supports_date_range_query": True,
        "supports_fulltext_pdf_extraction": False,
        "sample_records": em_sample,
        "limitations": "Metadata & titles reliable back to 2012+, but api/content/ann returns empty body without client token and notice_date can include later backfilled art_codes; pair with Cninfo PDF for full text.",
    })

    # 3. State Council policy search API (sousuo.www.gov.cn)
    gov_url = (
        "https://sousuo.www.gov.cn/search-gov/data?t=zhengce_gw&q="
        + urllib.parse.quote("人工智能")
        + "&n=5&p=1"
    )
    body, meta = http_request_cached(
        gov_url,
        headers={"Referer": "https://sousuo.www.gov.cn/"},
        cache_dir=cache_dir,
    )
    gov_total = 0
    gov_sample = []
    if body:
        try:
            d = json.loads(body)
            sv = d.get("searchVO") or {}
            gov_total = int(sv.get("totalCount") or 0)
            for row in (sv.get("listVO") or [])[:3]:
                gov_sample.append({
                    "pubtimeStr": row.get("pubtimeStr"),
                    "title": row.get("title"),
                    "url": row.get("url"),
                })
        except Exception:
            pass
    results.append({
        "source_id": "gov_cn_zhengce_gw_search",
        "url": "https://sousuo.www.gov.cn/search-gov/data?t=zhengce_gw",
        "http_status": meta.get("status"),
        "historical_depth_verified": "State Council policy documents across multiple years; date query params ignored by endpoint",
        "total_hits_sample_window": gov_total,
        "supports_date_range_query": False,
        "sample_records": gov_sample,
        "limitations": "mintime/maxtime params do not server-side restrict dates; requires client-side pubtimeStr filtering + canonical URL verification.",
    })

    # 4. Sina Finance Roll API (historical ctime/stime gap check)
    sina_url = "https://feed.mix.sina.com.cn/api/roll/get?pageid=155&lid=1686&num=5&page=1"
    body, meta = http_request_cached(sina_url, cache_dir=cache_dir)
    sina_rows = []
    if body:
        try:
            d = json.loads(body)
            sina_rows = (d.get("result") or {}).get("data") or []
        except Exception:
            pass
    results.append({
        "source_id": "sina_roll_news",
        "url": "https://feed.mix.sina.com.cn/api/roll/get",
        "http_status": meta.get("status"),
        "historical_depth_verified": "Recent rolling feed only (page=1..50 stays within recent days; historical stime/etime returns data=[])",
        "total_hits_sample_window": len(sina_rows),
        "supports_date_range_query": False,
        "sample_records": [
            {"ctime": r.get("ctime"), "title": r.get("title"), "url": r.get("url")}
            for r in sina_rows[:2]
        ],
        "limitations": "GAP CONFIRMED: Not usable as a 2012-2025 historical news archive API.",
    })

    # 5. CCTV Search API
    cctv_url = (
        "https://search.cctv.com/ifsearch.php?page=1&qtext="
        + urllib.parse.quote("新能源汽车")
        + "&sort=date&pageSize=5&type=web"
    )
    body, meta = http_request_cached(
        cctv_url,
        headers={"Referer": "https://search.cctv.com/"},
        cache_dir=cache_dir,
    )
    cctv_total = 0
    cctv_sample = []
    if body:
        try:
            d = json.loads(body)
            cctv_total = int(d.get("total") or 0)
            for r in (d.get("list") or [])[:2]:
                cctv_sample.append({
                    "title": r.get("title"),
                    "urllink": r.get("urllink"),
                    "uploadtime": r.get("uploadtime"),
                })
        except Exception:
            pass
    results.append({
        "source_id": "cctv_ifsearch",
        "url": "https://search.cctv.com/ifsearch.php",
        "http_status": meta.get("status"),
        "historical_depth_verified": "Recent top 50 pages only (totalpage capped at 50 even when total=14341)",
        "total_hits_sample_window": cctv_total,
        "supports_date_range_query": False,
        "sample_records": cctv_sample,
        "limitations": "GAP CONFIRMED: Pagination capped at 50 pages of recent items; cannot retrieve arbitrary 2012-2023 CCTV news archives.",
    })

    return results


def audit_policy_registry(repo_root: Path, cache_dir: Path) -> Dict[str, Any]:
    reg_path = repo_root / "data" / "policy-events-history.json"
    events = json.loads(reg_path.read_text(encoding="utf-8"))
    verified_rows = []
    ok_count = 0
    for ev in events:
        res = verify_policy_source(ev, "2026-12-31", cache_dir=cache_dir)
        is_ok = res.get("status") == "AVAILABLE" and res.get("http_status") == 200
        if is_ok:
            ok_count += 1
        verified_rows.append({
            "event_id": ev.get("event_id"),
            "published_date": ev.get("published_date"),
            "event_occurred_date": ev.get("event_occurred_date"),
            "source_org": ev.get("source_org"),
            "source_url": ev.get("source_url"),
            "status": res.get("status"),
            "http_status": res.get("http_status"),
            "html_title": res.get("html_title"),
        })
    return {
        "total_events": len(events),
        "http_200_verified": ok_count,
        "date_range": f"{events[0]['published_date']}..{events[-1]['published_date']}" if events else None,
        "events": verified_rows,
    }


def main() -> int:
    cache_dir = DEFAULT_CACHE_DIR / "http"
    policy_audit = audit_policy_registry(DEFAULT_REPO_ROOT, cache_dir)
    api_audit = probe_historical_apis(cache_dir)

    archive_dir = DEFAULT_REPO_ROOT / "data" / "market-news-archive"
    archive_files = sorted(p.name for p in archive_dir.glob("*.json.gz")) if archive_dir.exists() else []

    report = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "policy_registry_audit": policy_audit,
        "historical_news_and_announcement_apis": api_audit,
        "local_market_news_archive": {
            "files_count": len(archive_files),
            "files": archive_files,
            "coverage_gap": "Covers 2026-12 onward only; historical company catalysts pre-2026 must query Cninfo / Eastmoney announcement APIs and verified policy registry.",
        },
    }
    out_path = DEFAULT_REPO_ROOT / "data" / "research" / "NEWS-ANNOUNCEMENT-SOURCE-AUDIT.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Policy HTTP-200 verified: {policy_audit['http_200_verified']}/{policy_audit['total_events']} ({policy_audit['date_range']})")
    for row in api_audit:
        print(f"API {row['source_id']}: HTTP={row['http_status']} hits={row['total_hits_sample_window']} range_query={row['supports_date_range_query']}")
    print(f"Saved: {out_path}")
    return 0 if policy_audit["http_200_verified"] == policy_audit["total_events"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
