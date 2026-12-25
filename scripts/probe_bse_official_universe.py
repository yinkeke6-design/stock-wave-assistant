#!/usr/bin/env python3
"""Probe the official BSE listed-company roster, never Eastmoney.

The endpoint is a current listed-company snapshot, not a historical or
delisted-security master. The manifest deliberately preserves that limitation.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, re, time
from pathlib import Path
from urllib.parse import urlencode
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
    """Read a BSE page with the official quotation/listing page cookie.

    BSE may answer the JSON endpoint with a same-URL 307 while refreshing its
    WAF cookie. Never follow an arbitrary redirect target; reload the official
    landing page once and retry the same endpoint.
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
                    # A redirect from this endpoint is treated as a WAF cookie
                    # refresh signal, not as permission to follow its Location.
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

