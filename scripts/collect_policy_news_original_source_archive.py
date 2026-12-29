#!/usr/bin/env python3
"""Archive original policy/news RSS or Atom feeds from allowlisted official domains.

Feed URLs are explicitly configured by the operator. Original feed payloads
are retained byte-for-byte; parsed publication timestamps are preserved as
source-provided strings and never replaced with fetch time.
"""
from __future__ import annotations

import os
import time
import argparse, hashlib, json, os, re, sys, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin
from urllib.error import URLError


ALLOWED_SUFFIXES = (".gov.cn", ".gov", ".gov.hk", ".gov.mo")



def _test_pause_after_checkpoint() -> None:
    pause = float(os.environ.get("COLLECTOR_TEST_PAUSE_AFTER_CHECKPOINT_SECONDS", "0"))
    if pause > 0:
        time.sleep(pause)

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




class OfficialIndexParser(HTMLParser):
    """Extract official policy/news links from an HTML index while retaining its raw bytes."""
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.items: list[dict[str, str | None]] = []
        self._href: str | None = None
        self._title: list[str] = []
        self._in_time = False
        self._time_value: str | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "a" and attrs.get("href"):
            self._href = attrs["href"]
            self._title = []
            self._time_value = None
        elif tag.lower() == "time":
            self._in_time = True
            self._time_value = attrs.get("datetime")

    def handle_data(self, data):
        if self._href is not None:
            self._title.append(data)
        if self._in_time and not self._time_value:
            self._time_value = data.strip() or None

    def handle_endtag(self, tag):
        if tag.lower() == "time":
            self._in_time = False
        if tag.lower() == "a" and self._href is not None:
            link = urljoin(self.base_url, self._href)
            title = " ".join(" ".join(self._title).split())
            host = urllib.parse.urlparse(link).hostname or ""
            if title and urllib.parse.urlparse(link).scheme == "https" and any(
                host.lower() == suffix.lstrip(".") or host.lower().endswith(suffix)
                for suffix in ALLOWED_SUFFIXES
            ):
                self.items.append({
                    "title": title,
                    "link": link,
                    "guid": link,
                    "source_published_at": self._time_value or _date_from_text(title),
                    "description": None,
                })
            self._href = None
            self._title = []
            self._time_value = None


def _date_from_text(value: str) -> str | None:
    match = re.search(r"20\\d{2}[-年/.]\\d{1,2}[-月/.]\\d{1,2}日?", value)
    return match.group(0) if match else None


def parse_official_source(payload: bytes, source_url: str) -> list[dict[str, str | None]]:
    """Parse RSS/Atom, official JSON index data, or HTML listings; never invent publication time."""
    try:
        decoded = json.loads(payload.decode("utf-8-sig"))
        if isinstance(decoded, list):
            items = []
            for entry in decoded:
                if not isinstance(entry, dict):
                    continue
                title = str(entry.get("TITLE") or entry.get("title") or "").strip()
                raw_link = entry.get("URL") or entry.get("url") or entry.get("link")
                if not title or not isinstance(raw_link, str) or not raw_link.strip():
                    continue
                link = urljoin(source_url, raw_link.strip())
                try:
                    validate_url(link)
                except ValueError:
                    continue
                items.append({
                    "title": title,
                    "link": link,
                    "guid": str(entry.get("DOCID") or entry.get("guid") or link),
                    "source_published_at": str(
                        entry.get("DOCRELPUBTIME") or entry.get("published") or entry.get("pubDate") or ""
                    ).strip() or None,
                    "description": str(entry.get("DESCRIPTION") or entry.get("description") or "").strip() or None,
                })
            if items:
                unique = {}
                for item in items:
                    unique.setdefault(item["link"], item)
                return list(unique.values())
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    try:
        root = ET.fromstring(payload)
        if any(local_name(node.tag) in ("item", "entry") for node in root.iter()):
            return parse_feed(payload)
    except ET.ParseError:
        pass
    parser = OfficialIndexParser(source_url)
    parser.feed(payload.decode("utf-8", errors="replace"))
    parser.close()
    # Deduplicate repeated navigation links while preserving source order.
    unique = {}
    for item in parser.items:
        unique.setdefault(item["link"], item)
    return list(unique.values())

def fetch(url: str, timeout: int = 30, opener: Callable | None = None) -> bytes:
    validate_url(url)
    open_fn = opener or urllib.request.urlopen
    request = urllib.request.Request(url, headers={"User-Agent": "LongXingPolicyArchive/1.0"})
    with open_fn(request, timeout=timeout) as response:
        return response.read()


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)
    try:
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        pass


def atomic_write_json(path: Path, payload: dict) -> None:
    atomic_write_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def collect(feed_urls: list[str], output_dir: Path, opener: Callable | None = None, *, archive_articles: bool = False, max_articles: int = 0, article_opener: Callable | None = None) -> dict:
    if not feed_urls:
        raise ValueError("at least one official feed URL is required")
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = output_dir / "raw"
    snapshots_dir = output_dir / "snapshots"
    raw_dir.mkdir(exist_ok=True)
    snapshots_dir.mkdir(exist_ok=True)
    items_path = output_dir / "policy_feed_items.jsonl"
    checkpoint_path = output_dir / "checkpoint.json"
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("schema_version") != 1 or not isinstance(checkpoint.get("snapshots"), list):
            raise ValueError("invalid policy-feed checkpoint; refusing unsafe restart")
    else:
        checkpoint = {"schema_version": 1, "snapshots": [], "articles": []}
        atomic_write_json(checkpoint_path, checkpoint)
        _test_pause_after_checkpoint()
    checkpoint.setdefault("articles", [])
    known = {x.get("snapshot_key"): x for x in checkpoint["snapshots"] if isinstance(x, dict)}
    known_articles = {x.get("link"): x for x in checkpoint["articles"] if isinstance(x, dict)}
    sources = []
    counts = {"feeds_acquired": 0, "items": 0, "failed": 0, "unchanged": 0, "recovered": 0,
              "article_pages_archived": 0, "article_pages_unchanged": 0, "article_fetch_failed": 0}

    for url in sorted(set(feed_urls)):
        source = {"url": url, "captured_at": datetime.now(timezone.utc).isoformat()}
        try:
            payload = fetch(url, opener=opener)
            raw_hash = sha256_bytes(payload)
            prefix = payload.lstrip()[:1000].lower()
            if prefix.startswith((b"{", b"[")):
                extension = ".json"
            elif b"<html" in prefix or b"<!doctype html" in prefix:
                extension = ".html"
            else:
                extension = ".xml"
            raw_name = raw_hash + extension
            raw_path = raw_dir / raw_name
            snapshot_key = hashlib.sha256((url + "\0" + raw_hash).encode("utf-8")).hexdigest()
            snapshot_path = snapshots_dir / (snapshot_key + ".jsonl")
            prior = known.get(snapshot_key)

            if snapshot_path.is_file() and raw_path.is_file() and sha256_bytes(raw_path.read_bytes()) == raw_hash:
                if prior is None:
                    recovered = {
                        "snapshot_key": snapshot_key, "source_url": url,
                        "raw_file": f"raw/{raw_name}", "raw_sha256": raw_hash,
                        "items_file": f"snapshots/{snapshot_path.name}",
                        "item_count": sum(1 for line in snapshot_path.read_text(encoding="utf-8").splitlines() if line.strip()),
                        "captured_at": source["captured_at"],
                    }
                    checkpoint["snapshots"].append(recovered)
                    known[snapshot_key] = recovered
                    atomic_write_json(checkpoint_path, checkpoint)
                    _test_pause_after_checkpoint()
                    source.update(status="recovered_snapshot", **recovered)
                    counts["recovered"] += 1
                else:
                    source.update(status="unchanged", **prior)
                    counts["unchanged"] += 1
                sources.append(source)
                continue

            if not raw_path.is_file() or sha256_bytes(raw_path.read_bytes()) != raw_hash:
                atomic_write_bytes(raw_path, payload)
            parsed = parse_official_source(payload, url)
            captured_at = source["captured_at"]
            if archive_articles:
                selected_items = parsed[:max_articles] if max_articles > 0 else parsed
                for item in selected_items:
                    link = item.get("link")
                    if not isinstance(link, str) or not link:
                        continue
                    prior_article = known_articles.get(link)
                    if prior_article:
                        prior_path = output_dir / prior_article.get("raw_file", "")
                        if prior_path.is_file() and sha256_bytes(prior_path.read_bytes()) == prior_article.get("raw_sha256"):
                            counts["article_pages_unchanged"] += 1
                            continue
                    try:
                        article_payload = fetch(link, opener=article_opener or opener)
                        article_hash = sha256_bytes(article_payload)
                        prefix_article = article_payload.lstrip()[:32].lower()
                        extension_article = ".pdf" if prefix_article.startswith(b"%pdf") else ".html"
                        article_name = article_hash + extension_article
                        article_path = raw_dir / "articles" / article_name
                        atomic_write_bytes(article_path, article_payload)
                        article_record = {
                            "link": link, "title": item.get("title"),
                            "source_published_at": item.get("source_published_at"),
                            "raw_file": f"raw/articles/{article_name}",
                            "raw_sha256": article_hash,
                            "captured_at": datetime.now(timezone.utc).isoformat(),
                            "status": "acquired",
                        }
                        checkpoint["articles"] = [
                            x for x in checkpoint["articles"]
                            if not isinstance(x, dict) or x.get("link") != link
                        ] + [article_record]
                        known_articles[link] = article_record
                        atomic_write_json(checkpoint_path, checkpoint)
                        _test_pause_after_checkpoint()
                        counts["article_pages_archived"] += 1
                    except Exception as article_exc:
                        counts["article_fetch_failed"] += 1
                        counts["failed"] += 1
                        article_record = {
                            "link": link, "title": item.get("title"),
                            "source_published_at": item.get("source_published_at"),
                            "status": "failed",
                            "error": f"{type(article_exc).__name__}: {article_exc}",
                        }
                        checkpoint["articles"] = [
                            x for x in checkpoint["articles"]
                            if not isinstance(x, dict) or x.get("link") != link
                        ] + [article_record]
                        known_articles[link] = article_record
                        atomic_write_json(checkpoint_path, checkpoint)
                        _test_pause_after_checkpoint()
            snapshot_lines = []
            for item in parsed:
                snapshot_lines.append(json.dumps({
                    "source_url": url,
                    "raw_payload_sha256": raw_hash,
                    "captured_at": captured_at,
                    "source_item": item,
                }, ensure_ascii=False) + "\n")
            atomic_write_bytes(snapshot_path, "".join(snapshot_lines).encode("utf-8"))
            snapshot = {
                "snapshot_key": snapshot_key, "source_url": url,
                "raw_file": f"raw/{raw_name}", "raw_sha256": raw_hash,
                "items_file": f"snapshots/{snapshot_path.name}",
                "item_count": len(parsed), "captured_at": captured_at,
            }
            if prior is None:
                checkpoint["snapshots"].append(snapshot)
            else:
                checkpoint["snapshots"] = [
                    snapshot if x.get("snapshot_key") == snapshot_key else x
                    for x in checkpoint["snapshots"]
                ]
            known[snapshot_key] = snapshot
            # Raw payload and immutable snapshot JSONL are durable before checkpoint commit.
            atomic_write_json(checkpoint_path, checkpoint)
            _test_pause_after_checkpoint()
            source.update(status="acquired", **snapshot)
            counts["feeds_acquired"] += 1
            counts["items"] += len(parsed)
        except Exception as exc:
            source.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            counts["failed"] += 1
        sources.append(source)

    # Rebuild feed-item and original-article indexes deterministically from durable snapshots.
    aggregate = b"".join(path.read_bytes() for path in sorted(snapshots_dir.glob("*.jsonl")))
    atomic_write_bytes(items_path, aggregate)
    article_index_path = output_dir / "policy_original_articles.jsonl"
    article_lines = [
        json.dumps(article, ensure_ascii=False) + "\n"
        for article in sorted(checkpoint.get("articles", []), key=lambda x: str(x.get("link", "")))
        if isinstance(article, dict)
    ]
    atomic_write_bytes(article_index_path, "".join(article_lines).encode("utf-8"))
    manifest = {
        "dataset_id": "policy_news_original_source_archive",
        "source_policy": "HTTPS official-domain RSS/Atom, JSON index, and HTML listing sources",
        "sources": sources, "counts": counts,
        "snapshots": checkpoint["snapshots"],
        "items_file": items_path.name,
        "items_sha256": sha256_bytes(items_path.read_bytes()),
        "original_articles_file": article_index_path.name,
        "original_articles_sha256": sha256_bytes(article_index_path.read_bytes()),
        "original_articles": len(checkpoint.get("articles", [])),
        "article_archive_mode": "bounded" if max_articles > 0 else ("all_items" if archive_articles else "disabled"),
        "article_limit": max_articles if max_articles > 0 else None,
        "checkpoint_file": checkpoint_path.name,
        "checkpoint_sha256": sha256_bytes(checkpoint_path.read_bytes()),
        "strict_pit_ready": False,
        "pit_note": "Source publication time is preserved verbatim when supplied; source semantics and completeness require validation.",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Only operator-configured feeds are covered; this is not a complete government policy corpus.",
            "Feeds may omit historical items or alter content; periodic snapshots are required.",
            "Identical feed snapshots are idempotently skipped; changed payloads are retained as new immutable snapshots.",
            "A feed's published/updated field must be validated against the original notice page.",
            "Original page/PDF archival is optional and checkpointed per document; source timestamps still require PIT validation."
        ]
    }
    atomic_write_json(output_dir / "manifest.json", manifest)
    return manifest

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feeds-file", required=True, type=Path,
                        help="one official HTTPS RSS/Atom URL per line")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/policy-news"))
    parser.add_argument("--archive-articles", action="store_true", help="fetch and preserve original official notice pages/PDFs")
    parser.add_argument("--max-articles", type=int, default=0, help="bounded article cap; 0 means all selected feed items")
    args = parser.parse_args()
    if args.max_articles < 0:
        parser.error("--max-articles must be nonnegative")
    try:
        urls = [x.strip() for x in args.feeds_file.read_text(encoding="utf-8").splitlines()
                if x.strip() and not x.lstrip().startswith("#")]
        result = collect(urls, args.output_dir, archive_articles=args.archive_articles, max_articles=args.max_articles)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
