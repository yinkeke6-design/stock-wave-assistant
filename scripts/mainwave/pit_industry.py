"""Point-in-Time historical industry snapshot loader & industry-chain mapper."""
from __future__ import annotations

import csv
import gzip
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .data_standard import DEFAULT_INDUSTRY_DIR, norm_code, parse_date

# In-memory index keyed by resolved industry_dir path so batch runs decompress shards ONCE.
_SHARD_INDEX_CACHE: Dict[str, Dict[str, Any]] = {}


def _load_industry_index(industry_dir: Path) -> Optional[Dict[str, Any]]:
    key = str(industry_dir.resolve())
    if key in _SHARD_INDEX_CACHE:
        return _SHARD_INDEX_CACHE[key]
    shards = sorted(industry_dir.glob("*.csv.gz")) if industry_dir.exists() else []
    if not shards:
        return None
    by_code: Dict[str, List[Tuple[str, str, str, str, str]]] = defaultdict(list)
    by_snap_ind: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    snap_dates = set()
    for shard in shards:
        with gzip.open(shard, "rt", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            hdr = next(reader, [])
            idx = {h: i for i, h in enumerate(hdr)}
            i_sd = idx["snapshot_date"]
            i_ud = idx["updateDate"]
            i_cd = idx["code"]
            i_nm = idx["code_name"]
            i_ind = idx["industry"]
            i_cls = idx["industryClassification"]
            for r in reader:
                sd = r[i_sd].strip()[:10]
                rc = norm_code(r[i_cd])
                if not sd or not rc:
                    continue
                ud = r[i_ud].strip()[:10]
                ind = r[i_ind].strip()
                nm = r[i_nm].strip()
                cls = r[i_cls].strip()
                snap_dates.add(sd)
                by_code[rc].append((sd, ud, nm, ind, cls))
                by_snap_ind[(sd, ind)].append((rc, ud))
    for rc in by_code:
        by_code[rc].sort(key=lambda x: x[0])
    index = {
        "by_code": by_code,
        "by_snap_ind": by_snap_ind,
        "snap_dates": sorted(snap_dates),
    }
    _SHARD_INDEX_CACHE[key] = index
    return index


def query_pit_industry(
    code: str,
    asof_date: str,
    *,
    industry_dir: Path = DEFAULT_INDUSTRY_DIR,
) -> Dict[str, Any]:
    """Return latest CSRC industry snapshot strictly <= asof_date plus peer stocks in same PIT industry."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        raise ValueError(f"Invalid code={code} or asof_date={asof_date}")

    index = _load_industry_index(industry_dir)
    if not index:
        return {
            "status": "NOT_AVAILABLE",
            "reason": f"No industry snapshot shards in {industry_dir}",
            "code": normed,
            "asof_date": asof.isoformat(),
        }

    asof_s = asof.isoformat()
    snaps_le = [d for d in index["snap_dates"] if d <= asof_s]
    future_snaps = len(index["snap_dates"]) - len(snaps_le)

    recs = index["by_code"].get(normed, [])
    best = None
    future_code_rows = 0
    for sd, ud, nm, ind, cls in recs:
        if sd > asof_s:
            future_code_rows += 1
            continue
        if ud and ud > asof_s:
            continue
        if best is None or sd > best[0]:
            best = (sd, ud, nm, ind, cls)

    if not best:
        return {
            "status": "NOT_AVAILABLE",
            "reason": f"No PIT industry snapshot found for {normed} on or before {asof_s}",
            "code": normed,
            "asof_date": asof_s,
            "snapshots_le_asof": len(snaps_le),
            "future_rows_blocked": max(future_code_rows, future_snaps),
        }

    latest_snap, ud, nm, target_industry, cls = best
    # Peer membership is also point-in-time: a row can carry a future updateDate
    # even when its snapshot_date is old. Never leak that later revision into
    # the historical peer set.
    peer_rows = index["by_snap_ind"].get((latest_snap, target_industry), [])
    peers = sorted({peer_code for peer_code, peer_update in peer_rows
                    if not peer_update or peer_update <= asof_s})
    snap_dt = parse_date(latest_snap)
    lag_days = (asof - snap_dt).days if snap_dt else None
    return {
        "status": "AVAILABLE",
        "code": normed,
        "code_name": nm,
        "asof_date": asof_s,
        "snapshot_date": latest_snap,
        "updateDate": ud or None,
        "lag_days_from_snapshot": lag_days,
        "industry_code": target_industry,
        "taxonomy": cls or "证监会行业分类",
        "resolution": "monthly_snapshot_not_daily",
        "pit_peer_count": len(peers),
        "pit_peer_codes": peers,
        "snapshots_available_le_asof": len(snaps_le),
        "future_rows_blocked": max(future_code_rows, future_snaps),
    }


def evaluate_policy_industry_chain(
    policy_record: Optional[Dict[str, Any]],
    pit_industry: Dict[str, Any],
) -> Dict[str, Any]:
    """Map policy sectors/keywords against historical PIT industry taxonomy transparently."""
    if pit_industry.get("status") != "AVAILABLE":
        return {
            "status": "NOT_AVAILABLE",
            "chain_alignment": "UNKNOWN_NO_PIT_INDUSTRY",
            "reason": pit_industry.get("reason"),
        }
    if not policy_record:
        return {
            "status": "PARTIAL",
            "chain_alignment": "NO_POLICY_CONTEXT",
            "pit_industry": pit_industry.get("industry_code"),
        }

    ind_name = pit_industry.get("industry_code", "")
    keywords = policy_record.get("policy_keywords", [])
    matched_kws = [kw for kw in keywords if kw in ind_name]
    legacy_other = "其他制造业" in ind_name or "综合" in ind_name
    if matched_kws:
        alignment = "DIRECT_CSRC_INDUSTRY_MATCH"
        note = f"历史时点证监会行业[{ind_name}]直接命中政策关键词{matched_kws}。"
    elif legacy_other:
        alignment = "LEGACY_BROAD_TAXONOMY_REQUIRES_ISSUER_EVIDENCE"
        note = f"历史时点证监会行业为宽泛旧分类[{ind_name}]（如2001版过渡期分类），单靠行业分类无法确认受益，必须穿透公司主营业务与历史公告。"
    else:
        alignment = "CROSS_SECTOR_REQUIRES_ISSUER_EVIDENCE"
        note = f"历史时点行业[{ind_name}]未直接匹配政策关键词{keywords}，必须依据公司历史主营与公告核验。"

    return {
        "status": "AVAILABLE",
        "event_id": policy_record.get("event_id"),
        "pit_industry": ind_name,
        "snapshot_date": pit_industry.get("snapshot_date"),
        "matched_keywords": matched_kws,
        "chain_alignment": alignment,
        "pit_peer_count": pit_industry.get("pit_peer_count"),
        "note": note,
    }
