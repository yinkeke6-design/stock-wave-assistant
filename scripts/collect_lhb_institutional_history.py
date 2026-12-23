#!/usr/bin/env python3
"""Collect Eastmoney Dragon-Tiger (龙虎榜) detail through AkShare.

The endpoint's available history and original disclosure timestamps must be
independently verified. This collector never treats empty results as zero.
"""
from __future__ import annotations
import argparse, hashlib, importlib, json, sys, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def as_records(frame: Any) -> list[dict[str, Any]]:
    if frame is None or (hasattr(frame, "empty") and frame.empty):
        return []
    if hasattr(frame, "to_dict"):
        try:
            return frame.to_dict(orient="records")
        except TypeError:
            pass
    if isinstance(frame, list):
        return [dict(row) for row in frame]
    raise TypeError(f"unsupported provider response: {type(frame).__name__}")


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect(start_date: str, end_date: str, output_dir: Path,
            provider: Callable[..., Any] | None = None, retries: int = 3,
            sleep_seconds: float = 1.0) -> dict[str, Any]:
    for label, value in (("start_date", start_date), ("end_date", end_date)):
        if len(value) != 8 or not value.isdigit():
            raise ValueError(f"{label} must be YYYYMMDD")
    if start_date > end_date:
        raise ValueError("start_date must not exceed end_date")
    if retries < 1:
        raise ValueError("retries must be >= 1")
    if provider is None:
        provider = getattr(importlib.import_module("akshare"), "stock_lhb_detail_em")
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "lhb_detail.jsonl"
    result, error, attempt = None, None, 0
    for attempt in range(1, retries + 1):
        try:
            result = as_records(provider(start_date=start_date, end_date=end_date))
            break
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(sleep_seconds * attempt)
    captured = datetime.now(timezone.utc).isoformat()
    if result is None:
        status, row_count = "failed", 0
    elif not result:
        status, row_count = "empty_unverified", 0
    else:
        status, row_count = "acquired_unverified", len(result)
        with data_path.open("a", encoding="utf-8") as stream:
            for row in result:
                stream.write(json.dumps({
                    "requested_start_date": start_date,
                    "requested_end_date": end_date,
                    "captured_at": captured,
                    "source": "AkShare.stock_lhb_detail_em",
                    "source_record": row,
                }, ensure_ascii=False, default=str) + "\n")
    if not data_path.exists():
        data_path.write_text("", encoding="utf-8")
    manifest = {
        "dataset_id": "lhb_institutional_trading_history",
        "source": "AkShare.stock_lhb_detail_em (Eastmoney adapter)",
        "requested_range": {"start_date": start_date, "end_date": end_date},
        "status": status, "attempts": attempt, "row_count": row_count,
        "error": error, "data_file": data_path.name,
        "data_sha256": file_hash(data_path),
        "strict_pit_ready": False, "first_public_at": None, "known_at": None,
        "captured_at": captured,
        "limitations": [
            "Provider historical range coverage and pagination completeness require independent verification.",
            "Empty response is unverified, not proof of no 龙虎榜 activity.",
            "Capture time is not original exchange disclosure time.",
            "Institutional seat classification and participant identity require separate validation."
        ]
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/lhb"))
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep-seconds", type=float, default=1.0)
    args = parser.parse_args()
    try:
        manifest = collect(args.start_date, args.end_date, args.output_dir,
                           retries=args.retries, sleep_seconds=args.sleep_seconds)
    except Exception as exc:
        print(f"collector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"status": manifest["status"], "row_count": manifest["row_count"]}, ensure_ascii=False))
    return 1 if manifest["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
