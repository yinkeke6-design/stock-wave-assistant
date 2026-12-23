#!/usr/bin/env python3
"""Backfill A-share announcements by calendar date using AkShare's Eastmoney adapter.

This is an acquisition adapter, not proof of exchange-complete coverage. Every queried
date is accounted for, raw rows are preserved, and failed dates remain explicit.
"""
from __future__ import annotations
import argparse, csv, gzip, hashlib, json, os, random, re, sys, time, math
import urllib.parse
import urllib.request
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

def fetch_eastmoney_notice_records(day: date, opener=None):
    """Direct Eastmoney fallback for AkShare's empty-day KeyError('代码') bug.

    A zero-hit response is a verified empty API response for that query date, not
    a failed request. Non-zero responses with malformed payloads remain errors.
    """
    open_url = opener or urllib.request.urlopen
    endpoint = "https://np-anotice-stock.eastmoney.com/api/security/ann"
    page_size = 100
    base_params = {
        "sr": "-1",
        "page_size": str(page_size),
        "page_index": "1",
        "ann_type": "A",
        "client_source": "web",
        "f_node": "0",
        "s_node": "0",
        "begin_time": day.isoformat(),
        "end_time": day.isoformat(),
    }

    def fetch_page(page_index):
        params = dict(base_params)
        params["page_index"] = str(page_index)
        url = endpoint + "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; LongxingResearch/1.0)",
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://data.eastmoney.com/notices/hsa/5.html",
            },
        )
        with open_url(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or "total_hits" not in data:
            raise RuntimeError("Eastmoney announcement API response missing data.total_hits")
        items = data.get("list")
        if not isinstance(items, list):
            raise RuntimeError("Eastmoney announcement API response data.list is not a list")
        return int(data["total_hits"]), items

    total_hits, first_page = fetch_page(1)
    if total_hits == 0:
        if first_page:
            raise RuntimeError("Eastmoney API reports zero total_hits but returned rows")
        return []
    if not first_page:
        raise RuntimeError("Eastmoney API reports positive total_hits but page 1 is empty")

    raw_items = list(first_page)
    total_pages = math.ceil(total_hits / page_size)
    for page_index in range(2, total_pages + 1):
        page_hits, items = fetch_page(page_index)
        if page_hits != total_hits:
            raise RuntimeError("Eastmoney total_hits changed during pagination")
        if not items:
            raise RuntimeError(f"Eastmoney page {page_index} is empty before expected end")
        raw_items.extend(items)

    records = []
    for item in raw_items:
        if not isinstance(item, dict):
            raise RuntimeError("Eastmoney announcement list contains a non-object row")
        codes = item.get("codes") or [{}]
        if not isinstance(codes, list):
            raise RuntimeError("Eastmoney announcement row codes is not a list")
        code = next(
            (x for x in codes if isinstance(x, dict) and str(x.get("ann_type", "")).startswith("A")),
            next((x for x in codes if isinstance(x, dict)), {}),
        )
        columns = item.get("columns") or [{}]
        if not isinstance(columns, list):
            raise RuntimeError("Eastmoney announcement row columns is not a list")
        column = next((x for x in columns if isinstance(x, dict)), {})
        stock_code = code.get("stock_code") or code.get("SECURITY_CODE") or code.get("code")
        art_code = item.get("art_code")
        row = dict(item)
        row.update({
            "股票代码": stock_code,
            "股票简称": code.get("short_name") or code.get("SECURITY_NAME_ABBR"),
            "公告标题": item.get("title"),
            "公告日期": item.get("notice_date"),
            "公告类型": column.get("column_name"),
            "公告ID": art_code,
            "公告链接": (
                f"https://data.eastmoney.com/notices/detail/{stock_code}/{art_code}.html"
                if stock_code and art_code else None
            ),
            "_eastmoney_raw": item,
        })
        records.append(row)
    if len(records) < total_hits:
        raise RuntimeError(
            f"Eastmoney pagination incomplete: expected {total_hits} rows, received {len(records)}"
        )
    return records


def fetch_notice_rows(ak, day: date):
    """Query the source API directly to avoid AkShare's lossy DataFrame reshaping.

    The AkShare adapter drops or assumes columns such as codes/columns and can
    raise for valid rows with missing classification fields. Preserve the raw
    source payload and classify explicit zero-hit responses as empty_unverified.
    The ak argument is retained for call-site compatibility; it is not the data source.
    """
    return fetch_eastmoney_notice_records(day)


def normalize(row, day, captured_at, source_version):
    r={str(k):jsonable(v) for k,v in row.items()}
    def pick(*names):
        for n in names:
            if n in r and r[n] not in (None, ""): return r[n]
        return None
    code=pick("股票代码","证券代码","代码","stock_code","code")
    title=pick("公告标题","标题","公告名称","title")
    reported_date=pick("公告日期","发布日期","日期","publish_date","date")
    source_timestamp=pick("首次披露时间","首次公告时间","披露时间","公告时间","publish_time","first_public_at")
    # A source timestamp is only a candidate until its field semantics and provenance
    # are independently verified. Never promote it to first_public_at by name alone.
    if source_timestamp is not None and not re.search(r"\d{1,2}:\d{2}",str(source_timestamp)):
        source_timestamp=None
    url=pick("公告链接","详情链接","下载链接","网址","URL","url","公告地址")
    record_id=pick("公告ID","公告编号","信息ID","公告唯一标识","编码","art_code","id")
    identity=record_id or stable_hash([code,reported_date,day.isoformat(),title,url])
    return {
      "source":"eastmoney.security.ann",
      "source_provider":"Eastmoney announcement index API",
      "source_version":source_version,
      "source_record_id":str(identity),
      "stock_code":str(code) if code is not None else None,
      "stock_name":pick("股票简称","证券简称","名称","name"),
      "title":str(title) if title is not None else None,
      "announcement_type":pick("公告类型","分类","类型","type"),
      "source_reported_date":str(reported_date) if reported_date is not None else None,
      "first_public_at":None,
      "source_reported_timestamp":str(source_timestamp) if source_timestamp is not None else None,
      "known_at":None,
      "source_time_precision":("offset_timestamp_unverified_semantics" if source_timestamp is not None and re.search(r"(?:Z|[+-]\d{2}:?\d{2})$",str(source_timestamp)) else "local_timestamp_timezone_unverified") if source_timestamp is not None else "date_only_or_missing",
      "query_date":day.isoformat(),
      "event_date":None,
      "source_url":str(url) if url is not None else None,
      "captured_at":captured_at,
      "raw_payload":r,
      "raw_payload_hash":stable_hash(r),
      "quality_status":"unverified_source_record"
    }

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
    state=json.loads(state_path.read_text("utf-8")) if a.resume and state_path.exists() else {"completed_dates":[],"failed_dates":[],"date_status":{}}
    state.setdefault("date_status", {})
    completed=set(state.get("completed_dates",[]))
    try:
        import akshare as ak
    except Exception as e:
        raise SystemExit("AkShare import failed: "+repr(e))
    version=getattr(ak,"__version__","unknown")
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
            restored_status = state["date_status"].get(ds, "empty_unverified" if not saved_rows else "success")
            daily.append({"date":ds,"status":"restored_from_checkpoint" if restored_status == "success" else "restored_empty_unverified","row_count":len(saved_rows)})
            continue
        captured=datetime.now(UTC).isoformat()
        ok=False; rows=[]
        for attempt in range(1,a.retries+1):
            try:
                rows=fetch_notice_rows(ak, d)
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
            state["date_status"][ds] = "success" if rows else "empty_unverified"
            state["failed_dates"] = [x for x in state.get("failed_dates", []) if x != ds]
        else:
            failed.append({"date":ds,"error":err,"captured_at":captured})
            daily.append({"date":ds,"status":"failed","error":err,"captured_at":captured})
            state["failed_dates"] = sorted(set(state.get("failed_dates", [])) | {ds})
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
      "requested_start":a.start,"requested_end":a.end,
      "source":"Eastmoney np-anotice-stock.eastmoney.com/api/security/ann (raw JSON)",
      "source_url":"https://np-anotice-stock.eastmoney.com/api/security/ann",
      "akshare_version":version,"requested_calendar_days":(end-start).days+1,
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
          path_in_repo=f"company-announcements/runs/{run_id}/shard-{a.shard_index:02d}-of-{a.shard_count:02d}")
        path_in_repo=f"company-announcements/runs/{run_id}/shard-{a.shard_index:02d}-of-{a.shard_count:02d}"
        remote=set(api.list_repo_files(repo_id=a.hf_repo,repo_type="dataset"))
        required={f"{path_in_repo}/{data_path.name}", f"{path_in_repo}/{daily_path.name}",
                  f"{path_in_repo}/{(out/f'manifest_{stamp}.json').name}", f"{path_in_repo}/checkpoint.json"}
        missing=sorted(required-remote)
        if missing:
            raise SystemExit("HF upload returned but remote verification is incomplete: "+", ".join(missing))
        print(json.dumps({"hf_upload":"uploaded_and_verified","repo_id":a.hf_repo,
          "path_in_repo":path_in_repo,"verified_required_files":sorted(required),
          "commit_url":getattr(uploaded,"commit_url",None)},ensure_ascii=False))
    if failed: raise SystemExit(f"{len(failed)} date(s) failed; inspect daily status and rerun with --resume")

if __name__=="__main__": main()
