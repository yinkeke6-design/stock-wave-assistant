#!/usr/bin/env python3
"""Probe the official BSE listed-company roster with hash-verified page resume.

The endpoint is a current listed-company snapshot, not a historical or
delisted-security master. The manifest deliberately preserves that limitation.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, os, re, time
from pathlib import Path
import requests

URL = "https://www.bse.cn/nqxxController/nqxxCnzq.do"
REFERER = "https://www.bse.cn/nq/listedcompany.html"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": REFERER,
    "Accept": "application/json, text/javascript, */*; q=0.01",
}
MAX_PAGES = 100


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(raw)
    with tmp.open("rb") as stream:
        os.fsync(stream.fileno())
    tmp.replace(path)


def parse_payload(raw: str) -> dict:
    text = raw.strip().removesuffix(";")
    match = re.fullmatch(r"[A-Za-z_$][\w$]*\((.*)\)", text, re.S)
    if match:
        text = match.group(1)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"official BSE response is not JSON/JSONP: {raw[:120]!r}") from exc
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise ValueError("official BSE response has no page object")
    page = payload[0]
    if "totalPages" not in page or not isinstance(page.get("content"), list):
        raise ValueError("official BSE response lacks totalPages/content")
    pages = int(page["totalPages"])
    if pages < 1 or pages > MAX_PAGES:
        raise ValueError(f"invalid official BSE totalPages={pages}")
    if not all(isinstance(row, dict) for row in page["content"]):
        raise ValueError("official BSE content contains non-object rows")
    return page


def snapshot_token(page: dict) -> str | None:
    values = [str(row.get("xxjsrq")).strip() for row in page.get("content", [])
              if row.get("xxjsrq") not in (None, "")]
    return values[0] if values and len(set(values)) == 1 else None


def request_page(page: int, attempts: int = 3) -> tuple[bytes, dict]:
    """Read a page with a cookie from the official listing page.

    A 3xx from the API is treated only as a possible WAF-cookie refresh signal;
    arbitrary Location targets are never followed.
    """
    data = {
        "page": str(page), "typejb": "T", "xxfcbj[]": "2", "xxzqdm": "",
        "sortfield": "xxzqdm", "sorttype": "asc",
    }
    session = requests.Session()
    session.headers.update(HEADERS)
    last = None
    try:
        for attempt in range(attempts):
            try:
                landing = session.get(REFERER, timeout=20, allow_redirects=False)
                if landing.status_code not in (200, 301, 302, 307, 308):
                    landing.raise_for_status()
                response = session.post(
                    URL, data=data,
                    headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
                    timeout=20, allow_redirects=False,
                )
                if response.status_code in (301, 302, 307, 308):
                    if attempt + 1 < attempts:
                        continue
                    raise RuntimeError(f"BSE endpoint returned HTTP {response.status_code} after landing refresh")
                response.raise_for_status()
                return response.content, dict(response.headers)
            except Exception as exc:
                last = exc
                if attempt + 1 < attempts:
                    time.sleep(attempt + 1)
        raise RuntimeError(f"official BSE page {page} failed: {type(last).__name__}: {last}")
    finally:
        session.close()


def collect(output: Path, page_fetcher=None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    page_dir = output / "official-bse-pages"
    page_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output / "checkpoint.json"
    fetch = page_fetcher or request_page
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    cached_records = {int(x["page"]): x for x in checkpoint.get("page_payloads", [])
                      if isinstance(x, dict) and str(x.get("page", "")).isdigit()}
    cached_pages = {}
    for page_no, record in list(cached_records.items()):
        raw_path = output / str(record.get("path") or "__missing__")
        try:
            raw = raw_path.read_bytes()
            if sha256(raw) != record.get("sha256"):
                continue
            parsed = parse_payload(raw.decode("utf-8", "replace"))
            if checkpoint.get("total_pages") and int(parsed["totalPages"]) != int(checkpoint["total_pages"]):
                continue
            if checkpoint.get("snapshot_date") and snapshot_token(parsed) not in (None, checkpoint.get("snapshot_date")):
                continue
            cached_pages[page_no] = (raw, parsed, record)
        except Exception:
            continue

    # Refresh page zero on each run. If the source snapshot or page count changed,
    # discard cached pages rather than mixing two roster snapshots.
    fresh_page_zero = True
    try:
        first_raw, first_headers = fetch(0)
        first_page = parse_payload(first_raw.decode("utf-8", "replace"))
    except Exception:
        if 0 not in cached_pages:
            raise
        first_raw, first_page, first_record = cached_pages[0]
        first_headers = {}
        fresh_page_zero = False

    total_pages = int(first_page["totalPages"])
    current_snapshot = snapshot_token(first_page)
    old_snapshot = checkpoint.get("snapshot_date")
    old_total = checkpoint.get("total_pages")
    snapshot_changed = (
        (old_total is not None and int(old_total) != total_pages)
        or ((old_snapshot is not None or current_snapshot is not None) and old_snapshot != current_snapshot)
    )
    if snapshot_changed:
        cached_pages = {}
        cached_records = {}

    page_hashes = []
    all_rows = []
    for page_no in range(total_pages):
        if page_no == 0:
            raw, page, headers = first_raw, first_page, first_headers
        elif page_no in cached_pages:
            raw, page, record = cached_pages[page_no]
            headers = {}
        else:
            raw, headers = fetch(page_no)
            page = parse_payload(raw.decode("utf-8", "replace"))
            reported = int(page["totalPages"])
            if reported != total_pages:
                raise RuntimeError(f"totalPages changed during pagination: {total_pages} -> {reported}")
            token = snapshot_token(page)
            if current_snapshot and token and token != current_snapshot:
                raise RuntimeError(f"official BSE snapshot changed within pagination: {current_snapshot} -> {token}")
            time.sleep(0.2)

        if int(page["totalPages"]) != total_pages:
            raise RuntimeError(f"totalPages changed during pagination: {total_pages} -> {page['totalPages']}")
        token = snapshot_token(page)
        if current_snapshot and token and token != current_snapshot:
            raise RuntimeError(f"official BSE snapshot changed within pagination: {current_snapshot} -> {token}")
        if page_no + 1 < total_pages and not page["content"]:
            raise RuntimeError(f"official BSE page {page_no} unexpectedly empty before totalPages")
        raw_path = page_dir / f"page-{page_no:04d}.json"
        atomic_write(raw_path, raw)
        record = {
            "page": page_no, "rows": len(page["content"]), "sha256": sha256(raw),
            "path": str(raw_path.relative_to(output)),
            "etag": headers.get("ETag") or headers.get("Etag"),
            "last_modified": headers.get("Last-Modified"),
        }
        page_hashes.append(record)
        all_rows.extend(page["content"])
        state = {
            "schema": "longxing.bse-official-current-universe-checkpoint.v1",
            "total_pages": total_pages,
            "snapshot_date": current_snapshot,
            "snapshot_freshness_verified": fresh_page_zero,
            "completed_pages": [x["page"] for x in page_hashes],
            "page_payloads": page_hashes,
        }
        atomic_write(checkpoint_path, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode())

    if len(page_hashes) != total_pages:
        raise RuntimeError("official BSE pagination incomplete")
    normalized = {}
    for row in all_rows:
        code = str(row.get("xxzqdm") or "").strip()
        if not code.isdigit() or len(code) != 6:
            raise RuntimeError(f"invalid BSE security code in official response: {code!r}")
        if code in normalized:
            raise RuntimeError(f"duplicate BSE security code across pages: {code}")
        normalized[code] = row

    csv_path = output / "bse_securities.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["code", "name", "list_date", "list_date_source_field"])
        for code, row in sorted(normalized.items()):
            date_field = "xxgprq" if row.get("xxgprq") else ("fxssrq" if row.get("fxssrq") else "")
            writer.writerow([code, row.get("xxzqjc", ""), row.get(date_field) if date_field else "", date_field])

    manifest = {
        "schema": "longxing.bse-official-current-universe.v1",
        "source": "Beijing Stock Exchange official listed-company endpoint",
        "source_url": URL, "referer": REFERER, "source_authenticity_verified": True,
        "snapshot_date": current_snapshot,
        "snapshot_freshness_verified": fresh_page_zero,
        "pages_expected": total_pages, "pages_fetched": len(page_hashes),
        "reported_rows": len(all_rows), "unique_rows": len(normalized),
        "current_universe_complete": len(page_hashes) == total_pages and len(all_rows) == len(normalized) and fresh_page_zero,
        "coverage_complete": False, "historical_identity_complete": False,
        "historical_delisted_bse_coverage": False, "page_payloads": page_hashes,
        "listing_date_field_mapping": {"xxgprq": "挂牌日期", "fxssrq": "发行上市日期", "preferred": "xxgprq", "fallback": "fxssrq"},
        "csv": {"path": csv_path.name, "sha256": sha256(csv_path.read_bytes()), "rows": len(normalized)},
        "checkpoint": {"path": checkpoint_path.name, "sha256": sha256(checkpoint_path.read_bytes()),
                       "completed_pages": len(page_hashes), "expected_pages": total_pages},
        "limitation": "Official current listed-company roster only; no historical BSE issuer master, delisted issuers, or per-session expected/observed/suspended reconciliation."
    }
    atomic_write(output / "bse_probe_manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode())
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="artifacts/market-breadth/bse-current")
    args = parser.parse_args()
    try:
        report = collect(Path(args.output))
    except Exception as exc:
        print(f"official BSE probe failed: {type(exc).__name__}: {exc}")
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["current_universe_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
