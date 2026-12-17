#!/usr/bin/env python3
"""Bounded paginated CNINFO metadata probe; not a causal or profitability test."""
from __future__ import annotations
import json, time, re, html, math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ENDPOINT = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
PAGE_SIZE = 30  # CNINFO endpoint effectively returned 30 rows/page in the prior probe
MAX_PAGES = 32
WINDOWS = [
    ("2012-07-01","2012-07-07"), ("2014-09-22","2014-09-24"),
    ("2016-06-01","2016-06-07"), ("2018-10-08","2018-10-14"),
    ("2020-03-02","2020-03-08"), ("2022-08-01","2022-08-07"),
    ("2024-04-08","2024-04-14"), ("2026-06-01","2026-06-07"),
]
PROFILES=[("szse","sz"),("sse","sh")]
KEYWORDS=[
    ("ORDER_CONTRACT","重大合同"), ("BID_WIN","中标"),
    ("EARNINGS_FORECAST","业绩预告"), ("PRICE_INCREASE","涨价"),
    ("MASS_PRODUCTION","量产"),
]

def payload(column,plate,start,end,keyword,page_num=1):
    return {
        "pageNum":str(page_num),"pageSize":str(PAGE_SIZE),"column":column,"tabName":"fulltext",
        "plate":plate,"stock":"","searchkey":keyword,"secid":"","category":"",
        "trade":"","seDate":f"{start}~{end}","sortName":"","sortType":"",
        "isHLtitle":"true",
    }

def pagination_plan(data, max_pages=MAX_PAGES):
    """Return server-reported total, planned pages, and whether the cap permits full traversal."""
    raw_total = data.get("totalAnnouncement")
    if raw_total in (None, ""):
        raw_total = data.get("totalRecordNum")
    if raw_total in (None, ""):
        raw_total = data.get("total", 0)
    total = int(raw_total or 0)
    raw_pages = data.get("totalpages")
    if raw_pages in (None, ""):
        raw_pages = data.get("totalPages")
    reported_pages = int(raw_pages) if raw_pages not in (None, "") else (math.ceil(total / PAGE_SIZE) if total else 1)
    reported_pages = max(1, reported_pages)
    # The endpoint has under-reported totalpages while totalAnnouncement exceeds
    # reported_pages * PAGE_SIZE. Fetch enough pages to reconcile the row count.
    count_implied_pages = max(1, math.ceil(total / PAGE_SIZE)) if total else 1
    expected_pages = max(reported_pages, count_implied_pages)
    return total, min(expected_pages, max_pages), expected_pages <= max_pages, expected_pages

def pagination_complete(total, reported_pages, pages_fetched, records_fetched, uncapped):
    """Conservative completion: all server pages fetched and row count reconciles."""
    return bool(uncapped and pages_fetched == reported_pages and records_fetched >= total)

def clean_title(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"</?em>", "", value or ""))).strip()

def title_matches(kind, title):
    patterns = {
        "ORDER_CONTRACT": r"重大.{0,8}合同|合同.{0,8}重大|签署.{0,8}合同|签订.{0,8}合同",
        "BID_WIN": r"中标|预中标|中标候选",
        "EARNINGS_FORECAST": r"业绩预告|业绩快报|业绩预增|业绩预减|业绩修正",
        "PRICE_INCREASE": r"涨价|提价|价格上调|调价",
        "MASS_PRODUCTION": r"量产|批量生产|正式投产|投产公告",
    }
    return bool(re.search(patterns[kind], title))

def norm(x, kind):
    ms=x.get("announcementTime")
    try:
        dt=datetime.fromtimestamp(int(ms)/1000,ZoneInfo("Asia/Shanghai")) if ms is not None else None
    except (ValueError,TypeError,OverflowError):
        dt=None
    path=x.get("adjunctUrl") or ""
    m=re.search(r"finalpage/(\d{4}-\d{2}-\d{2})/",path)
    title=clean_title(x.get("announcementTitle") or x.get("title") or "")
    return {
        "code":x.get("secCode"),"name":x.get("secName"),"title":title,
        "title_keyword_match":title_matches(kind,title),
        "published_shanghai":dt.isoformat() if dt else None,
        "time_quality":"MISSING" if dt is None else ("DATE_ONLY" if dt.strftime("%H:%M:%S")=="00:00:00" else "CLOCK_TIME_UNVERIFIED"),
        "pdf_path_date":m.group(1) if m else None,
        "announcement_id":x.get("announcementId"),"pdf_path":x.get("adjunctUrl"),
    }

def fetch_page(column,plate,start,end,keyword,page_num):
    req=Request(ENDPOINT,data=urlencode(payload(column,plate,start,end,keyword,page_num)).encode(),
      headers={"User-Agent":"Mozilla/5.0 (compatible; MainWaveResearch/1.0)",
      "Accept":"application/json, text/plain, */*",
      "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
      "Referer":"https://www.cninfo.com.cn/","Origin":"https://www.cninfo.com.cn"})
    with urlopen(req,timeout=25) as r:
        return r.status,json.loads(r.read().decode("utf-8"))

def main():
    out={"status":"BOUNDED_PAGINATED_CNINFO_METADATA_PROBE_ONLY","endpoint":ENDPOINT,
         "page_size":PAGE_SIZE,"max_pages_per_query":MAX_PAGES,
         "keywords":[{"type":k,"query":q} for k,q in KEYWORDS],"results":[]}
    for start,end in WINDOWS:
        for column,plate in PROFILES:
            for kind,keyword in KEYWORDS:
                item={"start":start,"end":end,"market":column,"keyword_type":kind,"keyword":keyword}
                records=[]
                try:
                    status,data=fetch_page(column,plate,start,end,keyword,1)
                    total,planned_pages,uncapped,expected_pages=pagination_plan(data)
                    raw_reported_pages=data.get("totalpages")
                    if raw_reported_pages in (None, ""):
                        raw_reported_pages=data.get("totalPages")
                    reported_pages=int(raw_reported_pages) if raw_reported_pages not in (None, "") else expected_pages
                    rec=data.get("announcements") or []
                    if not isinstance(rec,list):
                        raise ValueError("page 1 announcements is not a list")
                    records.extend(norm(x,kind) for x in rec)
                    pages_fetched=1
                    error_page=None
                    page_errors=[]
                    for page in range(2,planned_pages+1):
                        time.sleep(0.4)
                        try:
                            page_status,page_data=fetch_page(column,plate,start,end,keyword,page)
                            if page_status != 200:
                                raise RuntimeError(f"HTTP {page_status}")
                            page_rows=page_data.get("announcements") or []
                            if not isinstance(page_rows,list):
                                raise ValueError("announcements is not a list")
                            records.extend(norm(x,kind) for x in page_rows)
                            pages_fetched += 1
                        except (HTTPError,URLError,TimeoutError,ValueError,TypeError,RuntimeError) as page_exc:
                            error_page=page
                            page_errors.append({"page":page,"error":f"{type(page_exc).__name__}: {page_exc}"})
                            break
                    complete=pagination_complete(total,expected_pages,pages_fetched,len(records),uncapped) and error_page is None
                    item.update({"http_status":status,"total_hits":total,
                      "planned_pages":planned_pages,"server_reported_pages":reported_pages,
                      "count_implied_expected_pages":expected_pages,
                      "page_cap_applied":not uncapped,
                      "pages_fetched":pages_fetched,"records_fetched":len(records),
                      "pagination_complete":complete,"error_page":error_page,
                      "page_errors":page_errors,
                      "sample":records,"response_keys":sorted(data.keys())})
                except HTTPError as e:
                    item.update({"http_status":e.code,"error":e.read(300).decode("utf-8","replace")})
                except (URLError,TimeoutError,ValueError,TypeError,RuntimeError) as e:
                    item["error"]=f"{type(e).__name__}: {e}"
                out["results"].append(item)
                print(f"{start} {column} {kind}: {item.get('records_fetched',0)}/{item.get('total_hits',0)} records; pages={item.get('pages_fetched',0)} {item.get('error','')}",flush=True)
                time.sleep(0.5)
    ok=[x for x in out["results"] if x.get("http_status")==200 and "error" not in x]
    sampled=[r for x in ok for r in x.get("sample",[])]
    matched=[r for r in sampled if r.get("title_keyword_match")]
    by_id={}
    missing_id=0
    for r in matched:
        aid=r.get("announcement_id")
        if aid is None or str(aid).strip()=="":
            missing_id+=1
            key=("fallback",r.get("code"),r.get("pdf_path"),r.get("title"))
        else:
            key=("id",str(aid))
        by_id.setdefault(key,r)
    per_type={}
    for kind,_ in KEYWORDS:
        group=[r for x in ok if x["keyword_type"]==kind for r in x.get("sample",[])]
        per_type[kind]={"records_fetched":len(group),
          "title_keyword_match":sum(bool(r.get("title_keyword_match")) for r in group),
          "unique_announcement_ids":len({str(r.get("announcement_id")) for r in group if r.get("announcement_id")})}
    out["summary"]={
      "queries":len(out["results"]),"http_200":len(ok),
      "nonempty":sum(x.get("total_hits",0)>0 for x in ok),
      "sum_keyword_hits_not_deduplicated":sum(x.get("total_hits",0) for x in ok),
      "records_fetched_across_pages":len(sampled),
      "title_keyword_matches":len(matched),
      "title_keyword_nonmatches":len(sampled)-len(matched),
      "unique_matched_announcement_ids_after_cross_keyword_dedup":len(by_id),
      "matched_records_missing_announcement_id":missing_id,
      "pagination_complete_queries":sum(bool(x.get("pagination_complete")) for x in ok),
      "pagination_capped_queries":sum(bool(x.get("page_cap_applied")) for x in ok),
      "pagination_row_count_mismatch_queries":sum(x.get("http_status")==200 and not x.get("pagination_complete") and not x.get("page_cap_applied") and not x.get("error_page") for x in ok),
      "page_error_queries":sum(bool(x.get("error_page")) for x in ok),
      "time_quality_counts":{q:sum(r.get("time_quality")==q for r in matched) for q in ("DATE_ONLY","CLOCK_TIME_UNVERIFIED","MISSING")},
      "per_type":per_type,
      "warning":"This is a bounded metadata/title probe, not a complete historical census. Queries capped at MAX_PAGES are explicitly incomplete. Title hits do not prove materiality, benefit, causality, or profitability."
    }
    Path("output").mkdir(exist_ok=True)
    Path("output/CNINFO-TARGETED-KEYWORD-PROBE.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(out["summary"],ensure_ascii=False),flush=True)
    if not ok: raise SystemExit("No successful CNINFO keyword probes")

if __name__=="__main__": main()
