"""Policy, news, and announcement archive connector with strict PIT publication filtering."""
from __future__ import annotations

import gzip
import html as html_lib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .data_standard import (
    DEFAULT_CACHE_DIR,
    DEFAULT_REPO_ROOT,
    http_request_cached,
    norm_code,
    parse_date,
)

# Authoritative verified historical policy events index (stored in repo data/policy-events-history.json when persisted).
# Every URL here must be HTTP-200 verified and have published_date <= event_occurred_date (or exact event window).
SEED_VERIFIED_POLICIES: List[Dict[str, Any]] = [
    {
        "event_id": "EVENT-20140626-IC-GUIDELINE",
        "title": "工信部公布《国家集成电路产业发展推进纲要》（明确提出设立国家产业投资基金）",
        "event_occurred_date": "2014-06-26",
        "published_date": "2014-06-26",
        "source_org": "中央网信办/工信部/国务院",
        "source_url": "https://www.cac.gov.cn/2014-06/26/c_1111325916.htm",
        "secondary_urls": [
            {
                "url": "https://news.12371.cn/2014/06/25/ARTI1403639890744133.shtml",
                "published_date": "2014-06-25",
                "source_org": "共产党员网/国务院文件发布",
                "note": "国务院印发《国家集成电路产业发展推进纲要》，明确提出设立国家产业投资基金",
            }
        ],
        "policy_keywords": ["集成电路", "芯片", "封装", "测试", "半导体", "晶圆", "电子设备"],
        "target_sectors": ["集成电路", "半导体封装测试", "半导体设备材料"],
        "pit_note": "本条仅表示2014-06-25/26公开的推进纲要。2014-09-24发起人协议签署是另一事件，其公开报道在2014-10-14至15日；未取得该签署事件的原始公开链接前，不得把它并入本条或在2014-09-24时点视为已公开。",
    },
    {
        "event_id": "EVENT-20120709-NEV-PLAN",
        "title": "国务院关于印发节能与新能源汽车产业发展规划（2012―2020年）的通知",
        "event_occurred_date": "2012-07-09",
        "published_date": "2012-07-09",
        "source_org": "国务院(国发〔2012〕22号)",
        "source_url": "https://www.gov.cn/zwgk/2012-07/09/content_2179032.htm",
        "secondary_urls": [],
        "policy_keywords": ["新能源汽车", "纯电动", "插电式混合动力", "动力电池", "电池", "汽车", "充电"],
        "target_sectors": ["新能源汽车", "动力电池", "汽车整车与零部件"],
        "pit_note": "国务院官网2012-07-09当日公开发布原文。",
    },
]


def _extract_html_title_and_text(raw_html: str) -> Dict[str, str]:
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    if m:
        title = html_lib.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(re.sub(r"\s+", " ", cleaned)).strip()
    return {"html_title": title, "text_excerpt": cleaned[:800]}


def verify_policy_source(
    event_record: Dict[str, Any],
    asof_date: str,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fetch and verify live policy source URL with strict published_date <= asof_date enforcement."""
    asof = parse_date(asof_date)
    if not asof:
        raise ValueError(f"Invalid asof_date: {asof_date}")

    pub = parse_date(event_record.get("published_date"))
    if not pub or pub > asof:
        return {
            "status": "BLOCKED_PIT_FUTURE",
            "event_id": event_record.get("event_id"),
            "published_date": event_record.get("published_date"),
            "asof_date": asof_date,
            "reason": "Policy published_date is missing or strictly after asof_date.",
        }

    url = event_record.get("source_url") or ""
    body, meta = http_request_cached(url, cache_dir=cache_dir)
    if not body or meta.get("status") != 200:
        return {
            "status": "FAILED_FETCH",
            "event_id": event_record.get("event_id"),
            "source_url": url,
            "error": meta.get("error"),
        }

    parsed = _extract_html_title_and_text(body)
    secondary_verified = []
    for sec in event_record.get("secondary_urls", []):
        spub = parse_date(sec.get("published_date"))
        if spub and spub <= asof:
            sbody, smeta = http_request_cached(sec["url"], cache_dir=cache_dir)
            if sbody and smeta.get("status") == 200:
                sparsed = _extract_html_title_and_text(sbody)
                secondary_verified.append({
                    "url": sec["url"],
                    "published_date": sec["published_date"],
                    "source_org": sec.get("source_org"),
                    "html_title": sparsed["html_title"],
                    "fetched_at_utc": smeta.get("fetched_at_utc"),
                })

    return {
        "status": "AVAILABLE",
        "event_id": event_record.get("event_id"),
        "title": event_record.get("title"),
        "event_occurred_date": event_record.get("event_occurred_date"),
        "published_date": event_record.get("published_date"),
        "captured_at_utc": meta.get("fetched_at_utc"),
        "source_org": event_record.get("source_org"),
        "source_url": url,
        "final_url": meta.get("final_url"),
        "http_status": meta.get("status"),
        "html_title": parsed["html_title"],
        "text_excerpt": parsed["text_excerpt"],
        "policy_keywords": event_record.get("policy_keywords", []),
        "target_sectors": event_record.get("target_sectors", []),
        "pit_note": event_record.get("pit_note"),
        "secondary_sources_pit": secondary_verified,
        "confidence_level": "A_VERIFIED",
    }


def query_policy_events(
    asof_date: str,
    *,
    event_id: Optional[str] = None,
    code: Optional[str] = None,
    repo_root: Path = DEFAULT_REPO_ROOT,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Query historical verified policies + market-news-archive strictly <= asof_date."""
    asof = parse_date(asof_date)
    if not asof:
        raise ValueError(f"Invalid asof_date: {asof_date}")

    registry_path = repo_root / "data" / "policy-events-history.json"
    registry: List[Dict[str, Any]] = list(SEED_VERIFIED_POLICIES)
    if registry_path.exists():
        try:
            loaded = json.loads(registry_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                by_id = {x["event_id"]: x for x in registry if "event_id" in x}
                for item in loaded:
                    if isinstance(item, dict) and item.get("event_id"):
                        by_id[item["event_id"]] = item
                registry = list(by_id.values())
        except Exception:
            pass

    matched_policies = []
    blocked_future_count = 0
    for ev in registry:
        if event_id and ev.get("event_id") != event_id:
            continue
        pub = parse_date(ev.get("published_date"))
        occ = parse_date(ev.get("event_occurred_date"))
        if not pub or pub > asof or (occ and occ > asof):
            blocked_future_count += 1
            continue
        verified = verify_policy_source(ev, asof_date, cache_dir=cache_dir)
        if verified.get("status") == "AVAILABLE":
            matched_policies.append(verified)

    # Also scan archived market news snapshots strictly <= asof_date
    news_dir = repo_root / "data" / "market-news-archive"
    archive_items: List[Dict[str, Any]] = []
    archive_files = sorted(news_dir.glob("*.json.gz")) if news_dir.exists() else []
    normed = norm_code(code) if code else None
    seen = set()
    for p in archive_files:
        try:
            with gzip.open(p, "rt", encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            continue
        sources = snap.get("sources") or {}
        for sname in ("policy", "news", "announcements"):
            items = ((sources.get(sname) or {}).get("payload") or {}).get("items") or []
            for item in items:
                pdate = parse_date(item.get("publishedAt") or item.get("date") or item.get("pubtime"))
                if not pdate or pdate > asof:
                    continue
                icode = norm_code(item.get("code"))
                if normed and icode and icode != normed:
                    continue
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                key = (sname, pdate.isoformat(), icode or "", title)
                if key in seen:
                    continue
                seen.add(key)
                archive_items.append({
                    "source_type": sname,
                    "published_date": pdate.isoformat(),
                    "title": title,
                    "summary": str(item.get("summary") or item.get("answer") or "")[:300],
                    "url": item.get("url"),
                    "source": item.get("source") or sname,
                    "code": icode,
                })

    has_any = bool(matched_policies or archive_items)
    return {
        "status": "AVAILABLE" if has_any else "NOT_AVAILABLE",
        "asof_date": asof.isoformat(),
        "verified_policy_count": len(matched_policies),
        "verified_policies": matched_policies,
        "archive_news_files_scanned": len(archive_files),
        "archive_news_items_pit": len(archive_items),
        "archive_news_sample": sorted(archive_items, key=lambda x: x["published_date"], reverse=True)[:10],
        "blocked_future_items_count": blocked_future_count,
        "coverage_note": f"Registry contains {len(registry)} PIT-dated official policy URLs (2012-2026); {len(matched_policies)} visible <= {asof.isoformat()}. Daily market-news-archive snapshots cover Dec 2026 onward; historical pre-2026 announcements come from Cninfo & Eastmoney announcement APIs.",
    }
