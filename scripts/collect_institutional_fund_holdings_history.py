#!/usr/bin/env python3
"""Collect quarterly institutional/fund holdings snapshots via AkShare.

Each report date and holder category is a separate task. Report period is not
treated as publication date; original disclosure dates must be resolved.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, sys, time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

CATEGORIES = ("基金持仓", "QFII持仓", "社保持仓", "券商持仓", "保险持仓", "信托持仓")


def quarter_ends(start_year: int, end_year: int, as_of: date | None = None) -> list[str]:
    if start_year < 1990 or end_year < start_year or end_year > 2100:
        raise ValueError("invalid year range")
    # Do not request a quarter-end that has not occurred yet: some provider
    # responses for future periods are malformed lists rather than empty frames.
    if as_of is None:
        as_of = datetime.now(timezone.utc).date()
    values = [f"{year}{month:02d}{day:02d}"
              for year in range(start_year, end_year + 1)
              for month, day in ((3, 31), (6, 30), (9, 30), (12, 31))]
    return [value for value in values
            if datetime.strptime(value, "%Y%m%d").date() <= as_of]


def to_records(frame: Any) -> list[dict[str, Any]]:
    if frame is None or (hasattr(frame, "empty") and frame.empty):
        return []
    if hasattr(frame, "to_dict"):
        try:
            return frame.to_dict(orient="records")
        except TypeError:
            pass
    if isinstance(frame, list):
        return [dict(x) for x in frame]
    raise TypeError(f"unsupported provider response: {type(frame).__name__}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(dates: list[str], categories: tuple[str, ...], output_dir: Path,
            provider: Callable[..., Any] | None = None, retries: int = 3,
            sleep_seconds: float = 1.0) -> dict[str, Any]:
    if not dates or not categories:
        raise ValueError("dates and categories must not be empty")
    if any(len(d) != 8 or not d.isdigit() for d in dates):
        raise ValueError("dates must be YYYYMMDD")
    if any(c not in CATEGORIES for c in categories):
        raise ValueError("unsupported holder category")
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_report_fund_hold")
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "institutional_holdings.jsonl"
    tasks, counts = [], {"rows": 0, "empty_unverified": 0, "failed": 0}
    with data_path.open("a", encoding="utf-8") as out:
        for date in sorted(set(dates)):
            for category in categories:
                result, error, attempt = None, None, 0
                for attempt in range(1, retries + 1):
                    try:
                        result = to_records(provider(symbol=category, date=date))
                        break
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"
                        if attempt < retries:
                            time.sleep(sleep_seconds * attempt)
                captured = datetime.now(timezone.utc).isoformat()
                task = {"report_period": date, "holder_category": category, "attempts": attempt}
                if result is None:
                    task.update(status="failed", error=error)
                    counts["failed"] += 1
                elif not result:
                    task.update(status="empty_unverified", row_count=0)
                    counts["empty_unverified"] += 1
                else:
                    for row in result:
                        out.write(json.dumps({
                            "report_period": date, "holder_category": category,
                            "captured_at": captured,
                            "source": "AkShare.stock_report_fund_hold",
                            "source_record": row
                        }, ensure_ascii=False, default=str) + "\n")
                    task.update(status="candidate_rows_acquired", row_count=len(result))
                    counts["rows"] += len(result)
                tasks.append(task)
                out.flush()
    manifest = {
        "dataset_id": "institutional_fund_holdings",
        "source": "AkShare.stock_report_fund_hold (Eastmoney data-center adapter)",
        "requested_report_periods": sorted(set(dates)),
        "holder_categories": list(categories), "tasks": tasks, "counts": counts,
        "data_file": data_path.name, "data_sha256": sha256(data_path),
        "strict_pit_ready": False, "first_public_at": None, "known_at": None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "limitations": [
            "Report period is not publication date; quarterly holdings become known only after filing/publication.",
            "The provider's available report-period range and category coverage require independent verification.",
            "This summary endpoint does not provide every underlying fund/security position detail.",
            "Empty responses are unverified and are not interpreted as zero holdings.",
            "Fund/QFII/social-security/brokerage/insurance/trust categories must be reconciled with source filings."
        ]
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start-year", type=int, required=True)
    p.add_argument("--end-year", type=int, required=True)
    p.add_argument("--output-dir", type=Path, default=Path("artifacts/institutional-holdings"))
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--sleep-seconds", type=float, default=1.0)
    a = p.parse_args()
    try:
        result = collect(quarter_ends(a.start_year, a.end_year), CATEGORIES, a.output_dir,
                         retries=a.retries, sleep_seconds=a.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 1 if result["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
