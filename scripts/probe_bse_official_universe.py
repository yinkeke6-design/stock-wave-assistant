#!/usr/bin/env python3
"""Probe the official BSE listed-company roster, never Eastmoney.

The endpoint is a current listed-company snapshot, not a historical or
delisted-security master. The manifest deliberately preserves that limitation.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, re, time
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

def request_page(page: int, attempts: int = 2) -> tuple[bytes, dict]:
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
    fetch = page_fetcher or request_page
    all_rows, page_hashes, total_pages = [], [], None
    for page_no in range(MAX_PAGES):
        raw, headers = fetch(page_no)
        page = parse_payload(raw.decode("utf-8", "replace"))
        reported = int(page["totalPages"])
        if total_pages is not None and reported != total_pages:
            raise RuntimeError(f"totalPages changed during pagination: {total_pages} -> {reported}")
        total_pages = reported
        page_rows = page["content"]
        raw_path = page_dir / f"page-{page_no:04d}.json"
        tmp = raw_path.with_suffix(".json.tmp")
        tmp.write_bytes(raw)
        tmp.replace(raw_path)
        page_hashes.append({
            "page": page_no, "rows": len(page_rows), "sha256": sha256(raw),
            "path": str(raw_path.relative_to(output)),
            "etag": headers.get("ETag") or headers.get("Etag"),
            "last_modified": headers.get("Last-Modified"),
        })
        all_rows.extend(page_rows)
        if page_no + 1 >= total_pages:
            break
        if not page_rows:
            raise RuntimeError(f"official BSE page {page_no} unexpectedly empty before totalPages")
        time.sleep(0.2)
    if total_pages is None or len(page_hashes) != total_pages:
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
        "pages_expected": total_pages, "pages_fetched": len(page_hashes),
        "reported_rows": len(all_rows), "unique_rows": len(normalized),
        "current_universe_complete": len(page_hashes) == total_pages and len(all_rows) == len(normalized),
        "coverage_complete": False, "historical_identity_complete": False,
        "historical_delisted_bse_coverage": False, "page_payloads": page_hashes,
        "listing_date_field_mapping": {"xxgprq": "挂牌日期", "fxssrq": "发行上市日期", "preferred": "xxgprq", "fallback": "fxssrq"},
        "csv": {"path": csv_path.name, "sha256": sha256(csv_path.read_bytes()), "rows": len(normalized)},
        "limitation": "Official current listed-company roster only; no historical BSE issuer master, delisted issuers, verified IPO/out dates, or per-session expected/observed/suspended reconciliation."
    }
    (output / "bse_probe_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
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
