#!/usr/bin/env python3
"""Backfill A-share announcements by calendar date using AkShare's Eastmoney adapter.

This is an acquisition adapter, not proof of exchange-complete coverage. Every queried
date is accounted for, raw rows are preserved, and failed dates remain explicit.
"""
from __future__ import annotations
import argparse, csv, gzip, hashlib, json, os, random, re, sys, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc

def parse_day(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()

def dates_for_shard(start: date, end: date, shard_index: int, shard_count: int):
    """Stable, disjoint calendar-date partition; every date belongs to one shard."""
    if shard_count < 1 or not 0 <= shard_index < shard_count:
        raise ValueError("shard index must be in [0, shard_count)")
    d = start
    offset = 0
    while d <= end:
        if offset % shard_count == shard_index:
            yield d
        d += timedelta(days=1)
        offset += 1

def jsonable(v):
    if hasattr(v, "isoformat"):
        try: return v.isoformat()
        except Exception: pass
    if v is None: return None
    try:
        if v != v: return None
    except Exception: pass
    return str(v) if not isinstance(v, (str, int, float, bool, list, dict)) else v

def stable_hash(obj) -> str:
    raw=json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str, separators=(",",":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def normalize(row, day, captured_at, source_version):
    r={str(k):jsonable(v) for k,v in row.items()}
    # Eastmoney adapter rows carry the untouched API object separately. Preserve
    # that object as raw_payload; keep normalized adapter fields in canonical columns.
    raw_payload=r.get("_eastmoney_raw")
    if not isinstance(raw_payload, dict):
        raw_payload=r
    raw_payload={str(k):jsonable(v) for k,v in raw_payload.items()}
    def pick(*names):
        for n in names:
            if n in r and r[n] not in (None, ""): return r[n]
        return None
    code=pick("股票代码","证券代码","代码","stock_code","code")
    title=pick("公告标题","标题","公告名称","title")
    reported_date=pick("公告日期","发布日期","日期","publish_date","date") or day.isoformat()
    published_at=pick("首次披露时间","首次公告时间","披露时间","公告时间","publish_time","first_public_at")
    # A date-only field is not an exact first-publication timestamp.
    if published_at is not None and not re.search(r"\d{1,2}:\d{2}",str(published_at)):
        published_at=None
    url=pick("公告链接","详情链接","下载链接","网址","URL","url","公告地址")
    record_id=pick("公告ID","公告编号","信息ID","公告唯一标识","编码","art_code","id")
    identity=record_id or stable_hash([code,reported_date,title,url])
    return {
      "source":"eastmoney.security.ann",
      "source_provider":"Eastmoney public announcement index API",
      "source_version":source_version,
      "source_record_id":str(identity),
      "stock_code":str(code) if code is not None else None,
      "stock_name":pick("股票简称","证券简称","名称","name"),
      "title":str(title) if title is not None else None,
      "announcement_type":pick("公告类型","分类","类型","type"),
      "source_reported_date":str(reported_date),
      "first_public_at":str(published_at) if published_at is not None else None,
      "known_at":None,
      "source_time_precision":"timestamp" if published_at is not None else "date_only_or_missing",
      "event_date":day.isoformat(),
      "source_url":str(url) if url is not None else None,
      "captured_at":captured_at,
      "raw_payload":raw_payload,
      "raw_payload_hash":stable_hash(raw_payload),
      "quality_status":"unverified_source_record"
    }

def fetch_eastmoney_day(day: date, request_json=None, retries: int = 4):
    """Fetch one calendar day's announcement index from Eastmoney's public API.

    Empty, structurally valid result sets are returned as []; malformed responses
    and transport failures raise so the caller records the date as failed.
    """
    import requests

    endpoint = "https://np-anotice-stock.eastmoney.com/api/security/ann"
    session = requests.Session()

    def default_request(params):
        response = session.get(
            endpoint,
            params=params,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.eastmoney.com/",
            },
            timeout=25,
        )
        response.raise_for_status()
        return response.json()

    fetch = request_json or default_request
    page = 1
    page_size = 100
    collected = []
    total = None
    while True:
        params = {
            "page_index": page,
            "page_size": page_size,
            "ann_type": "A",
            "client_source": "web",
            "f_node": "0",
            "s_node": "0",
            "begin_time": day.isoformat(),
            "end_time": day.isoformat(),
            "stock_list": "",
        }
        payload = None
        last_error = None
        for attempt in range(max(1, retries)):
            try:
                payload = fetch(params)
                break
            except Exception as exc:
                last_error = exc
                if attempt + 1 < max(1, retries):
                    time.sleep(min(8, 2 ** attempt))
        if payload is None:
            raise RuntimeError(f"Eastmoney request failed for {day}: {last_error!r}")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("list"), list):
            raise RuntimeError(f"Malformed Eastmoney response for {day}: {payload!r}")
        if "total_hits" not in data:
            raise RuntimeError(f"Eastmoney response missing total_hits for {day}")
        try:
            page_total = int(data["total_hits"] or 0)
        except (TypeError, ValueError):
            raise RuntimeError(f"Invalid total_hits for {day}: {data.get('total_hits')!r}")
        if total is None:
            total = page_total
        elif page_total != total:
            raise RuntimeError(f"Eastmoney total_hits changed during pagination for {day}")
        items = data["list"]
        for item in items:
            if not isinstance(item, dict):
                continue
            codes = item.get("codes") or []
            code = None
            if isinstance(codes, list) and codes and isinstance(codes[0], dict):
                code = codes[0].get("stock_code") or codes[0].get("code")
            collected.append({
                "公告ID": item.get("art_code"),
                "公告标题": item.get("title"),
                "公告日期": item.get("notice_date") or day.isoformat(),
                "股票代码": code,
                "公告类型": (codes[0].get("ann_type") if isinstance(codes, list) and codes and isinstance(codes[0], dict) else None),
                "公告链接": item.get("adjunct_url") or item.get("url"),
                **{"_eastmoney_raw": item},
            })
        if not items or len(collected) >= total or len(items) < page_size:
            break
        page += 1
    if total and len(collected) < total:
        raise RuntimeError(f"Eastmoney pagination incomplete for {day}: {len(collected)}/{total}")
    return collected


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--start",required=True,help="YYYY-MM-DD inclusive")
    ap.add_argument("--end",required=True,help="YYYY-MM-DD inclusive")
    ap.add_argument("--out",default="artifacts/announcements")
    ap.add_argument("--sleep",type=float,default=0.8)
    ap.add_argument("--shard-index",type=int,default=0)
    ap.add_argument("--shard-count",type=int,default=1)
    ap.add_argument("--retries",type=int,default=4)
    ap.add_argument("--resume",action="store_true")
    ap.add_argument("--upload-hf",action="store_true")
    ap.add_argument("--hf-repo",default=os.getenv("HF_DATASET_REPO","yinkaka2024/longxing-stock-data"))
    a=ap.parse_args()
    start,end=parse_day(a.start),parse_day(a.end)
    if end<start: raise SystemExit("--end must be >= --start")
    if a.shard_count < 1 or not 0 <= a.shard_index < a.shard_count:
        raise SystemExit("--shard-index must be between 0 and --shard-count - 1")
    assigned_dates=list(dates_for_shard(start,end,a.shard_index,a.shard_count))
    out=Path(a.out)
    if a.shard_count > 1:
        out=out/f"shard-{a.shard_index}-of-{a.shard_count}"
    out.mkdir(parents=True,exist_ok=True)
    state_path=out/"checkpoint.json"
    state=json.loads(state_path.read_text("utf-8")) if a.resume and state_path.exists() else {"completed_dates":[],"failed_dates":[]}
    completed=set(state.get("completed_dates",[]))
    version="eastmoney-direct-adapter-v1"
    all_records=[]
    daily=[]
    failed=[]
    daily_dir=out/"by_date"
    daily_dir.mkdir(parents=True,exist_ok=True)
    for d in assigned_dates:
        ds=d.isoformat()
        day_file=daily_dir/f"{ds}.jsonl.gz"
        # A checkpoint alone is not proof that this run still has the date's data.
        # Resume only when the immutable per-day payload is present.
        if a.resume and ds in completed and day_file.exists():
            with gzip.open(day_file,"rt",encoding="utf-8") as saved:
                saved_rows=[json.loads(line) for line in saved if line.strip()]
            all_records.extend(saved_rows)
            daily.append({"date":ds,"status":"restored_from_checkpoint" if saved_rows else "restored_empty_unverified","row_count":len(saved_rows)})
            continue
        captured=datetime.now(UTC).isoformat()
        ok=False; rows=[]
        for attempt in range(1,a.retries+1):
            try:
                rows=fetch_eastmoney_day(d,retries=a.retries)
                ok=True
                break
            except Exception as e:
                err=repr(e)
                if attempt<a.retries:
                    time.sleep(min(30,2**attempt)+random.random())
        if ok:
            normalized=[normalize(x,d,captured,version) for x in rows]
            # Persist each date before advancing the checkpoint, so interrupted jobs
            # can resume without silently dropping earlier dates from the final archive.
            tmp=day_file.with_suffix(".jsonl.gz.tmp")
            with gzip.open(tmp,"wt",encoding="utf-8") as day_out:
                for record in normalized:
                    day_out.write(json.dumps(record,ensure_ascii=False)+"\n")
            tmp.replace(day_file)
            all_records.extend(normalized)
            daily.append({"date":ds,"status":"success" if rows else "empty_unverified","row_count":len(rows),"captured_at":captured})
            state["completed_dates"]=sorted(completed|{ds})
            completed.add(ds)
        else:
            failed.append({"date":ds,"error":err,"captured_at":captured})
            daily.append({"date":ds,"status":"failed","error":err,"captured_at":captured})
            state.setdefault("failed_dates",[]).append(ds)
        state["last_attempted_date"]=ds
        state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
        time.sleep(max(0,a.sleep))
    run_id=os.getenv("GITHUB_RUN_ID","local")
    stamp=datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    # De-duplicate by stable source_record_id but retain all raw variants in conflict file.
    by_id={}
    conflicts=[]
    for r in all_records:
        k=r["source_record_id"]
        if k in by_id and by_id[k]["raw_payload_hash"]!=r["raw_payload_hash"]:
            conflicts.append({"existing":by_id[k],"new":r})
        else: by_id.setdefault(k,r)
    records=list(by_id.values())
    data_path=out/f"announcements_{a.start}_{a.end}_{stamp}.jsonl.gz"
    with gzip.open(data_path,"wt",encoding="utf-8") as f:
        for r in records: f.write(json.dumps(r,ensure_ascii=False)+"\n")
    daily_path=out/f"daily_status_{a.start}_{a.end}_{stamp}.json"
    daily_path.write_text(json.dumps(daily,ensure_ascii=False,indent=2),encoding="utf-8")
    if conflicts:
        with gzip.open(out/f"duplicate_conflicts_{stamp}.jsonl.gz","wt",encoding="utf-8") as f:
            for x in conflicts: f.write(json.dumps(x,ensure_ascii=False)+"\n")
    manifest={
      "dataset":"company_announcements","run_id":run_id,"created_at":datetime.now(UTC).isoformat(),
      "requested_start":a.start,"requested_end":a.end,"source":"Eastmoney public announcement-index API",
      "adapter_version":version,"requested_calendar_days":(end-start).days+1,
      "shard_index":a.shard_index,"shard_count":a.shard_count,
      "queried_calendar_days":len(assigned_dates),
      "successful_days":sum(x["status"] in ("success","restored_from_checkpoint") for x in daily),
      "empty_unverified_days":sum(x["status"] in ("empty_unverified","restored_empty_unverified") for x in daily),
      "failed_days":failed,"raw_rows_returned":len(all_records),"deduplicated_records":len(records),
      "duplicate_conflict_count":len(conflicts),"data_file":data_path.name,"daily_status_file":daily_path.name,
      "data_sha256":hashlib.sha256(data_path.read_bytes()).hexdigest(),
      "coverage_warning":"Eastmoney daily index is not independently proven complete. Empty dates are marked empty_unverified, not verified no-disclosure days. Announcement date is not an exact first-publication timestamp; first_public_at and known_at remain null unless the source supplies a time-of-day. Validate against CNINFO and exchange originals before PIT use.",
      "strict_pit_ready":False
    }
    (out/f"manifest_{stamp}.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False))
    if a.upload_hf:
        token=os.getenv("HF_TOKEN")
        if not token: raise SystemExit("--upload-hf requested but HF_TOKEN is absent")
        from huggingface_hub import HfApi
        api=HfApi(token=token)
        api.create_repo(repo_id=a.hf_repo,repo_type="dataset",exist_ok=True)
        uploaded=api.upload_folder(repo_id=a.hf_repo,repo_type="dataset",folder_path=str(out),
          path_in_repo=f"company-announcements/runs/{run_id}/shard-{a.shard_index}-of-{a.shard_count}")
        print(json.dumps({"hf_upload":"success","repo_id":a.hf_repo,
          "path_in_repo":f"company-announcements/runs/{run_id}/shard-{a.shard_index:02d}-of-{a.shard_count:02d}",
          "commit_url":getattr(uploaded,"commit_url",None)},ensure_ascii=False))
    if failed: raise SystemExit(f"{len(failed)} date(s) failed; inspect daily status and rerun with --resume")

if __name__=="__main__": main()
