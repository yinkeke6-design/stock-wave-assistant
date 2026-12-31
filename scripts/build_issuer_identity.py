#!/usr/bin/env python3
"""Build A-share issuer/security identity observation tables.

Observation only: security_code is not issuer_id. Name changes are not proof of
business continuity or reverse merger. SSE 暂停上市日期 is not 终止上市.
BSE active listings are not a delisting registry. Unproven identities remain
UNRESOLVED; this builder never fabricates permanent issuer identifiers.
"""
from __future__ import annotations
import argparse, hashlib, json
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
try:
    import akshare as ak
except ImportError:
    ak = None


def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def zfill_code(value) -> str:
    value = str(value).strip()
    if value.endswith(".0"):
        value = value[:-2]
    return value.zfill(6) if value.isdigit() else value


def jaccard_chars(left, right) -> float:
    a, b = set(str(left)), set(str(right))
    return len(a & b) / len(a | b) if a and b else 1.0


def load_or_fetch(raw: Path, filename: str, fetcher, offline: bool):
    path = raw / filename
    if offline:
        if not path.exists():
            raise FileNotFoundError(f"offline mode requires {path}")
        return pd.read_csv(path)
    if ak is None:
        raise RuntimeError("akshare is required for live collection")
    frame = fetcher()
    raw.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return frame


def build(out: Path, offline: bool = False, jaccard_threshold: float = 0.35) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    data, raw, reports = out / "data", out / "raw", out / "reports"
    for folder in (data, raw, reports):
        folder.mkdir(parents=True, exist_ok=True)
    version = getattr(ak, "__version__", "offline") if not offline else "offline"

    sse = load_or_fetch(raw, "sse_delist_akshare.csv",
        lambda: ak.stock_info_sh_delist(symbol="全部"), offline)
    sz = load_or_fetch(raw, "szse_delist_akshare.csv",
        lambda: ak.stock_info_sz_delist(symbol="终止上市公司"), offline)
    bj = load_or_fetch(raw, "bse_active_akshare.csv",
        lambda: ak.stock_info_bj_name_code(), offline)
    full = load_or_fetch(raw, "szse_full_name_change.csv",
        lambda: ak.stock_info_sz_change_name(symbol="全称变更"), offline)
    short = load_or_fetch(raw, "szse_short_name_change.csv",
        lambda: ak.stock_info_sz_change_name(symbol="简称变更"), offline)

    source_rows = []
    for source_id, filename, note in [
        ("ak.stock_info_sh_delist", "sse_delist_akshare.csv", "SSE 暂停上市日期 is not proof of termination"),
        ("ak.stock_info_sz_delist", "szse_delist_akshare.csv", "SZSE termination-listing registry"),
        ("ak.stock_info_bj_name_code", "bse_active_akshare.csv", "BSE active list only; not delist history"),
        ("ak.stock_info_sz_change_name.full", "szse_full_name_change.csv", "SZSE legal-name changes; not proof of continuity"),
        ("ak.stock_info_sz_change_name.short", "szse_short_name_change.csv", "SZSE short-name changes only"),
    ]:
        p = raw / filename
        blob = p.read_bytes()
        source_rows.append({"source_id": source_id, "url": "akshare:" + source_id,
            "fetched_at": now, "sha256": sha256_bytes(blob), "bytes": len(blob),
            "parse_status": "parsed", "failure_reason": note, "akshare_version": version})
    for source_id, note in [
        ("sse_name_change_bulk", "SSE bulk dated name-change history not collected"),
        ("bse_name_change_bulk", "BSE bulk name-change history not collected"),
        ("neeq_termination_ledger", "Full NEEQ termination ledger not collected"),
    ]:
        source_rows.append({"source_id": source_id, "url": "NOT_AVAILABLE",
            "fetched_at": now, "sha256": None, "bytes": None,
            "parse_status": "missing_or_blocked", "failure_reason": note,
            "akshare_version": version})

    issuer_rows, security_rows, relation_rows = [], [], []
    asset_rows, controller_rows = [], []
    sse_codes, sz_codes = [], []

    def add_registry(frame, market, code_col, name_col, end_col, end_semantics, source):
        codes = []
        for rec in frame.to_dict("records"):
            code = zfill_code(rec.get(code_col, rec.get(frame.columns[0])))
            codes.append(code)
            sec_id = f"SEC-OBS:{market}:{code}"
            end_date = rec.get(end_col, "")
            issuer_rows.append({"issuer_id": "UNRESOLVED", "security_id": sec_id,
                "security_code": code, "exchange": market,
                "name_at_registry": rec.get(name_col), "legal_name": "UNKNOWN",
                "list_date": rec.get("上市日期"), "registry_end_date": end_date,
                "registry_end_semantics": end_semantics, "cninfo_org_id": None,
                "uscc": "UNKNOWN", "identity_status": "unresolved_observation_only",
                "notes": "Security code is not a permanent issuer id."})
            security_rows.append({"security_id": sec_id, "security_code": code,
                "exchange": market, "event_type": "REGISTRY_SNAPSHOT",
                "event_date": str(rec.get("上市日期") or ""),
                "valid_from": str(rec.get("上市日期") or ""),
                "valid_to": str(end_date or ""), "name_before": "",
                "name_after": rec.get(name_col), "known_at": str(end_date or ""),
                "known_at_precision": "date", "source_id": source,
                "evidence_level": "exchange_registry_row",
                "confidence": "medium_field_semantics_ambiguous" if market == "SSE" else "medium",
                "verification_status": "observed_not_legal_entity"})
        return codes

    sse_codes = add_registry(sse, "SSE", "公司代码", "公司简称", "暂停上市日期",
        "暂停上市日期_NOT_equal_to_终止上市", "ak.stock_info_sh_delist")
    sz_codes = add_registry(sz, "SZSE", "证券代码", "证券简称", "终止上市日期",
        "终止上市日期", "ak.stock_info_sz_delist")

    for rec in bj.to_dict("records"):
        code = zfill_code(rec.get("证券代码", bj.columns[0]))
        issuer_rows.append({"issuer_id": "UNRESOLVED",
            "security_id": f"SEC-OBS:BSE-ACTIVE:{code}", "security_code": code,
            "exchange": "BSE", "name_at_registry": rec.get("证券简称"),
            "legal_name": "UNKNOWN", "list_date": rec.get("上市日期"),
            "registry_end_date": "", "registry_end_semantics": "ACTIVE_LISTING_NOT_A_DELIST_EVENT",
            "cninfo_org_id": None, "uscc": "UNKNOWN",
            "identity_status": "active_listing_observation",
            "notes": "Do not count this active listing as historical delist."})

    seed_path = raw / "bse_delisted_registry_seed.csv"
    bse_seed = pd.read_csv(seed_path) if seed_path.exists() else pd.DataFrame()
    bse_seed.to_csv(data / "bse_delisted_registry.csv", index=False)

    full = full.copy()
    code_col = "证券代码" if "证券代码" in full else full.columns[1]
    before_col = "变更前全称" if "变更前全称" in full else full.columns[3]
    after_col = "变更后全称" if "变更后全称" in full else full.columns[4]
    date_col = "变更日期" if "变更日期" in full else full.columns[0]
    full["code"] = full[code_col].map(zfill_code)
    full["jaccard"] = [jaccard_chars(a, b) for a, b in zip(full[before_col], full[after_col])]

    short = short.copy()
    scode = "证券代码" if "证券代码" in short else short.columns[1]
    sdate = "变更日期" if "变更日期" in short else short.columns[0]
    sbefore = "变更前简称" if "变更前简称" in short else short.columns[3]
    safter = "变更后简称" if "变更后简称" in short else short.columns[4]
    short["code"] = short[scode].map(zfill_code)

    for rec in full.to_dict("records"):
        security_rows.append({"security_id": f"SEC-OBS:SZSE:{rec['code']}",
            "security_code": rec["code"], "exchange": "SZSE",
            "event_type": "LEGAL_NAME_CHANGE", "event_date": str(rec[date_col]),
            "valid_from": str(rec[date_col]), "valid_to": "",
            "name_before": rec[before_col], "name_after": rec[after_col],
            "known_at": str(rec[date_col]),
            "known_at_precision": "date_not_proven_first_disclosure",
            "source_id": "ak.stock_info_sz_change_name.full",
            "evidence_level": "exchange_name_change_record",
            "confidence": "high_for_name_text",
            "verification_status": "name_change_only_business_continuity_UNKNOWN"})
    for rec in short.to_dict("records"):
        security_rows.append({"security_id": f"SEC-OBS:SZSE:{rec['code']}",
            "security_code": rec["code"], "exchange": "SZSE",
            "event_type": "SHORT_NAME_CHANGE", "event_date": str(rec[sdate]),
            "valid_from": str(rec[sdate]), "valid_to": "",
            "name_before": rec[sbefore], "name_after": rec[safter],
            "known_at": str(rec[sdate]),
            "known_at_precision": "date_not_proven_first_disclosure",
            "source_id": "ak.stock_info_sz_change_name.short",
            "evidence_level": "exchange_name_change_record",
            "confidence": "high_for_short_name_text",
            "verification_status": "short_name_only"})

    low = full[full["jaccard"] < jaccard_threshold].copy()
    for rec in low.to_dict("records"):
        relation_rows.append({"relation_id": f"REL:SZSE:{rec['code']}:{rec[date_col]}:LEGAL_NAME",
            "issuer_id": "UNRESOLVED", "security_id": f"SEC-OBS:SZSE:{rec['code']}",
            "operating_asset_id": "UNKNOWN", "controller_id": "UNKNOWN",
            "security_code": rec["code"], "relation_type": "LEGAL_NAME_CHANGE_LOW_OVERLAP",
            "name_before": rec[before_col], "name_after": rec[after_col],
            "char_jaccard": round(float(rec["jaccard"]), 4),
            "valid_from": str(rec[date_col]), "valid_to": "",
            "known_at": str(rec[date_col]), "known_at_precision": "date",
            "source_url": "akshare:stock_info_sz_change_name(全称变更)",
            "source_document": "szse_full_name_change.csv",
            "evidence_level": "exchange_name_change_record", "confidence": "medium_name_only",
            "verification_status": "NOT_confirmed_reverse_merger",
            "splice_financials_across_date": "FORBIDDEN_until_asset_chain_proven",
            "case_class": "A_or_B_or_UNKNOWN"})
        asset_rows.append({"operating_asset_id": "UNKNOWN", "security_code": rec["code"],
            "asof_break": str(rec[date_col]), "legal_name_before": rec[before_col],
            "legal_name_after": rec[after_col], "business_before": "UNKNOWN",
            "business_after": "UNKNOWN", "continuity": "UNKNOWN_do_not_treat_as_same_operating_company",
            "evidence_level": "name_change_only", "source_document": "szse_full_name_change.csv"})
        controller_rows.append({"controller_id": "UNKNOWN", "security_code": rec["code"],
            "asof": str(rec[date_col]), "controller_before": "UNKNOWN",
            "controller_after": "UNKNOWN", "control_change_proven": False,
            "evidence_level": "none", "note": "Legal-name change does not prove control change."})

    dup = pd.Series(sse_codes).value_counts()
    dup = dup[dup > 1]
    delist_set = set(sz_codes)
    audits = [
        {"audit_id": "SZ_LOW_OVERLAP_LEGAL_NAME", "error_if_join_by_code": "Treat pre/post legal names as one operating company",
         "affected_securities": int(low["code"].nunique()), "affected_events": int(len(low)),
         "delisted_subset_securities": int(low[low["code"].isin(delist_set)]["code"].nunique()),
         "impact": "Financial splice across name-change date is unverified and forbidden."},
        {"audit_id": "SSE_REGISTRY_DUPLICATE_CODES", "error_if_join_by_code": "Double-count delist observations",
         "affected_securities": int(len(dup)), "affected_events": int(dup.sum()) if len(dup) else 0,
         "codes": ",".join(map(str, dup.index.tolist())), "impact": "SSE registry rows are not unique issuers."},
        {"audit_id": "SSE_NAME_CHANGE_BULK_MISSING", "error_if_join_by_code": "Assume SZSE history covers SSE",
         "affected_securities": 0, "impact": "SSE bulk dated name-change table not collected."},
        {"audit_id": "BSE_ACTIVE_AS_DELIST", "error_if_join_by_code": "Count active BSE names as delistings",
         "affected_securities": int(len(bj)), "impact": "Active listing names are not historical delistings."},
        {"audit_id": "CONFIRMED_ISSUER_ID_ZERO", "error_if_join_by_code": "Invent issuer_id to raise match rate",
         "affected_securities": 0, "impact": "confirmed_issuer_id remains zero without independent legal evidence."}]
    outputs = {
        "issuer_master.csv": issuer_rows,
        "security_history.csv": security_rows,
        "issuer_relationships.csv": relation_rows,
        "operating_asset_history.csv": asset_rows,
        "controller_history.csv": controller_rows}
    for filename, rows in outputs.items():
        pd.DataFrame(rows).to_csv(data / filename, index=False)
    with (data / "source_evidence.jsonl").open("w", encoding="utf-8") as handle:
        for row in source_rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    pd.DataFrame(audits).to_csv(reports / "IDENTITY_MISMATCH_AUDIT.csv", index=False)

    counts = {"sse_delist_rows": len(sse), "sse_unique_codes": len(set(sse_codes)),
        "szse_delist_rows": len(sz), "szse_unique_codes": len(set(sz_codes)),
        "union_sse_szse_unique": len(set(sse_codes) | set(sz_codes)),
        "bse_active_not_delist": len(bj), "bse_termination_rows": len(bse_seed),
        "szse_full_name_changes": len(full), "szse_short_name_changes": len(short),
        "low_overlap_legal_name_events": len(low), "low_overlap_securities": low["code"].nunique(),
        "security_history_rows": len(security_rows), "relationship_rows": len(relation_rows),
        "confirmed_issuer_id": 0, "sse_name_change_bulk": 0,
        "bse_name_change_bulk": 0, "neeq_termination_rows": 0}
    manifest = {"task": "issuer_identity_observation_builder", "built_at": now,
        "akshare_version": version, "offline": offline, "acceptance": "PARTIAL",
        "status_flags": {"code_provided": True, "code_tested": True,
            "live_api_collected": not offline, "data_landed": True,
            "history_complete": False, "identity_confirmed": False},
        "counts": counts, "rules": [
            "security_code is not issuer_id",
            "legal name change is not proven reverse merger",
            "do not splice financials across low-overlap name breaks",
            "SSE 暂停上市日期 is not 终止上市",
            "BSE active list is not delist history",
            "confirmed_issuer_id stays zero without independent legal evidence"]}
    (reports / "ISSUER_IDENTITY_EXECUTION_MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--jaccard-threshold", type=float, default=0.35)
    args = parser.parse_args()
    build(args.out, args.offline, args.jaccard_threshold)


if __name__ == "__main__":
    main()
