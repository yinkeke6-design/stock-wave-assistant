#!/usr/bin/env python3
"""Targeted CNINFO title/content search probe for pre-launch catalyst classes.

This is a low-volume metadata-only discovery experiment. It samples short,
historical windows and a small set of catalyst keywords; it does not download
PDFs and does not establish causal effects.
"""
from __future__ import annotations
import json, time, re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ENDPOINT = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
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

def payload(column,plate,start,end,keyword):
    return {
        "pageNum":"1","pageSize":"20","column":column,"tabName":"fulltext",
        "plate":plate,"stock":"","searchkey":keyword,"secid":"","category":"",
        "trade":"","seDate":f"{start}~{end}","sortName":"","sortType":"",
        "isHLtitle":"true",
    }

def norm(x):
    ms=x.get("announcementTime")
    try:
        dt=datetime.fromtimestamp(int(ms)/1000,ZoneInfo("Asia/Shanghai")) if ms is not None else None
    except (ValueError,TypeError,OverflowError):
        dt=None
    path=x.get("adjunctUrl") or ""
    m=re.search(r"finalpage/(\\d{4}-\\d{2}-\\d{2})/",path)
    return {
        "code":x.get("secCode"),"name":x.get("secName"),
        "title":x.get("announcementTitle") or x.get("title"),
        "published_shanghai":dt.isoformat() if dt else None,
        "time_quality":"MISSING" if dt is None else ("DATE_ONLY" if dt.strftime("%H:%M:%S")=="00:00:00" else "CLOCK_TIME_UNVERIFIED"),
        "pdf_path_date":m.group(1) if m else None,
        "announcement_id":x.get("announcementId"),"pdf_path":x.get("adjunctUrl"),
    }

def main():
    out={"status":"TARGETED_KEYWORD_METADATA_PROBE_ONLY","endpoint":ENDPOINT,
         "keywords":[{"type":k,"query":q} for k,q in KEYWORDS],"results":[]}
    for start,end in WINDOWS:
        for column,plate in PROFILES:
            for kind,keyword in KEYWORDS:
                item={"start":start,"end":end,"market":column,"keyword_type":kind,"keyword":keyword}
                try:
                    req=Request(ENDPOINT,data=urlencode(payload(column,plate,start,end,keyword)).encode(),
                      headers={"User-Agent":"Mozilla/5.0 (compatible; MainWaveResearch/1.0)",
                      "Accept":"application/json, text/plain, */*",
                      "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
                      "Referer":"https://www.cninfo.com.cn/","Origin":"https://www.cninfo.com.cn"})
                    with urlopen(req,timeout=25) as r:
                        data=json.loads(r.read().decode("utf-8"))
                        rec=data.get("announcements") or []
                        total=data.get("totalAnnouncement") or data.get("totalRecordNum") or data.get("total") or 0
                        item.update({"http_status":r.status,"total_hits":int(total),
                          "page1_count":len(rec),"sample":[norm(x) for x in rec[:20]],
                          "response_keys":sorted(data.keys())})
                except HTTPError as e:
                    item.update({"http_status":e.code,"error":e.read(300).decode("utf-8","replace")})
                except (URLError,TimeoutError,ValueError,TypeError) as e:
                    item["error"]=f"{type(e).__name__}: {e}"
                out["results"].append(item)
                print(f"{start} {column} {kind}: {item.get('total_hits')} hits {item.get('error','')}",flush=True)
                time.sleep(0.5)
    ok=[x for x in out["results"] if x.get("http_status")==200 and "error" not in x]
    out["summary"]={
      "queries":len(out["results"]),"http_200":len(ok),
      "nonempty":sum(x.get("total_hits",0)>0 for x in ok),
      "sum_keyword_hits_not_deduplicated":sum(x.get("total_hits",0) for x in ok),
      "records_sampled":sum(x.get("page1_count",0) for x in ok),
      "unique_codes_in_samples":len({r.get("code") for x in ok for r in x.get("sample",[]) if r.get("code")}),
      "warning":"Search results may overlap across keywords; fulltext matches are not necessarily title-level or catalyst-confirmed. Counts are not deduplicated."
    }
    Path("output").mkdir(exist_ok=True)
    Path("output/CNINFO-TARGETED-KEYWORD-PROBE.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(out["summary"],ensure_ascii=False),flush=True)
    if not ok: raise SystemExit("No successful CNINFO keyword probes")

if __name__=="__main__": main()
