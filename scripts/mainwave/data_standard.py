"""Canonical IDs, schema definitions, resilient HTTP/cache utilities, and dataset audit."""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DATA_VERSION = "2.0.0-real-pit"

DATA_DICTIONARY: Dict[str, Dict[str, str]] = {
    "stock_code": {"format": "exchange.6digits (sh.600584 / sz.002594 / bj.xxxxxx)", "role": "primary_security_id"},
    "industry_code": {"format": "CSRC PIT taxonomy string", "role": "point_in_time_industry_id"},
    "event_id": {"format": "EVENT-YYYYMMDD-SLUG", "role": "policy_or_industry_event_id"},
    "trade_date": {"format": "YYYY-MM-DD", "role": "market_trading_day"},
    "announcement_date": {"format": "YYYY-MM-DD", "role": "public_disclosure_date_for_PIT_guard"},
    "source_id": {"format": "provider_endpoint_slug", "role": "upstream_data_provenance"},
    "acquisition_time": {"format": "ISO-8601 UTC", "role": "collection_timestamp"},
    "effective_time": {"format": "YYYY-MM-DD", "role": "business_effective_or_report_date"},
    "confidence_level": {"format": "A_VERIFIED / B_AUTHORITATIVE / C_PARTIAL / UNVERIFIED / NOT_AVAILABLE", "role": "verification_grade"},
    "data_version": {"format": "semver", "role": "pipeline_schema_version"},
}

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]

def _resolve_dir(env_name: str, repo_rel: str, tmp_fallback: str) -> Path:
    val = os.getenv(env_name)
    if val:
        return Path(val)
    cand = DEFAULT_REPO_ROOT / repo_rel
    if cand.exists():
        return cand
    return Path(tmp_fallback)

DEFAULT_BAOSTOCK_DIR = _resolve_dir("BAOSTOCK_DATA_DIR", "merged-dataset", "/tmp/baostock-data")
DEFAULT_INDUSTRY_DIR = _resolve_dir("BAOSTOCK_INDUSTRY_DIR", "data/industry-shards", "/tmp/baostock-industry/industry-shards")
DEFAULT_CACHE_DIR = _resolve_dir("MAINWAVE_CACHE_DIR", ".mainwave-cache", "/tmp/mainwave-cache")


def norm_code(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if not s:
        return None
    m = re.match(r"^(sh|sz|bj)[._-]?(\d{6})$", s)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    m2 = re.match(r"^(\d{6})\.(sh|sz|bj)$", s)
    if m2:
        return f"{m2.group(2)}.{m2.group(1)}"
    m3 = re.match(r"^(\d{6})$", s)
    if m3:
        digits = m3.group(1)
        if digits.startswith(("6", "9")):
            return f"sh.{digits}"
        if digits.startswith(("0", "3", "2")):
            return f"sz.{digits}"
        if digits.startswith(("4", "8", "92")):
            return f"bj.{digits}"
    return None


def code_to_em_secucode(code: str) -> str:
    n = norm_code(code)
    if not n:
        raise ValueError(f"Invalid stock code: {code}")
    ex, num = n.split(".")
    return f"{num}.{ex.upper()}"


def code_to_digits(code: str) -> str:
    n = norm_code(code)
    if not n:
        raise ValueError(f"Invalid stock code: {code}")
    return n.split(".")[1]


def parse_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "nat", "nan"):
        return None
    s = s[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    if not s or s.lower() in ("none", "null", "nan", "--", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def http_request_cached(
    url: str,
    *,
    method: str = "GET",
    post_data: Optional[Dict[str, Any]] = None,
    cache_dir: Optional[Path] = None,
    cache_ttl_sec: int = 86400 * 7,
    retries: int = 3,
    timeout: int = 20,
    encoding: str = "utf-8",
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], Dict[str, Any]]:
    """Resilient HTTP fetcher with exponential backoff and disk cache."""
    cdir = cache_dir or (DEFAULT_CACHE_DIR / "http")
    cdir.mkdir(parents=True, exist_ok=True)
    sig_raw = f"{method}:{url}:{json.dumps(post_data or {}, sort_keys=True)}"
    key = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()[:24]
    body_path = cdir / f"{key}.body"
    meta_path = cdir / f"{key}.meta.json"

    if body_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            age = time.time() - float(meta.get("fetched_ts", 0))
            if age <= cache_ttl_sec and meta.get("status") == 200:
                meta["from_cache"] = True
                return body_path.read_text(encoding="utf-8"), meta
        except Exception:
            pass

    req_headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
    if headers:
        req_headers.update(headers)
    encoded_data = urllib.parse.urlencode(post_data).encode("utf-8") if post_data else None
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=encoded_data, headers=req_headers, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                ct = (resp.headers.get("Content-Type") or "").lower()
                enc = encoding
                if "gbk" in ct or "gb2312" in ct or "gb18030" in ct:
                    enc = "gb18030"
                elif encoding == "utf-8" and (b"charset=gbk" in raw[:2048].lower() or b"charset=gb2312" in raw[:2048].lower() or b"charset=\"gbk" in raw[:2048].lower()):
                    enc = "gb18030"
                text = raw.decode(enc, errors="replace")
                meta = {
                    "url": url,
                    "final_url": resp.geturl(),
                    "status": resp.status,
                    "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                    "fetched_ts": time.time(),
                    "attempts": attempt + 1,
                    "from_cache": False,
                    "bytes": len(raw),
                }
                body_path.write_text(text, encoding="utf-8")
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                return text, meta
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < retries - 1:
                time.sleep(1.2 * (2 ** attempt))

    return None, {
        "url": url,
        "status": None,
        "error": last_err,
        "attempts": retries,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def load_securities_master(baostock_dir: Path = DEFAULT_BAOSTOCK_DIR) -> Dict[str, Any]:
    sec_path = baostock_dir / "securities.csv"
    if not sec_path.exists():
        return {"status": "NOT_AVAILABLE", "reason": f"missing {sec_path}", "records": {}}
    records: Dict[str, Dict[str, Any]] = {}
    active = 0
    delisted = 0
    missing_ipo = 0
    with open(sec_path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            c = norm_code(row.get("code"))
            if not c:
                continue
            status = str(row.get("status", "")).strip()
            out_d = str(row.get("outDate", "")).strip()
            ipo_d = str(row.get("ipoDate", "")).strip()
            if not ipo_d:
                missing_ipo += 1
            if status == "1":
                active += 1
            else:
                delisted += 1
            records[c] = {
                "code": c,
                "code_name": str(row.get("code_name", "")).strip(),
                "ipoDate": ipo_d or None,
                "outDate": out_d or None,
                "status": status,
                "type": str(row.get("type", "")).strip(),
            }
    manifest_path = baostock_dir / "manifest.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "status": "AVAILABLE",
        "path": str(sec_path),
        "total_securities": len(records),
        "active_count": active,
        "delisted_or_inactive_count": delisted,
        "missing_ipo_date_count": missing_ipo,
        "manifest_quality_status": manifest.get("quality_status"),
        "bse_coverage_note": "BSE historical delisted coverage incomplete in upstream BaoStock"
        if manifest.get("bse_historical_delisted_coverage") is False
        else None,
        "records": records,
    }
