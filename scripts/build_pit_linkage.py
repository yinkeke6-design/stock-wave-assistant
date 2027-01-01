#!/usr/bin/env python3
"""Build a point-in-time event index from preserved market-information snapshots."""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse

UTC = dt.timezone.utc
CHINA = dt.timezone(dt.timedelta(hours=8))
SOURCE_DEFAULTS = {
    "policy": ("gov_policy_library", "https://sousuo.www.gov.cn/zcwjk/policyDocumentLibrary"),
    "news": ("news_feed", "https://finance.sina.com.cn/"),
    "announcements": ("cninfo_announcement", "https://www.cninfo.com.cn/"),
}
EVENT_TYPES = {
    "政策": "POLICY",
    "监管诉讼": "LITIGATION",
    "债务流动性": "OTHER",
    "定期报告": "FINANCIAL_REPORT",
    "业绩财务": "EARNINGS",
    "并购股权": "MNA",
    "订单经营": "ORDER",
    "股东资本运作": "BUYBACK",
    "停复牌事项": "OTHER",
}
INDUSTRY_KEYWORDS = {
    "人工智能": ("人工智能", "大模型", "生成式人工智能", "生成式AI", "智能算力", "算力", "数据中心"),
    "半导体": ("半导体", "集成电路", "芯片", "晶圆", "封装测试"),
    "机器人": ("机器人", "具身智能", "工业机器人"),
    "新能源": ("新能源", "储能", "光伏", "风电", "氢能", "动力电池"),
    "低空经济": ("低空经济", "低空飞行", "无人机", "eVTOL"),
    "商业航天": ("商业航天", "卫星互联网", "卫星", "火箭"),
    "汽车": ("新能源汽车", "智能网联汽车", "自动驾驶", "汽车产业"),
    "医药医疗": ("创新药", "生物医药", "医疗器械", "医药", "医疗"),
}
SENTIMENTS = {
    "positive": "POSITIVE",
    "negative": "NEGATIVE",
    "mixed": "MIXED",
    "unclear": "UNKNOWN",
}
SOURCE_TIERS = {
    "gov_policy_library": ("A", True),
    "sse_e_interaction": ("B", True),
    "cninfo_irm": ("B", True),
    "cninfo_announcement": ("A", True),
    "eastmoney_announcement": ("B", False),
}


def parse_publication(value: object) -> tuple[str | None, str, str | None]:
    """Return normalized timestamp, precision and valid source timestamp."""
    raw = str(value or "").strip()
    if not raw:
        return None, "UNKNOWN", None
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", raw):
        try:
            stamp = dt.datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=CHINA)
        except ValueError:
            return None, "UNKNOWN", None
        return stamp.isoformat(), "DATE_ONLY", stamp.astimezone(UTC).isoformat()
    try:
        stamp = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None, "UNKNOWN", None
    if stamp.tzinfo is None:
        return None, "UNKNOWN", None
    precision = "SECOND" if re.search(r":\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?$", raw) else "MINUTE"
    return stamp.isoformat(), precision, stamp.astimezone(UTC).isoformat()


def parse_date_only(value: object) -> tuple[str | None, str | None]:
    raw = str(value or "").strip()
    match = re.match(r"^(20\d{2}-\d{2}-\d{2})", raw)
    if not match:
        return None, None
    try:
        stamp = dt.datetime.strptime(match.group(1), "%Y-%m-%d").replace(tzinfo=CHINA)
    except ValueError:
        return None, None
    return stamp.isoformat(), stamp.astimezone(UTC).isoformat()


def valid_http_url(value: object) -> str | None:
    url = str(value or "").strip()
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else None


def normalized_events(snapshot: dict, archive_name: str) -> tuple[list[dict], dict]:
    captured_raw = snapshot.get("captured_at_utc")
    try:
        captured = dt.datetime.fromisoformat(str(captured_raw).replace("Z", "+00:00"))
        if captured.tzinfo is None:
            raise ValueError("capture timestamp has no timezone")
    except (TypeError, ValueError):
        return [], {"archive": archive_name, "status": "TIME_UNCERTAIN", "reason": "captured_at_utc missing or invalid"}

    captured_at = captured.isoformat()
    events: list[dict] = []
    seen: set[tuple[str, str, str, str]] = set()
    counts: dict[str, int] = {}
    sources = snapshot.get("sources")
    if not isinstance(sources, dict):
        return [], {"archive": archive_name, "status": "DATA_INSUFFICIENT", "reason": "sources missing"}

    for domain, (default_id, default_url) in SOURCE_DEFAULTS.items():
        source = sources.get(domain)
        payload = source.get("payload") if isinstance(source, dict) else None
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            source_id = str(item.get("sourceId") or default_id).strip()
            source_url = valid_http_url(item.get("url")) or default_url
            code = str(item.get("code") or "").strip()
            key = (source_id, source_url, code, title)
            if not title or key in seen:
                continue
            seen.add(key)

            raw_publication = item.get("publishedAt") or item.get("date")
            first_public_at, precision, source_published_at = parse_publication(raw_publication)
            status = "AVAILABLE" if precision in {"SECOND", "MINUTE"} else (
                "PARTIAL" if precision == "DATE_ONLY" else "TIME_UNCERTAIN"
            )
            reason = None
            if domain == "policy":
                first_public_at, source_published_at = parse_date_only(item.get("date"))
                precision = "DATE_ONLY" if first_public_at else "UNKNOWN"
                status = "PARTIAL" if first_public_at else "TIME_UNCERTAIN"
                reason = "Official policy record exposes a date but no intraday publication time" if first_public_at else None
            elif domain == "news":
                if precision in {"SECOND", "MINUTE"} and str(raw_publication).startswith("20") and "T00:00:00" in str(raw_publication):
                    first_public_at, source_published_at = parse_date_only(raw_publication)
                    precision = "DATE_ONLY" if first_public_at else "UNKNOWN"
                status = "TIME_UNCERTAIN"
                reason = "News adapter may derive the timestamp from a URL; original publication time is not independently verified"
            elif source_id == "eastmoney_announcement":
                first_public_at, source_published_at = parse_date_only(raw_publication)
                precision = "DATE_ONLY" if first_public_at else "UNKNOWN"
                status = "PARTIAL" if first_public_at else "TIME_UNCERTAIN"
                reason = "Announcement adapter does not preserve independently verified intraday publication precision"
            elif source_id == "sse_e_interaction" and str(raw_publication or "").endswith("T00:00:00.000Z"):
                first_public_at, source_published_at = parse_date_only(raw_publication)
                precision = "DATE_ONLY" if first_public_at else "UNKNOWN"
                status = "PARTIAL" if first_public_at else "TIME_UNCERTAIN"
                reason = "Interaction record exposes date-only publication precision"
            if first_public_at:
                public_time = dt.datetime.fromisoformat(first_public_at)
                if public_time.astimezone(UTC) > captured.astimezone(UTC):
                    status = "TIME_UNCERTAIN"
                    reason = "Source publication value is later than the archive capture"

            tier, original = SOURCE_TIERS.get(source_id, ("C", False))
            event_category = str(item.get("eventCategory") or "").strip()
            if domain == "policy":
                event_type = "POLICY"
            else:
                event_type = EVENT_TYPES.get(event_category, "OTHER")
            sentiment = SENTIMENTS.get(str(item.get("sentiment") or "").lower(), "UNKNOWN")
            digest = hashlib.sha256(
                "|".join((snapshot.get("snapshot_id", archive_name), source_id, source_url, code, title)).encode("utf-8")
            ).hexdigest()[:24]
            entities = []
            if re.fullmatch(r"\d{6}", code):
                entities.append({
                    "entity_id": code,
                    "entity_type": "SECURITY",
                    "entity_role": "issuer explicitly named by source record",
                    "confidence_band": "HIGH",
                    "mapping_method": "explicit_security_code",
                })
            tags = item.get("tags")
            if isinstance(tags, list):
                for tag in tags:
                    if str(tag).strip():
                        entities.append({
                            "entity_id": str(tag).strip(),
                            "entity_type": "INDUSTRY",
                            "entity_role": "source tag only; not a verified company exposure",
                            "confidence_band": "LOW",
                            "mapping_method": "source_industry_tag",
                        })
            if domain == "news":
                searchable = " ".join((title, str(item.get("summary") or ""))).lower()
                existing_tags = {entity["entity_id"] for entity in entities if entity["entity_type"] == "INDUSTRY"}
                for industry, keywords in INDUSTRY_KEYWORDS.items():
                    if industry not in existing_tags and any(word.lower() in searchable for word in keywords):
                        entities.append({
                            "entity_id": industry,
                            "entity_type": "INDUSTRY",
                            "entity_role": "keyword candidate only; not a verified industry impact",
                            "confidence_band": "LOW",
                            "mapping_method": "news_keyword_candidate",
                        })
            events.append({
                "event_id": digest,
                "event_type": event_type,
                "event_title": title,
                "event_summary": str(item.get("summary") or "") or None,
                "first_public_at": first_public_at,
                "source_published_at": source_published_at,
                "source_published_at_raw": str(raw_publication) if raw_publication is not None else None,
                "captured_at": captured_at,
                "known_at": captured_at,
                "time_precision": precision,
                "source_timezone": "Asia/Shanghai" if precision == "DATE_ONLY" else None,
                "sentiment_label": sentiment,
                "evidence_tier": tier,
                "data_status": status,
                "missing_reason": reason or ("Publication time absent or unparseable" if precision == "UNKNOWN" else (
                    "Source exposes date only; use captured_at as the earliest system-known time"
                    if precision == "DATE_ONLY" else None
                )),
                "version_id": str(item.get("version_id") or snapshot.get("snapshot_id") or archive_name),
                "content_hash": hashlib.sha256(title.encode("utf-8")).hexdigest(),
                "sources": [{
                    "source_id": source_id,
                    "source_url": source_url,
                    "source_published_at": source_published_at,
                    "captured_at": captured_at,
                    "is_original_source": original,
                    "source_tier": tier,
                    "verification_status": "VERIFIED" if tier == "A" and status != "TIME_UNCERTAIN" else (
                        "TIME_UNCERTAIN" if status == "TIME_UNCERTAIN" else "UNVERIFIED"
                    ),
                }],
                "entities": entities,
            })
            counts[source_id] = counts.get(source_id, 0) + 1

    return events, {
        "archive": archive_name,
        "status": "AVAILABLE",
        "captured_at": captured_at,
        "event_count": len(events),
        "source_counts": counts,
    }


def build(archive_dir: Path, registry_path: Path | None = None) -> dict:
    if not archive_dir.is_dir():
        raise FileNotFoundError(f"Archive directory does not exist: {archive_dir}")
    archive_paths = sorted(archive_dir.glob("market-news-*.json.gz"))
    if not archive_paths:
        raise RuntimeError(f"No preserved market-news snapshots found in {archive_dir}")
    events: list[dict] = []
    snapshots = []
    for path in archive_paths:
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                snapshot = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            snapshots.append({"archive": path.name, "status": "FETCH_FAILED", "reason": str(exc)})
            continue
        rows, summary = normalized_events(snapshot, path.name)
        events.extend(rows)
        snapshots.append(summary)
    if not any(row.get("status") == "AVAILABLE" for row in snapshots):
        raise RuntimeError(f"No valid preserved snapshots found in {archive_dir}")
    events.sort(key=lambda row: (row["known_at"], row["event_id"]))
    source_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    for event in events:
        for source in event["sources"]:
            key = source["source_id"]
            source_counts[key] = source_counts.get(key, 0) + 1
        key = event["data_status"]
        status_counts[key] = status_counts.get(key, 0) + 1
    registry = {}
    if registry_path:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    return {
        "schema_version": 1,
        "generated_at_utc": dt.datetime.now(UTC).isoformat(),
        "archive_dir": str(archive_dir),
        "six_dimension_coverage": registry.get("six_dimension_coverage", {}),
        "coverage": {
            "archives_seen": len(snapshots),
            "archives_with_events": sum(1 for row in snapshots if row.get("event_count", 0)),
            "event_observations": len(events),
            "observations_by_source": source_counts,
            "observations_by_time_status": status_counts,
            "company_codes_explicitly_linked": sum(
                1 for code in {
                    entity["entity_id"]
                    for event in events for entity in event["entities"]
                    if entity["entity_type"] == "SECURITY"
                }
            ),
            "company_link_observations": sum(
                1 for event in events for entity in event["entities"] if entity["entity_type"] == "SECURITY"
            ),
            "industry_candidate_observations": sum(
                1 for event in events for entity in event["entities"] if entity["entity_type"] == "INDUSTRY"
            ),
            "financial_pit_data": "NOT_COVERED",
            "business_segment_or_supply_chain_evidence": "NOT_COVERED",
            "historical_fund_flow": "NOT_COVERED",
            "limitations": [
                "Archive snapshots are observations, not proof that the source history is complete.",
                "known_at is the system capture time; do not backfill information before that time.",
                "A date-only publication value is not an intraday timestamp.",
                "Policy industry tags and board constituents are candidates, not verified company benefits.",
                "No historical PIT financial statements or business-segment evidence are included.",
            ],
        },
        "snapshots": snapshots,
        "events": events,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, default=Path("data/market-news-archive"))
    parser.add_argument("--registry", type=Path, default=Path("data/research/source-registry.json"))
    parser.add_argument("--output", type=Path, default=Path("linkage-output/pit-events.json"))
    args = parser.parse_args()
    result = build(args.archive_dir, args.registry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(result["coverage"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
