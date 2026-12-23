#!/usr/bin/env python3
"""Bulk raw financial-statement acquisition via AkShare Sina adapter.

This preserves source-returned report fields without manufacturing PIT timestamps.
It is an acquisition adapter, not a claim of complete historical/PIT coverage.
"""
from __future__ import annotations
import argparse, hashlib, json, os, socket, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
import baostock as bs
import akshare as ak

def read_bs(rs):
    if rs.error_code != "0":
        raise RuntimeError(f"BaoStock {rs.error_code}: {rs.error_msg}")
    fields, rows = list(rs.fields), []
    while rs.next():
        rows.append(list(rs.get_row_data()))
    return fields, rows

def get_universe():
    """Return a deterministic universe selected identically by every shard.

    LONGXING_UNIVERSE_SOURCE=akshare_current forces the documented current-listed
    fallback on every shard. It must not be mixed with BaoStock shards because
    different universe ordering/counts would change modulo shard assignment.
    """
    mode = os.environ.get("LONGXING_UNIVERSE_SOURCE", "baostock").strip().lower()

    def normalize_current_codes(rows, source):
        records = []
        for row in rows:
            code = str(row.get("code", row.get("f12", ""))).strip()
            name = str(row.get("名称", row.get("name", row.get("f14", "")))).strip()
            if len(code) != 6 or not code.isdigit():
                continue
            if code.startswith(("60", "68", "90")):
                prefix = "sh"
            elif code.startswith(("00", "30")):
                prefix = "sz"
            elif code.startswith(("4", "8")):
                prefix = "bj"
            else:
                continue
            records.append({
                "code": f"{prefix}.{code}", "code_name": name, "type": "1",
                "_universe_source": source, "_universe_scope": "current_listed_only",
            })
        unique = {x["code"]: x for x in records}
        if not unique:
            raise RuntimeError(f"{source} returned no recognized A-share codes")
        return sorted(unique.values(), key=lambda x: x["code"])

    def eastmoney_current_universe(opener=None):
        # Independent raw JSON fallback: do not route through AkShare's SZSE HTML parser.
        params = {
            "pn": "1", "pz": "6000", "po": "1", "np": "1", "fltt": "2",
            "invt": "2", "fid": "f3",
            "fs": "m:1+t:2,m:1+t:23,m:0+t:6,m:0+t:80",
            "fields": "f12,f14",
        }
        url = "https://push2.eastmoney.com/api/qt/clist/get?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; LongxingResearch/1.0)",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://quote.eastmoney.com/center/gridlist.html",
        })
        open_url = opener or urllib.request.urlopen
        with open_url(request, timeout=35) as response:
            payload = json.loads(response.read().decode("utf-8"))
        data = payload.get("data") if isinstance(payload, dict) else None
        diff = data.get("diff") if isinstance(data, dict) else None
        if not isinstance(diff, list) or not diff:
            raise RuntimeError("Eastmoney current-listed universe response has no data.diff rows")
        total = int(data.get("total", 0) or 0)
        if total and len(diff) < total:
            raise RuntimeError(f"Eastmoney universe truncated: expected {total}, received {len(diff)}")
        return normalize_current_codes(diff, "Eastmoney push2 clist raw JSON")

    def akshare_current_universe():
        errors = []
        for attempt in range(3):
            try:
                frame = ak.stock_info_a_code_name()
                if frame is None or frame.empty:
                    raise RuntimeError("AkShare current-listed universe returned no securities")
                return normalize_current_codes(frame.to_dict(orient="records"), "AkShare stock_info_a_code_name")
            except Exception as exc:
                errors.append(f"AkShare attempt {attempt + 1}: {type(exc).__name__}: {exc}")
                if attempt < 2:
                    time.sleep(2 ** attempt)
        try:
            return eastmoney_current_universe()
        except Exception as exc:
            errors.append(f"Eastmoney raw fallback: {type(exc).__name__}: {exc}")
            raise RuntimeError("all current-listed universe sources failed: " + " | ".join(errors)) from exc

    if mode == "akshare_current":
        return akshare_current_universe()
    if mode != "baostock":
        raise ValueError(f"unsupported LONGXING_UNIVERSE_SOURCE: {mode}")

    rs = bs.login()
    if rs.error_code != "0":
        raise RuntimeError(
            f"BaoStock login failed ({rs.error_code} {rs.error_msg}); "
            "rerun all shards with LONGXING_UNIVERSE_SOURCE=akshare_current, "
            "never mix fallback and BaoStock shard universes"
        )
    try:
        fields, rows = read_bs(bs.query_stock_basic())
    finally:
        bs.logout()
    records = [dict(zip(fields, row)) for row in rows]
    selected = [x for x in records if x.get("type") == "1" and x.get("code")]
    for item in selected:
        item["_universe_source"] = "BaoStock query_stock_basic type=1"
        item["_universe_scope"] = "provider_returned_common_stock"
    return sorted({x["code"]: x for x in selected}.values(), key=lambda x: x["code"])

def shard(items,index,count):
    if count<1 or not 0<=index<count:
        raise ValueError("invalid shard index/count")
    return [item for i,item in enumerate(items) if i%count==index]

def sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def normalize_records(df, code, captured_at, statement_type):
    records=[]
    for row in df.to_dict(orient="records"):
        clean={}
        for key,value in row.items():
            if value is None:
                clean[str(key)]=None
            elif hasattr(value,"isoformat"):
                clean[str(key)]=value.isoformat()
            else:
                try:
                    if value != value: clean[str(key)]=None
                    else: clean[str(key)]=str(value)
                except Exception:
                    clean[str(key)]=str(value)
        # Preserve source columns verbatim; no synthetic announcement/knowledge timestamps.
        records.append({"security_code":code,"source":"AkShare stock_financial_report_sina",
                        "statement_type":statement_type,
                        "captured_at":captured_at,"source_fields":clean,
                        "report_period":next((clean[k] for k in clean if "报告日" in k or "报告期" in k),None),
                        "source_announcement_date":next((clean[k] for k in clean if "公告日期" in k or "披露日期" in k),None),
                        "first_public_at":None,"known_at":None,
                        "pit_status":"not_pit_ready"})
    return records


STATEMENT_TYPES = ("资产负债表", "利润表", "现金流量表")

def collect_security_statements(fetch, code, retries=3, sleep=time.sleep):
    """Fetch all three statements with bounded retries and explicit empty/error states."""
    symbol = code.replace(".", "")
    records, nonempty_types, empty_types, errors = [], [], [], []
    for statement_type in STATEMENT_TYPES:
        last_error = None
        for attempt in range(1, retries + 1):
            try:
                frame = fetch(symbol=symbol, indicator=statement_type)
                captured_at = datetime.now(timezone.utc).isoformat()
                if frame is None or not hasattr(frame, "to_dict"):
                    raise RuntimeError(f"unexpected adapter result type: {type(frame).__name__}")
                statement_records = normalize_records(frame, code, captured_at, statement_type)
                if statement_records:
                    records.extend(statement_records)
                    nonempty_types.append(statement_type)
                else:
                    empty_types.append(statement_type)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                if attempt < retries:
                    sleep(min(2 ** (attempt - 1), 15))
        if last_error is not None:
            errors.append({"code": code, "statement_type": statement_type, "error": str(last_error), "attempts": retries})
    return records, nonempty_types, empty_types, errors

def main():
    socket.setdefaulttimeout(35)
    p=argparse.ArgumentParser()
    p.add_argument("--shard-index",type=int,required=True)
    p.add_argument("--shard-count",type=int,default=8)
    p.add_argument("--output",default="financial-output")
    p.add_argument("--pause",type=float,default=0.25)
    p.add_argument("--retries",type=int,default=3)
    a=p.parse_args()
    out=Path(a.output); out.mkdir(parents=True,exist_ok=True)
    universe=get_universe()
    selected=shard(universe,a.shard_index,a.shard_count)
    collection_started_at=datetime.now(timezone.utc).isoformat()
    rows=[]; failures=[]; successful=[]; partial=[]; empty=[]
    statement_record_counts={name:0 for name in STATEMENT_TYPES}
    fetch=getattr(ak,"stock_financial_report_sina",None)
    if not callable(fetch):
        raise RuntimeError("AkShare stock_financial_report_sina adapter unavailable; refusing silent empty output")
    for n,sec in enumerate(selected,1):
        code=sec["code"]
        records, nonempty_types, empty_types, errors=collect_security_statements(fetch,code,retries=max(1,a.retries))
        rows.extend(records)
        for record in records:
            statement_record_counts[record["statement_type"]] += 1
        failures.extend(errors)
        if errors:
            # A security is failed if any statement request errored, even if other statements returned rows.
            print(f"[FINANCIAL ERROR] {code}: failed={len(errors)}/3 empty={len(empty_types)} rows={len(records)}",flush=True)
        elif len(nonempty_types)==3:
            successful.append(code)
            print(f"[FINANCIAL] {n}/{len(selected)} {code} statements=3/3 rows={len(records)}",flush=True)
        elif nonempty_types:
            partial.append({"code":code,"nonempty_statements":nonempty_types,"empty_statements":empty_types})
            print(f"[FINANCIAL PARTIAL] {n}/{len(selected)} {code} statements={len(nonempty_types)}/3 rows={len(records)}",flush=True)
        else:
            empty.append(code)
            print(f"[FINANCIAL EMPTY] {n}/{len(selected)} {code}",flush=True)
        time.sleep(max(0,a.pause))
    data_path=out/f"financial-statements-shard-{a.shard_index}.jsonl"
    with data_path.open("w",encoding="utf-8") as f:
        for item in rows: f.write(json.dumps(item,ensure_ascii=False,allow_nan=False)+"\n")
    summary={
      "schema_version":1,"dataset_id":"financial_statements_raw_sina",
      "source":"AkShare stock_financial_report_sina","source_url":"https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022",
      "akshare_version":getattr(ak,"__version__","unknown"),
      "collection_started_at":collection_started_at,"collection_finished_at":datetime.now(timezone.utc).isoformat(),"shard_index":a.shard_index,"shard_count":a.shard_count,
      "universe_source":selected[0].get("_universe_source", "unknown") if selected else "unknown",
      "universe_scope":selected[0].get("_universe_scope", "unknown") if selected else "unknown",
      "universe_count_provider_returned":len(universe),"assigned_security_count":len(selected),
      "successful_security_count":len(successful),"partial_security_count":len(partial),"empty_security_count":len(empty),
      "statement_types":list(STATEMENT_TYPES),"statement_record_counts":statement_record_counts,
      "failed_security_count":len({x["code"] for x in failures}),"failed_statement_request_count":len(failures),"record_count":len(rows),
      "successful_codes":successful,"partial_securities":partial,"empty_codes":empty,"failures":failures,
      "file":data_path.name,"sha256":sha256(data_path),
      "status":"partial" if failures or empty or partial else "acquired_unverified",
      "pit_ready":False,
      "limitations":[
        "BaoStock's current security master is not a complete historical listed/delisted universe.",
        "AkShare Sina adapter coverage, statement types, restatements and source completeness require independent validation.",
        "Source-returned announcement date is preserved as a raw field only; it is not promoted to first_public_at or known_at.",
        "No report-period-to-publication-time inference is allowed.",
        "An empty response is recorded separately from a successful nonempty response."
      ]}
    (out/f"financial-statements-summary-{a.shard_index}.json").write_text(
        json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k not in ("successful_codes","empty_codes","failures")},ensure_ascii=False),flush=True)
    if not successful or failures or empty or partial:
        return 1
    return 0

if __name__=="__main__":
    sys.exit(main())
