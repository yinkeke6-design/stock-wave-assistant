#!/usr/bin/env python3
"""Archive original policy/news RSS or Atom feeds from allowlisted official domains.

Feed URLs are explicitly configured by the operator. Original feed payloads
are retained byte-for-byte; parsed publication timestamps are preserved as
source-provided strings and never replaced with fetch time.
"""
from __future__ import annotations
import argparse, hashlib, json, sys, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.error import URLError


ALLOWED_SUFFIXES = (".gov.cn", ".gov", ".gov.hk", ".gov.mo")


def validate_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("only absolute HTTPS feed URLs are accepted")
    host = parsed.hostname.lower()
    if not any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in ALLOWED_SUFFIXES):
        raise ValueError(f"non-official domain rejected: {host}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(payload: bytes) -> list[dict[str, str | None]]:
    root = ET.fromstring(payload)
    entries = []
    for node in root.iter():
        if local_name(node.tag) not in ("item", "entry"):
            continue
        fields: dict[str, str | None] = {}
        for child in list(node):
            key = local_name(child.tag)
            value = (child.text or "").strip() or None
            if key == "link" and value is None:
                value = child.attrib.get("href")
            if key in ("title", "link", "guid", "id", "pubdate", "published", "updated", "date", "description"):
                fields[key] = value
        entries.append({
            "title": fields.get("title"),
            "link": fields.get("link"),
            "guid": fields.get("guid") or fields.get("id"),
            "source_published_at": fields.get("pubdate") or fields.get("published") or fields.get("date") or fields.get("updated"),
            "description": fields.get("description"),
        })
    return entries


def fetch(url: str, timeout: int = 30, opener: Callable | None = None) -> bytes:
    validate_url(url)
    open_fn = opener or urllib.request.urlopen
    request = urllib.request.Request(url, headers={"User-Agent": "LongXingPolicyArchive/1.0"})
    with open_fn(request, timeout=timeout) as response:
        return response.read()


def collect(feed_urls: list[str], output_dir: Path, opener: Callable | None = None) -> dict:
    if not feed_urls:
        raise ValueError("at least one official feed URL is required")
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = output_dir / "raw"
    raw_dir.mkdir(exist_ok=True)
    items_path = output_dir / "policy_feed_items.jsonl"
    sources, counts = [], {"feeds_acquired": 0, "items": 0, "failed": 0}
    with items_path.open("a", encoding="utf-8") as out:
        for url in sorted(set(feed_urls)):
            source = {"url": url, "captured_at": datetime.now(timezone.utc).isoformat()}
            try:
                payload = fetch(url, opener=opener)
                parsed = parse_feed(payload)
                raw_name = sha256_bytes(payload) + ".xml"
                (raw_dir / raw_name).write_bytes(payload)
                for item in parsed:
                    out.write(json.dumps({
                        "source_url": url,
                        "raw_payload_sha256": raw_name[:-4],
                        "captured_at": source["captured_at"],
                        "source_item": item,
                    }, ensure_ascii=False) + "\n")
                source.update(status="acquired", item_count=len(parsed),
                              raw_file=f"raw/{raw_name}", raw_sha256=raw_name[:-4])
                counts["feeds_acquired"] += 1
                counts["items"] += len(parsed)
            except Exception as exc:
                source.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                counts["failed"] += 1
            sources.append(source)
            out.flush()
    manifest = {
        "dataset_id": "policy_news_original_source_archive",
        "source_policy": "HTTPS official-domain RSS/Atom feeds only",
        "sources": sources, "counts": counts,
        "items_file": items_path.name,
        "items_sha256": sha256_bytes(items_path.read_bytes()),
        "strict_pit_ready": False,
        "pit_note": "Source publication time is preserved verbatim when supplied; source semantics and completeness require validation.",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Only operator-configured feeds are covered; this is not a complete government policy corpus.",
            "Feeds may omit historical items or alter content; periodic snapshots are required.",
            "A feed's published/updated field must be validated against the original notice page.",
            "Original page/PDF archival and stable document identifiers require a follow-on resolver."
        ]
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feeds-file", required=True, type=Path,
                        help="one official HTTPS RSS/Atom URL per line")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/policy-news"))
    args = parser.parse_args()
    try:
        urls = [x.strip() for x in args.feeds_file.read_text(encoding="utf-8").splitlines()
                if x.strip() and not x.lstrip().startswith("#")]
        result = collect(urls, args.output_dir)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
