#!/usr/bin/env python3
"""Collect A-share historical delist / termination observation universe.

STATUS:
  - SSE: stock_info_sh_delist — field is 暂停上市日期 (NOT always 终止上市)
  - SZSE: stock_info_sz_delist — 终止上市日期
  - BSE active: stock_info_bj_name_code — NOT delist
  - BSE termination: optional seed CSV only; full registry NOT claimed
  - NEEQ termination: NOT collected (blocked/missing)

Does not invent issuer_id. Re-run overwrites raw snapshots; merges dedupe by
(exchange, security_code, event_class, registry_end_date).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

try:
    import akshare as ak
except ImportError:  # pragma: no cover
    ak = None


def zfill_code(v) -> str:
    s = str(v).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s.zfill(6) if s.isdigit() or s.replace(".", "", 1).isdigit() else s


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(out: Path, offline: bool = False) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    raw = out / "raw"
    data = out / "data"
    raw.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    rows = []
    sources = []

    def snap(name, df):
        path = raw / name
        df.to_csv(path, index=False)
        sources.append({"file": name, "rows": int(len(df)),
                        "sha256": sha256_file(path), "captured_at": now})
        return path

    if offline:
        sse = pd.read_csv(raw / "sse_delist_akshare.csv")
        sz = pd.read_csv(raw / "szse_delist_akshare.csv")
        bj = pd.read_csv(raw / "bse_active_akshare.csv") if (raw / "bse_active_akshare.csv").exists() else pd.DataFrame()
    else:
        if ak is None:
            raise RuntimeError("akshare required unless --offline")
        sse = ak.stock_info_sh_delist(symbol="全部")
        sz = ak.stock_info_sz_delist(symbol="终止上市公司")
        bj = ak.stock_info_bj_name_code()
        snap("sse_delist_akshare.csv", sse)
        snap("szse_delist_akshare.csv", sz)
        snap("bse_active_akshare.csv", bj)

    for rec in sse.to_dict("records"):
        code = zfill_code(rec.get("公司代码", rec.get(sse.columns[0])))
        rows.append({"security_code": code, "exchange": "SSE",
            "name": rec.get("公司简称"), "list_date": rec.get("上市日期"),
            "event_date": rec.get("暂停上市日期"),
            "event_class": "SSE_SUSPEND_LISTED_REGISTRY",
            "event_semantics": "暂停上市日期_not_proven_termination",
            "is_delist_confirmed": False, "source": "ak.stock_info_sh_delist",
            "issuer_id": "UNRESOLVED", "captured_at": now})

    for rec in sz.to_dict("records"):
        code = zfill_code(rec.get("证券代码", rec.get(sz.columns[0])))
        rows.append({"security_code": code, "exchange": "SZSE",
            "name": rec.get("证券简称"), "list_date": rec.get("上市日期"),
            "event_date": rec.get("终止上市日期"),
            "event_class": "SZSE_TERMINATE_LISTING_REGISTRY",
            "event_semantics": "终止上市日期", "is_delist_confirmed": True,
            "source": "ak.stock_info_sz_delist", "issuer_id": "UNRESOLVED",
            "captured_at": now})

    # BSE active securities are explicitly NOT delisting events.
    if len(bj):
        for rec in bj.to_dict("records"):
            code = zfill_code(rec.get("证券代码", rec.get(bj.columns[0])))
            rows.append({"security_code": code, "exchange": "BSE",
                "name": rec.get("证券简称"), "list_date": rec.get("上市日期"),
                "event_date": "", "event_class": "BSE_ACTIVE_LISTING",
                "event_semantics": "NOT_a_delist_event",
                "is_delist_confirmed": False,
                "source": "ak.stock_info_bj_name_code", "issuer_id": "UNRESOLVED",
                "captured_at": now})

    seed = raw / "bse_delisted_registry_seed.csv"
    if seed.exists():
        for rec in pd.read_csv(seed).to_dict("records"):
            rows.append({"security_code": zfill_code(rec.get("code", rec.get("security_code"))),
                "exchange": "BSE", "name": rec.get("short_name") or rec.get("name"),
                "list_date": rec.get("list_date", ""),
                "event_date": rec.get("decision_date") or rec.get("event_date"),
                "event_class": rec.get("event_class", "BSE_TERMINATION_DECISION_SEED"),
                "event_semantics": "decision_html_or_seed_not_full_registry",
                "is_delist_confirmed": False,
                "source": rec.get("source_url", seed.name), "issuer_id": "UNRESOLVED",
                "captured_at": now})

    df = pd.DataFrame(rows)
    if len(df):
        df = df.drop_duplicates(
            subset=["exchange", "security_code", "event_class", "event_date"], keep="last")
    out_csv = data / "delisted_universe_observations.csv"
    df.to_csv(out_csv, index=False)
    summary = {
        "built_at": now, "offline": offline,
        "status_flags": {"code_provided": True, "live_api_collected": not offline,
            "data_landed": True, "history_complete": False,
            "bse_delist_full_registry": False, "neeq_termination_ledger": False,
            "board_transfer_chain": False, "relisting_chain": False},
        "counts": {"rows": int(len(df)),
            "sse_suspend_registry": int((df.event_class == "SSE_SUSPEND_LISTED_REGISTRY").sum()) if len(df) else 0,
            "szse_terminate_registry": int((df.event_class == "SZSE_TERMINATE_LISTING_REGISTRY").sum()) if len(df) else 0,
            "bse_active": int((df.event_class == "BSE_ACTIVE_LISTING").sum()) if len(df) else 0,
            "bse_termination_seed": int(df.event_class.astype(str).str.contains("TERMINATION").sum()) if len(df) else 0,
            "unique_codes": int(df.security_code.nunique()) if len(df) else 0},
        "gaps": ["SSE registry uses 暂停上市日期; do not equate to 终止上市 without exchange terminate notice",
            "BSE full historical termination registry not available from tested APIs",
            "NEEQ/股转摘牌 ledger not collected", "转板前后 continuity not reconstructed",
            "退市整理期 / 重新上市 event chain not reconstructed"],
        "sources": sources, "output": str(out_csv),
        "sha256": sha256_file(out_csv) if out_csv.exists() else None}
    (data / "delisted_universe_manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    collect(args.out, offline=args.offline)


if __name__ == "__main__":
    main()
