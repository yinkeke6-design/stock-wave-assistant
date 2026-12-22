#!/usr/bin/env python3
"""Collect Shanghai/Shenzhen delisted-company financial statements from Eastmoney.

This collector deliberately keeps post-delisting observations. It labels their
relationship to the known delisting date instead of deleting potentially useful
records. It does not claim complete issuer identity or strict PIT readiness.
"""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, random, time
from datetime import datetime, timezone
from pathlib import Path

STATEMENTS = {
    "balance_sheet": "stock_balance_sheet_by_report_delisted_em",
    "income_statement": "stock_profit_sheet_by_report_delisted_em",
    "cash_flow_statement": "stock_cash_flow_sheet_by_report_delisted_em",
}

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

def stable_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        default=str, separators=(",", ":")).encode()).hexdigest()

def code_of(row):
    for key in ("证券代码", "公司代码", "A股代码", "代码"):
        value = row.get(key)
        if value not in (None, ""):
            s = str(value).strip()
            if s.endswith(".0"):
                s = s[:-2]
            if s.isdigit() and len(s) <= 6:
                return s.zfill(6)
    return None

def retry_call(fn, attempts=4, base_sleep=1.0):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            value = fn()
            if value is None:
                raise RuntimeError("provider returned None")
            return value, attempt
        except Exception as exc:
            last = exc
            if attempt < attempts:
                time.sleep(min(base_sleep * (2 ** (attempt - 1)), 12) + random.random() * .3)
    raise last

def load_registry(ak):
    sources = [
        ("SSE", "stock_info_sh_delist", lambda: ak.stock_info_sh_delist(symbol="全部")),
        ("SZSE", "stock_info_sz_delist", lambda: ak.stock_info_sz_delist(symbol="终止上市公司")),
    ]
    records, stats, errors = [], [], []
    for market, source, fn in sources:
        try:
            frame, attempts = retry_call(fn)
            raw_rows = frame.to_dict(orient="records")
            count = 0
            for raw0 in raw_rows:
                raw = {str(k): clean(v) for k, v in raw0.items()}
                code = code_of(raw)
                if not code:
                    continue
                name = next((raw.get(k) for k in ("证券简称", "公司简称", "A股简称", "简称")
                             if raw.get(k) not in (None, "")), None)
                if market == "SSE":
                    lifecycle_event_date = raw.get("暂停上市日期")
                    lifecycle_event_semantics = "suspension_date_not_confirmed_final_delisting"
                else:
                    lifecycle_event_date = raw.get("终止上市日期")
                    lifecycle_event_semantics = "termination_date"

                listing_date = next((raw.get(k) for k in ("上市日期", "A股上市日期")
                                     if raw.get(k) not in (None, "")), None)
                records.append({
                    "market": market, "security_code": code,
                    "security_name": str(name) if name is not None else None,
                    "listing_date": listing_date,
                    "lifecycle_event_date": lifecycle_event_date,
                    "lifecycle_event_semantics": lifecycle_event_semantics,
                    "issuer_id": None, "security_id": None,
                    "identity_resolution_status": "unresolved",
                    "source_id": source, "source_record": raw,
                    "captured_at": datetime.now(timezone.utc).isoformat(),
                    "record_hash": stable_hash(raw),
                })
                count += 1
            stats.append({"source_id": source, "status": "success", "rows": len(raw_rows),
                          "usable_security_rows": count, "attempts": attempts})
        except Exception as exc:
            errors.append({"source_id": source, "error": repr(exc)})
            stats.append({"source_id": source, "status": "failed", "error": repr(exc)})
    return records, stats, errors

def find_registry_duplicates(registry):
    """Return market/code keys occurring more than once; never silently double-count them."""
    counts = {}
    for security in registry:
        key = (security.get("market"), security.get("security_code"))
        counts[key] = counts.get(key, 0) + 1
    return [
        {"market": market, "security_code": code, "count": count}
        for (market, code), count in sorted(counts.items())
        if count > 1
    ]


def report_period(raw):
    for key in ("REPORT_DATE", "报告日期", "报告期", "报告日", "截止日期"):
        value = raw.get(key)
        if value not in (None, ""):
            return str(value)
    return None

def classify_statement_result(row_count=None, error=None, attempted=True):
    """Return an explicit coverage state; an empty response is not a success."""
    if not attempted:
        return "not_attempted"
    if error is not None:
        return "failed"
    if row_count == 0:
        return "empty"
    if isinstance(row_count, int) and row_count > 0:
        return "success"
    return "not_attempted"


def build_coverage_rows(registry, coverage_state):
    rows = []
    for security in registry:
        key = security["market"] + security["security_code"]
        per_security = coverage_state.get(key, {})
        for statement in STATEMENTS:
            detail = per_security.get(statement, {})
            rows.append({
                "market": security["market"],
                "security_code": security["security_code"],
                "security_name": security.get("security_name"),
                "statement_type": statement,
                "status": detail.get("status", "not_attempted"),
                "rows": detail.get("rows", 0),
                "attempts": detail.get("attempts"),
                "error": detail.get("error"),
                "updated_at": detail.get("updated_at"),
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="artifacts/delisted-financials")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--codes", nargs="*", help="Optional six-digit codes; otherwise all registry rows.")
    ap.add_argument("--sleep", type=float, default=.3)
    ap.add_argument("--max-codes", type=int, default=0, help="0 means no limit; useful for controlled smoke tests.")
    ap.add_argument("--upload-hf", action="store_true")
    args = ap.parse_args()

    try:
        import akshare as ak
    except Exception as exc:
        raise SystemExit("AkShare import failed: " + repr(exc))
    out = Path(args.out)
    raw_dir = out / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    registry, registry_stats, registry_errors = load_registry(ak)
    if not registry:
        raise SystemExit("No delisted securities resolved from SSE/SZSE registries; refusing an empty successful run.")
    if args.codes:
        wanted = {str(x).zfill(6) for x in args.codes}
        available = {r["security_code"] for r in registry}
        missing = sorted(wanted - available)
        if missing:
            raise SystemExit("Requested codes absent from SSE/SZSE delist registries: " + ",".join(missing))
        registry = [r for r in registry if r["security_code"] in wanted]
    if args.max_codes:
        registry = registry[:args.max_codes]

    checkpoint_path = out / "checkpoint.json"
    state = json.loads(checkpoint_path.read_text("utf-8")) if args.resume and checkpoint_path.exists() else {"completed": [], "failed": {}, "coverage": {}}
    state.setdefault("coverage", {})
    completed = set(state.get("completed", []))
    run_at = datetime.now(timezone.utc).isoformat()
    results, errors = [], []
    for idx, sec in enumerate(registry, 1):
        code, market = sec["security_code"], sec["market"]
        key = market + code
        target = raw_dir / (key + ".jsonl.gz")
        if key in completed and target.exists() and all(state["coverage"].get(key, {}).get(name, {}).get("status") == "success" for name in STATEMENTS):
            continue
        symbol = ("SH" if market == "SSE" else "SZ") + code
        stock_rows, failures, per_statement = [], [], {}
        statement_coverage = state["coverage"].setdefault(key, {})
        for statement, fn_name in STATEMENTS.items():
            fn = getattr(ak, fn_name, None)
            if not callable(fn):
                error = "AkShare function missing: " + fn_name
                failures.append({"statement": statement, "error": error})
                per_statement[statement] = {"status": "failed", "error": error}
                statement_coverage[statement] = {"status": "failed", "error": error, "rows": 0, "updated_at": run_at}
                continue
            try:
                frame, attempts = retry_call(lambda: fn(symbol=symbol))
                data = frame.to_dict(orient="records")
                if not data:
                    per_statement[statement] = {"status": "empty", "rows": 0, "attempts": attempts}
                    statement_coverage[statement] = {"status": "empty", "rows": 0, "attempts": attempts, "updated_at": run_at}
                    continue
                per_statement[statement] = {"status": "success", "rows": len(data), "attempts": attempts}
                statement_coverage[statement] = {"status": "success", "rows": len(data), "attempts": attempts, "updated_at": run_at}
                for item in data:
                    raw = {str(k): clean(v) for k, v in item.items()}
                    period = report_period(raw)
                    lifecycle_event_date = sec.get("lifecycle_event_date")
                    lifecycle_event_semantics = sec.get("lifecycle_event_semantics")
                    stock_rows.append({
                        "dataset": "delisted_financial_statement_observation",
                        "market": market, "security_code": code,
                        "security_name": sec.get("security_name"),
                        "issuer_id": None, "security_id": None,
                        "identity_resolution_status": "unresolved",
                        "statement_type": statement,
                        "report_period": period,
                        "lifecycle_event_date": lifecycle_event_date,
                        "lifecycle_event_semantics": lifecycle_event_semantics,
                        "lifecycle_period_classification": "requires_confirmed_effective_date_and_date_normalization",
                        "first_public_at": raw.get("NOTICE_DATE"),
                        "updated_at": raw.get("UPDATE_DATE"),
                        "captured_at": run_at,
                        "source_id": "akshare." + fn_name,
                        "source_record_id": stable_hash([market, code, statement, raw]),
                        "raw_payload": raw, "raw_payload_hash": stable_hash(raw),
                        "pit_status": "not_strict_pit_ready_notice_date_precision_and_revision_lineage_unverified",
                    })
            except Exception as exc:
                failures.append({"statement": statement, "error": repr(exc)})
                per_statement[statement] = {"status": "failed", "error": repr(exc)}
                statement_coverage[statement] = {"status": "failed", "error": repr(exc), "rows": 0, "updated_at": run_at}
        tmp = target.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as handle:
            for row in stock_rows:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        tmp.replace(target)
        if failures:
            state.setdefault("failed", {})[key] = failures
            errors.append({"security": key, "failures": failures})
        else:
            state.setdefault("failed", {}).pop(key, None)
        if all(statement_coverage.get(name, {}).get("status") == "success" for name in STATEMENTS):
            completed.add(key)
        else:
            completed.discard(key)
        state["completed"] = sorted(completed)
        state["last_security"] = key
        checkpoint_tmp = checkpoint_path.with_suffix(".json.tmp")
        checkpoint_tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        checkpoint_tmp.replace(checkpoint_path)
        results.append({"security": key, "name": sec.get("security_name"),
                        "rows": len(stock_rows), "statements": per_statement,
                        "failures": failures})
        if idx % 20 == 0:
            print(json.dumps({"processed": idx, "total": len(registry),
                              "completed": len(completed), "failed": len(state.get("failed", {}))}),
                  flush=True)
        time.sleep(max(0, args.sleep))

    coverage_rows = build_coverage_rows(registry, state["coverage"])
    coverage_path = out / "coverage.jsonl"
    coverage_path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in coverage_rows), encoding="utf-8")
    coverage_counts = {status: sum(row["status"] == status for row in coverage_rows)
                       for status in ("success", "empty", "failed", "not_attempted")}
    selected_keys = {row["market"] + row["security_code"] for row in registry}
    completed_selected = len(selected_keys & completed)
    failed_selected = sum(key in state.get("failed", {}) for key in selected_keys)
    manifest = {
        "dataset": "sh_sz_delisted_financial_statements",
        "created_at": run_at,
        "akshare_version": getattr(ak, "__version__", "unknown"),
        "registry_stats": registry_stats,
        "registry_errors": registry_errors,
        "registry_rows_selected": len(registry),
        "completed_securities": completed_selected,
        "failed_securities": failed_selected,
        "statement_coverage_rows": len(coverage_rows),
        "statement_coverage_counts": coverage_counts,
        "coverage_ledger": "coverage.jsonl",
        "statement_functions": STATEMENTS,
        "sample_results": results,
        "coverage_limitations": [
            "SSE/SZSE delisting registries only; BSE delisted registry is not available in this collector.",
            "issuer_id and security_id are intentionally unresolved; ticker is not a permanent issuer identifier.",
            "NOTICE_DATE may be date-only; strict point-in-time readiness is not established.",
            "UPDATE_DATE is retained but does not prove a complete restatement/version lineage.",
            "Post-delisting disclosures are retained and must be separated by downstream lifecycle-aware logic.",
        ],
        "strict_pit_ready": False,
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False), flush=True)

    if args.upload_hf:
        token = os.getenv("HF_TOKEN")
        if not token:
            raise SystemExit("HF_TOKEN missing")
        from huggingface_hub import HfApi
        repo = os.getenv("HF_DATASET_REPO", "yinkaka2024/longxing-stock-data")
        api = HfApi(token=token)
        api.create_repo(repo_id=repo, repo_type="dataset", exist_ok=True)
        result = api.upload_folder(repo_id=repo, repo_type="dataset",
            folder_path=str(out), path_in_repo="reference/delisted-financials/" + os.getenv("GITHUB_RUN_ID", "local"))
        print(json.dumps({"hf_upload": "success", "commit_url": getattr(result, "commit_url", None)}))
    if registry_errors or state.get("failed") or any(row["status"] != "success" for row in coverage_rows):
        raise SystemExit("partial collection: inspect manifest.json, coverage.jsonl, and checkpoint.json")

if __name__ == "__main__":
    main()
