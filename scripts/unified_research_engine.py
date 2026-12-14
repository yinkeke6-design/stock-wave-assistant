#!/usr/bin/env python3
"""Evidence-backed point-in-time gateway for 龙行天下.

This module reads real, explicitly supplied research artifacts. Missing sources
remain NOT_AVAILABLE; it never manufactures PASSED statuses or trade signals.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import glob
import json
import math
import os
import statistics
from datetime import date
from pathlib import Path
from typing import Any


def open_text(path: Path):
    return gzip.open(path, "rt", encoding="utf-8", newline="") if str(path).endswith(".gz") else path.open("r", encoding="utf-8", newline="")


def read_json(path: Path) -> Any:
    with open_text(path) as f:
        return json.load(f)


def norm_code(value: str) -> str:
    value = str(value or "").strip().lower()
    if value.isdigit() and len(value) == 6:
        return ("sh." if value.startswith("6") else "sz.") + value
    return value


def as_date(value: Any):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


class UnifiedResearchGateway:
    """Read-only PIT gateway. All source paths are configurable; no hidden /tmp root."""

    def __init__(self, data_root: str | Path = ".", *,
                 industry_glob: str | None = None,
                 financial_file: str | None = None,
                 daily_file: str | None = None,
                 news_dir: str | None = None,
                 linkage_file: str | None = None):
        self.data_root = Path(data_root).expanduser().resolve()
        self.industry_glob = industry_glob or str(self.data_root / "data" / "industry-snapshots-*.csv.gz")
        self.financial_file = Path(financial_file).expanduser() if financial_file else None
        self.daily_file = Path(daily_file).expanduser() if daily_file else None
        self.news_dir = Path(news_dir).expanduser() if news_dir else self.data_root / "data" / "market-news-archive"
        self.linkage_file = Path(linkage_file).expanduser() if linkage_file else None
        self._market_cache: dict[str, list[dict[str, Any]]] | None = None

    def prime_market_cache(self, codes):
        """Read a large daily file once for a bounded set of case-study issuers."""
        if not self.daily_file or not self.daily_file.exists():
            self._market_cache = {}
            return
        wanted = {norm_code(x) for x in codes if norm_code(x)}
        cache = {code: [] for code in wanted}
        with open_text(self.daily_file) as f:
            for row in csv.DictReader(f):
                code = norm_code(row.get("code"))
                if code in wanted:
                    cache[code].append(row)
        self._market_cache = cache

    def _industry(self, code: str, asof: date):
        files = sorted(glob.glob(self.industry_glob))
        if not files:
            return {"status": "NOT_AVAILABLE", "reason": "no_industry_snapshot_files"}
        best = None
        for filename in files:
            with open_text(Path(filename)) as f:
                for row in csv.DictReader(f):
                    row_code = norm_code(row.get("code"))
                    snap = as_date(row.get("snapshot_date"))
                    if row_code == code and snap and snap <= asof and (best is None or snap > best[0]):
                        best = (snap, row)
        if not best:
            return {"status": "NOT_AVAILABLE", "reason": "no_matching_code_snapshot_asof"}
        snap, row = best
        return {"status": "AVAILABLE", "snapshot_date": snap.isoformat(),
                "code": code, "code_name": row.get("code_name"),
                "industry": row.get("industry"),
                "classification": row.get("industryClassification"),
                "source": "BaoStock historical monthly industry snapshot",
                "warning": "Monthly snapshot; category may be stale between snapshots."}

    def _financial(self, code: str, asof: date):
        if not self.financial_file or not self.financial_file.exists():
            return {"status": "NOT_AVAILABLE", "reason": "financial_pit_file_not_supplied"}
        chosen = {}
        with open_text(self.financial_file) as f:
            for row in csv.DictReader(f):
                if norm_code(row.get("code")) != code:
                    continue
                pub = as_date(row.get("pubDate"))
                stat = as_date(row.get("statDate"))
                if not pub or not stat or pub > asof:
                    continue
                table = row.get("table")
                old = chosen.get(table)
                key = (stat, pub)
                if old is None or key > old[0]:
                    try:
                        payload = json.loads(row.get("payload_json") or "{}")
                    except json.JSONDecodeError:
                        payload = {}
                    chosen[table] = (key, {"pubDate": pub.isoformat(),
                                           "statDate": stat.isoformat(),
                                           "values": payload})
        tables = {k: v[1] for k, v in chosen.items()}
        return {"status": "AVAILABLE" if tables else "NOT_AVAILABLE",
                "tables": tables, "table_count": len(tables),
                "all_five_tables_available": len(tables) == 5,
                "point_in_time_rule": "pubDate <= asof_date",
                "source": "BaoStock financial PIT CSV" if tables else None}

    def _market(self, code: str, asof: date):
        if not self.daily_file or not self.daily_file.exists():
            return {"status": "NOT_AVAILABLE", "reason": "daily_history_file_not_supplied"}
        rows = []
        if self._market_cache is not None:
            source_rows = self._market_cache.get(code, [])
        else:
            source_rows = []
            with open_text(self.daily_file) as f:
                for item in csv.DictReader(f):
                    if norm_code(item.get("code")) == code:
                        source_rows.append(item)
        for row in source_rows:
            d = as_date(row.get("date") or row.get("d"))
            if not d or d > asof:
                continue
            if str(row.get("tradestatus", "1")).strip() not in ("1", "1.0", ""):
                continue
            close = number(row.get("close"))
            high = number(row.get("high"))
            low = number(row.get("low"))
            amount = number(row.get("amount"))
            pct = number(row.get("pctChg"))
            if close is None or close <= 0:
                continue
            rows.append({"date": d, "open": number(row.get("open")),
                         "high": high, "low": low, "close": close,
                         "amount": amount, "turn": number(row.get("turn")),
                         "pctChg": pct})
        rows.sort(key=lambda x: x["date"])
        if not rows:
            return {"status": "NOT_AVAILABLE", "reason": "no_trading_rows_on_or_before_asof"}
        tail = rows[-1]
        recent20 = rows[-20:]
        recent60 = rows[-60:]
        amounts20 = [r["amount"] for r in recent20 if r["amount"] is not None]
        amounts5 = [r["amount"] for r in rows[-5:] if r["amount"] is not None]
        returns20 = [r["pctChg"] for r in recent20 if r["pctChg"] is not None]
        returns60 = [r["pctChg"] for r in recent60 if r["pctChg"] is not None]
        vol20 = statistics.stdev(returns20) if len(returns20) > 1 else None
        vol60 = statistics.stdev(returns60) if len(returns60) > 1 else None
        return {"status": "AVAILABLE", "latest_trade_date": tail["date"].isoformat(),
                "close": tail["close"], "amount": tail["amount"], "turnover": tail["turn"],
                "history_rows": len(rows), "amount_ratio_5_20":
                    (sum(amounts5) / len(amounts5)) / (sum(amounts20) / len(amounts20))
                    if amounts5 and amounts20 and sum(amounts20) else None,
                "volatility_ratio_20_60": vol20 / vol60 if vol20 is not None and vol60 else None,
                "prior_20d_high": max((r["high"] for r in rows[-21:-1] if r["high"] is not None), default=None),
                "prior_20d_low": min((r["low"] for r in rows[-21:-1] if r["low"] is not None), default=None),
                "source": "BaoStock daily history",
                "warning": "Market feature uses only rows dated on or before asof_date."}

    def _policy_events(self, asof: date, code: str):
        if not self.news_dir.exists():
            return {"status": "NOT_AVAILABLE", "events": [], "reason": "news_archive_directory_missing"}
        events = {}
        for path in sorted(self.news_dir.glob("*.json.gz")):
            try:
                snap = read_json(path)
            except (OSError, json.JSONDecodeError):
                continue
            sources = snap.get("sources") or {}
            for source_name in ("policy", "news", "announcements"):
                items = ((sources.get(source_name) or {}).get("payload") or {}).get("items") or []
                for item in items:
                    published = as_date(item.get("publishedAt") or item.get("date") or item.get("pubtime"))
                    if not published or published > asof:
                        continue
                    item_code = norm_code(item.get("code") or "")
                    if item_code and item_code != code:
                        continue
                    title = str(item.get("title") or "").strip()
                    if not title:
                        continue
                    key = (source_name, published.isoformat(), item_code, title)
                    events[key] = {"type": source_name, "date": published.isoformat(),
                                   "title": title, "summary": str(item.get("summary") or item.get("answer") or "")[:500],
                                   "source": item.get("source") or source_name,
                                   "url": item.get("url"), "code": item_code or None}
        ordered = sorted(events.values(), key=lambda x: x["date"], reverse=True)
        return {"status": "AVAILABLE" if ordered else "NOT_AVAILABLE",
                "events": ordered[:100], "event_count": len(ordered),
                "coverage": "captured archive only; not complete historical policy coverage"}

    def _issuer_edges(self, code: str, asof: date):
        if not self.linkage_file or not self.linkage_file.exists():
            return {"status": "NOT_AVAILABLE", "edges": [], "reason": "linkage_artifact_not_supplied"}
        try:
            payload = read_json(self.linkage_file)
        except (OSError, json.JSONDecodeError):
            return {"status": "FAILED", "edges": [], "reason": "linkage_artifact_unreadable"}
        edges = []
        for edge in payload.get("edges", []):
            if norm_code(edge.get("linked_code")) != code:
                continue
            event_date = as_date(edge.get("event_date"))
            if not event_date or event_date > asof:
                continue
            item = dict(edge)
            item["beneficiary_verification"] = (
                "UNVERIFIED_EXACT_ISSUER_REFERENCE" if edge.get("link_method") in
                ("issuer_code_exact", "exact_issuer_code") else "UNVERIFIED_SECTOR_PROXY")
            edges.append(item)
        edges.sort(key=lambda x: x.get("event_date", ""), reverse=True)
        return {"status": "AVAILABLE" if edges else "NOT_AVAILABLE", "edges": edges[:100],
                "edge_count": len(edges),
                "warning": "Industry or code linkage is not proof of product, order, revenue or profit exposure."}

    def get_point_in_time_view(self, asof_date: str, code: str) -> dict[str, Any]:
        asof = date.fromisoformat(asof_date)
        normalized = norm_code(code)
        if not normalized:
            raise ValueError("code is required")
        policy = self._policy_events(asof, normalized)
        industry = self._industry(normalized, asof)
        issuer = self._issuer_edges(normalized, asof)
        financial = self._financial(normalized, asof)
        market = self._market(normalized, asof)
        statuses = [x["status"] for x in (policy, industry, issuer, financial, market)]
        available = sum(s == "AVAILABLE" for s in statuses)
        return {"code": normalized, "asof_date": asof.isoformat(),
                "overall_status": "AVAILABLE" if available == 5 else ("PARTIAL" if available else "NOT_AVAILABLE"),
                "modules": {"policy_events": policy, "industry_snapshot": industry,
                            "issuer_linkage": issuer, "financial_pit": financial,
                            "market_state": market,
                            "capital_flow": {"status": "NOT_AVAILABLE",
                                             "reason": "no verified historical institutional capital-flow source connected"}},
                "module_status_counts": {"available": available, "not_available": statuses.count("NOT_AVAILABLE"),
                                         "failed": statuses.count("FAILED")},
                "trade_signal": "NONE_RESEARCH_DATA_ONLY"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-root", default=os.getenv("STOCK_WAVE_DATA_ROOT", "."))
    p.add_argument("--asof-date", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--industry-glob")
    p.add_argument("--financial-file")
    p.add_argument("--daily-file")
    p.add_argument("--news-dir")
    p.add_argument("--linkage-file")
    p.add_argument("--output")
    a = p.parse_args()
    gateway = UnifiedResearchGateway(a.data_root, industry_glob=a.industry_glob,
        financial_file=a.financial_file, daily_file=a.daily_file,
        news_dir=a.news_dir, linkage_file=a.linkage_file)
    result = gateway.get_point_in_time_view(a.asof_date, a.code)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if a.output:
        out = Path(a.output); out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
