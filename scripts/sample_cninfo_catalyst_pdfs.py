#!/usr/bin/env python3
"""Bounded CNINFO PDF sample and evidence extraction; exploratory, not a trading signal."""
from __future__ import annotations
import json, re, time, hashlib
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from datetime import datetime
from zoneinfo import ZoneInfo

ENDPOINT = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
PDF_BASE = "https://static.cninfo.com.cn/"
PAGE_SIZE = 30
WINDOWS = [
    ("2012-07-01","2012-07-07"), ("2014-09-22","2014-09-24"),
    ("2016-06-01","2016-06-07"), ("2018-10-08","2018-10-14"),
    ("2020-03-02","2020-03-08"), ("2022-08-01","2022-08-07"),
    ("2024-04-08","2024-04-14"), ("2026-06-01","2026-06-07"),
]
PROFILES = [("szse","sz"),("sse","sh")]
KEYWORDS = [
    ("ORDER_CONTRACT","重大合同"),
    ("BID_WIN","中标"),
    ("EARNINGS_FORECAST","业绩预告"),
]
MAX_PER_STRATUM = 2
MAX_PDFS = 36
MAX_PDF_BYTES = 12 * 1024 * 1024
TIMEOUT = 30

def query_page(column, plate, start, end, keyword):
    data = {
        "pageNum":"1","pageSize":str(PAGE_SIZE),"column":column,"tabName":"fulltext",
        "plate":plate,"stock":"","searchkey":keyword,"secid":"","category":"",
        "trade":"","seDate":f"{start}~{end}","sortName":"","sortType":"",
        "isHLtitle":"true",
    }
    req = Request(ENDPOINT, data=urlencode(data).encode(), headers={
        "User-Agent":"Mozilla/5.0 (compatible; MainWavePDFSample/1.0)",
        "Accept":"application/json, text/plain, */*",
        "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
        "Referer":"https://www.cninfo.com.cn/","Origin":"https://www.cninfo.com.cn",
    })
    with urlopen(req, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))

def title_match(kind, title):
    patterns = {
        "ORDER_CONTRACT":r"重大.{0,8}合同|合同.{0,8}重大|签署.{0,8}合同|签订.{0,8}合同",
        "BID_WIN":r"中标|预中标|中标候选",
        "EARNINGS_FORECAST":r"业绩预告|业绩快报|业绩预增|业绩预减|业绩修正",
    }
    return bool(re.search(patterns[kind], title or ""))

def time_quality(ms):
    try:
        dt = datetime.fromtimestamp(int(ms)/1000, ZoneInfo("Asia/Shanghai"))
    except (TypeError, ValueError, OSError, OverflowError):
        return None, "MISSING"
    return dt.isoformat(), ("DATE_ONLY" if dt.strftime("%H:%M:%S") == "00:00:00" else "CLOCK_TIME_UNVERIFIED")

def era_bucket(year):
    if year <= 2016: return "2012-2016"
    if year <= 2020: return "2018-2020"
    return "2022-2026"

def collect_candidates():
    candidates, query_errors = [], []
    for start, end in WINDOWS:
        for column, plate in PROFILES:
            for kind, keyword in KEYWORDS:
                try:
                    data = query_page(column, plate, start, end, keyword)
                    rows = data.get("announcements") or []
                    for row in rows:
                        title = re.sub(r"\s+", " ", row.get("announcementTitle") or "").strip()
                        if not title_match(kind, title):
                            continue
                        path = row.get("adjunctUrl") or ""
                        if not path.lower().endswith(".pdf"):
                            continue
                        published, quality = time_quality(row.get("announcementTime"))
                        year = int(start[:4])
                        candidates.append({
                            "kind":kind, "keyword":keyword, "exchange":column,
                            "window_start":start, "window_end":end, "era":era_bucket(year),
                            "code":row.get("secCode"), "name":row.get("secName"),
                            "title":title, "announcement_id":row.get("announcementId"),
                            "published_shanghai":published, "time_quality":quality,
                            "pdf_path":path, "pdf_url":PDF_BASE + path.lstrip("/"),
                        })
                except (HTTPError, URLError, TimeoutError, ValueError, TypeError) as exc:
                    query_errors.append({"start":start,"exchange":column,"kind":kind,
                                         "error":f"{type(exc).__name__}: {exc}"})
                time.sleep(0.25)
    # One announcement may match multiple search terms; deduplicate by announcement ID.
    unique = {}
    for item in candidates:
        key = str(item.get("announcement_id") or (item["code"], item["pdf_path"]))
        unique.setdefault(key, item)
    return list(unique.values()), query_errors

def select_stratified(candidates):
    groups = {}
    for item in candidates:
        key = (item["kind"], item["era"], item["exchange"])
        groups.setdefault(key, []).append(item)
    selected = []
    for key in sorted(groups):
        rows = sorted(groups[key], key=lambda x: hashlib.sha256(
            str(x.get("announcement_id") or x["pdf_path"]).encode()).hexdigest())
        selected.extend(rows[:MAX_PER_STRATUM])
    return selected[:MAX_PDFS], {"/".join(k):len(v) for k,v in groups.items()}

def download_pdf(url):
    req = Request(url, headers={"User-Agent":"Mozilla/5.0 (compatible; MainWavePDFSample/1.0)",
                                "Referer":"https://www.cninfo.com.cn/"})
    with urlopen(req, timeout=TIMEOUT) as response:
        content_type = response.headers.get("Content-Type","")
        data = response.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds 12 MiB safety limit")
    if not data.startswith(b"%PDF"):
        raise ValueError(f"response is not a PDF (content-type={content_type})")
    return data

def snippets_for(text, pattern, radius=100, limit=4):
    out, seen = [], set()
    for match in re.finditer(pattern, text, re.I):
        start, end = max(0, match.start()-radius), min(len(text), match.end()+radius)
        snippet = re.sub(r"\s+", " ", text[start:end]).strip()
        if snippet not in seen:
            seen.add(snippet); out.append(snippet)
        if len(out) >= limit: break
    return out

def extract_fields(pages, kind):
    full = "\n".join(pages)
    fields = {}
    if kind == "ORDER_CONTRACT":
        patterns = {
            "contract_amount":r"(?:合同(?:总)?金额|合同价款|交易金额|中标金额)[^。；\n]{0,100}",
            "revenue_ratio":r"(?:营业收入|营业总收入)[^。；\n]{0,80}(?:%|百分之)",
            "customer_or_counterparty":r"(?:客户名称|合同相对方|买方|采购人|甲方)[：:为是 ]{0,12}[^，。；\n]{2,60}",
            "performance_term":r"(?:履约期限|交货期限|服务期限|项目周期)[^。；\n]{0,100}",
            "related_party":r"(?:关联交易|关联方|不存在关联关系)[^。；\n]{0,80}",
        }
    elif kind == "BID_WIN":
        patterns = {
            "bid_stage":r"(?:中标候选人公示|预中标|中标通知书|正式中标|中标结果|中标公示|收到中标通知)[^。；\n]{0,100}",
            "project_amount":r"(?:中标金额|项目金额|合同金额|投标报价)[^。；\n]{0,100}",
            "project_owner":r"(?:招标人|采购人|项目业主|建设单位)[：:为是 ]{0,12}[^，。；\n]{2,60}",
            "performance_term":r"(?:工期|交付期|履约期限|项目周期)[^。；\n]{0,80}",
        }
    else:
        patterns = {
            "profit_range":r"(?:归属于上市公司股东的净利润|净利润)[^。；\n]{0,120}",
            "year_on_year":r"(?:同比增长|同比下降|同比变动)[^。；\n]{0,80}",
            "profit_turnaround":r"(?:扭亏为盈|继续亏损|实现盈利|由盈转亏|由亏转盈)[^。；\n]{0,80}",
            "non_recurring":r"(?:非经常性损益|扣除非经常性损益)[^。；\n]{0,100}",
            "revision":r"(?:修正前|修正后|业绩预告修正|更正后)[^。；\n]{0,100}",
        }
    for name, pattern in patterns.items():
        matches = []
        for page_no, page in enumerate(pages, 1):
            for snippet in snippets_for(page, pattern, limit=2):
                matches.append({"page":page_no,"evidence":snippet})
        fields[name] = {
            "status":"FOUND" if matches else "NOT_FOUND_IN_EXTRACTED_TEXT",
            "confidence":"LOW_RULE_BASED",
            "evidence":matches[:4],
        }
    return fields

def main():
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise SystemExit("pypdf missing; workflow must install requirements") from exc
    candidates, query_errors = collect_candidates()
    selected, strata = select_stratified(candidates)
    results = []
    for index, item in enumerate(selected, 1):
        result = dict(item)
        try:
            raw = download_pdf(item["pdf_url"])
            import io
            reader = PdfReader(io.BytesIO(raw), strict=False)
            pages = [(page.extract_text() or "") for page in reader.pages]
            readable = sum(bool(x.strip()) for x in pages)
            result.update({
                "download_status":"OK","pdf_bytes":len(raw),
                "pdf_pages":len(pages),"readable_pages":readable,
                "pdf_readability":"TEXT_READABLE" if readable else "NO_EXTRACTABLE_TEXT",
                "fields":extract_fields(pages,item["kind"]) if readable else {},
            })
        except Exception as exc:
            result.update({"download_status":"FAILED_OR_UNREADABLE",
                           "error":f"{type(exc).__name__}: {exc}"})
        results.append(result)
        print(f"[{index}/{len(selected)}] {item['kind']} {item['code']} {result.get('download_status')}", flush=True)
        time.sleep(0.3)
    readable = [x for x in results if x.get("pdf_readability") == "TEXT_READABLE"]
    field_stats = {}
    for kind, _ in KEYWORDS:
        subset = [x for x in readable if x["kind"] == kind]
        names = sorted({f for x in subset for f in x.get("fields",{})})
        field_stats[kind] = {
            "sampled":sum(x["kind"] == kind for x in results),
            "text_readable":len(subset),
            "fields":{name:{
                "found":sum(x.get("fields",{}).get(name,{}).get("status")=="FOUND" for x in subset),
                "coverage_denominator":len(subset),
                "coverage":"descriptive_only_not_accuracy",
            } for name in names},
        }
    report = {
        "status":"BOUNDED_CNINFO_PDF_SAMPLE_EXPLORATORY",
        "sampling":{"windows":WINDOWS,"first_page_only_per_keyword_query":True,
                    "max_per_stratum":MAX_PER_STRATUM,"max_pdfs":MAX_PDFS,
                    "strata_candidate_counts":strata,"unique_candidates":len(candidates)},
        "query_errors":query_errors,
        "summary":{"selected":len(results),"downloaded":sum(x.get("download_status")=="OK" for x in results),
                   "text_readable":len(readable),
                   "no_extractable_text":sum(x.get("pdf_readability")=="NO_EXTRACTABLE_TEXT" for x in results),
                   "failed_or_unreadable":sum(x.get("download_status")=="FAILED_OR_UNREADABLE" for x in results),
                   "clock_time_unverified":sum(x.get("time_quality")=="CLOCK_TIME_UNVERIFIED" for x in results),
                   "date_only":sum(x.get("time_quality")=="DATE_ONLY" for x in results)},
        "field_coverage":field_stats,
        "results":results,
        "limitations":["Search is limited to specified short historical windows and first result pages.",
                       "Rule-based snippets are evidence locators, not verified semantic extraction.",
                       "Coverage is not accuracy; no claim of catalyst materiality or causality.",
                       "DATE_ONLY and CLOCK_TIME_UNVERIFIED are preserved; no inferred intraday ordering."],
    }
    Path("output").mkdir(exist_ok=True)
    Path("output/CNINFO-PDF-SAMPLE-AUDIT.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report["summary"],ensure_ascii=False),flush=True)

if __name__ == "__main__":
    main()
