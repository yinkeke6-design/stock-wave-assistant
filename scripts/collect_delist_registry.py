#!/usr/bin/env python3
"""Collect delisting registry observations without pretending code == issuer.

Sources:
- AkShare SSE delist/suspension registry
- AkShare SZSE termination registry
- Eastmoney m:0 s:3 two-net/delisted-board observations (unstable pagination)

BSE active securities are intentionally not labelled as BSE delisted securities.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, random, time
from datetime import datetime, timezone
from pathlib import Path
import requests

EASTMONEY_URL = "https://push2.eastmoney.com/api/qt/clist/get"

def clean(v):
    if v is None:
        return None
    try:
        if v != v:
            return None
    except Exception:
        pass
    if hasattr(v, "isoformat"):
        try:
            return v.isoformat()
        except Exception:
            pass
    return v if isinstance(v, (str, int, float, bool, list, dict)) else str(v)

def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()

def write_gzip_jsonl(path, rows):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

def get_first(row, keys):
    for key in keys:
        if row.get(key) not in (None, ""):
            return row[key]
    return None

def make_observation(source, code, name, market, scope, raw, captured,
                     listing_date=None, event_date=None, event_date_semantics=None):
    code = str(code).strip() if code not in (None, "") else None
    if code and code.endswith(".0"):
        code = code[:-2]
    if code and code.isdigit():
        code = code.zfill(6)
    raw = {str(k): clean(v) for k, v in raw.items()}
    return {
        "observation_id": digest([source, code, captured, raw]),
        "issuer_id": None,
        "security_id": None,
        "identity_resolution_status": "unresolved_observation_only",
        "security_code": code,
        "security_name": None if name is None else str(name),
        "market": market,
        "status_scope": scope,
        "listing_date": clean(listing_date),
        "event_date": clean(event_date),
        "event_date_semantics": event_date_semantics,
        "source_id": source,
        "source_record": raw,
        "source_record_hash": digest(raw),
        "captured_at": captured,
    }

def fetch_eastmoney(session, sleep=0.5, max_pages=50):
    rows, total, page_errors = [], None, []
    for page in range(1, max_pages + 1):
        params = {
            "pn": page, "pz": 100, "po": "1", "np": "1",
            "fltt": "2", "invt": "2", "fid": "f12",
            "fs": "m:0 s:3", "fields": "f12,f14,f13,f2,f3",
            "ut": "bd1d9ddb04089700cf9c27f6f7426281",
            "_": int(time.time() * 1000),
        }
        last = None
        for attempt in range(1, 4):
            try:
                response = session.get(EASTMONEY_URL, params=params, timeout=25)
                if response.status_code != 200:
                    raise RuntimeError(f"HTTP {response.status_code}: {response.text[:160]!r}")
                payload = response.json()
                if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
                    raise RuntimeError("unexpected response schema")
                data = payload["data"]
                if total is None:
                    total = data.get("total")
                diff = data.get("diff") or []
                if isinstance(diff, dict):
                    diff = list(diff.values())
                rows.extend(diff)
                if not diff:
                    reconciled = total is None or len(rows) >= int(total)
                    if not reconciled:
                        page_errors.append({"page": page, "error": f"empty page before reported total: rows={len(rows)} total={total}"})
                    return rows, total, page_errors, reconciled
                if total is not None and len(rows) >= int(total):
                    return rows, total, page_errors, True
                last = None
                break
            except Exception as exc:
                last = repr(exc)
                if attempt < 3:
                    time.sleep(min(2 ** (attempt - 1), 4) + random.random() * .2)
        if last:
            page_errors.append({"page": page, "error": last})
            return rows, total, page_errors, False
        time.sleep(max(0, sleep))
    page_errors.append({"page": max_pages, "error": "max_pages reached before empty page/total reconciliation"})
    return rows, total, page_errors, False

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="artifacts/delist-registry")
    ap.add_argument("--sleep", type=float, default=.5)
    ap.add_argument("--skip-eastmoney", action="store_true")
    ap.add_argument("--skip-sse", action="store_true")
    ap.add_argument("--skip-szse", action="store_true")
    args = ap.parse_args()
    import akshare as ak

    out = Path(args.out)
    raw_dir = out / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    captured = datetime.now(timezone.utc).isoformat()
    observations, stats, errors = [], [], []

    sources = []
    if not args.skip_sse:
        sources.append(("sse_delist_registry", "SSE", lambda: ak.stock_info_sh_delist(symbol="全部"),
                        ("公司代码",), ("公司简称",), ("上市日期",),
                        ("暂停上市日期",), "suspension_date_not_confirmed_final_delisting"))
    if not args.skip_szse:
        sources.append(("szse_termination_registry", "SZSE", lambda: ak.stock_info_sz_delist(symbol="终止上市公司"),
                        ("证券代码",), ("证券简称",), ("上市日期",),
                        ("终止上市日期",), "termination_date"))
    for source, market, fn, code_keys, name_keys, list_keys, event_keys, semantics in sources:
        last = None
        for attempt in range(1, 5):
            try:
                frame = fn()
                if frame is None or len(frame) == 0:
                    raise RuntimeError("empty registry response")
                raw_rows = [{str(k): clean(v) for k, v in r.items()} for r in frame.to_dict(orient="records")]
                write_gzip_jsonl(raw_dir / (source + ".jsonl.gz"), raw_rows)
                for raw in raw_rows:
                    observations.append(make_observation(
                        source, get_first(raw, code_keys), get_first(raw, name_keys), market,
                        "delisted_or_suspended_registry" if market == "SSE" else "terminated_registry",
                        raw, captured, get_first(raw, list_keys), get_first(raw, event_keys), semantics))
                stats.append({"source_id": source, "status": "success", "rows": len(raw_rows), "attempts": attempt})
                last = None
                break
            except Exception as exc:
                last = repr(exc)
                if attempt < 4:
                    time.sleep(min(2 ** (attempt - 1), 8) + random.random() * .2)
        if last:
            errors.append({"source_id": source, "error": last})
            stats.append({"source_id": source, "status": "failed", "error": last})

    if not args.skip_eastmoney:
        try:
            session = requests.Session()
            session.headers.update({"User-Agent": "Mozilla/5.0"})
            rows, total, page_errors, complete = fetch_eastmoney(session, args.sleep)
            raw_rows = []
            for item in rows:
                raw = {str(k): clean(v) for k, v in item.items()}
                raw_rows.append(raw)
                observations.append(make_observation(
                    "eastmoney_m0_s3_delisted_board", raw.get("f12"), raw.get("f14"),
                    "STAQ_NET_DELISTED_BOARD", "two_net_or_delisted_board_observation",
                    raw, captured, event_date_semantics="not_provided_by_source"))
            write_gzip_jsonl(raw_dir / "eastmoney_m0_s3.jsonl.gz", raw_rows)
            stats.append({"source_id": "eastmoney_m0_s3_delisted_board",
                          "status": "success" if complete else "partial_incomplete",
                          "rows": len(rows), "reported_total": total,
                          "pagination_complete": complete, "page_errors": page_errors})
            if not complete:
                errors.append({"source_id": "eastmoney_m0_s3_delisted_board",
                               "error": "partial result; pagination did not reconcile"})
        except Exception as exc:
            errors.append({"source_id": "eastmoney_m0_s3_delisted_board", "error": repr(exc)})
            stats.append({"source_id": "eastmoney_m0_s3_delisted_board", "status": "failed", "error": repr(exc)})

    obs_path = out / "security_lifecycle_observations.jsonl.gz"
    write_gzip_jsonl(obs_path, observations)
    manifest = {
        "dataset": "delisting_registry_observations",
        "captured_at": captured,
        "akshare_version": getattr(ak, "__version__", "unknown"),
        "source_stats": stats,
        "errors": errors,
        "observation_rows": len(observations),
        "unresolved_identity_rows": len(observations),
        "files": [{"path": obs_path.name, "bytes": obs_path.stat().st_size,
                   "sha256": hashlib.sha256(obs_path.read_bytes()).hexdigest()}],
        "coverage_warning": "SSE registry date is suspension date, not confirmed final delisting date. SZSE registry has termination date. Eastmoney m:0 s:3 is unstable and mostly 400/420 board observations, not a BSE delisted registry. issuer_id/security_id remain unresolved.",
        "strict_pit_ready": False,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False), flush=True)
    if errors:
        raise SystemExit("partial registry acquisition; inspect manifest and raw observations")

if __name__ == "__main__":
    main()
