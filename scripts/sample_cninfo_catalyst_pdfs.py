#!/usr/bin/env python3
"""Bounded, paginated CNINFO PDF sample with explicit category-coverage gates.

Metadata collection mirrors the independently tested CNINFO pagination probe.
This is exploratory evidence extraction, never a trading signal.
"""
from __future__ import annotations
import hashlib, html, json, math, re, time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

ENDPOINT = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
PDF_BASE = "https://static.cninfo.com.cn/"
PAGE_SIZE = 30
MAX_PAGES = 32
WINDOWS = [
    ("2012-07-01","2012-07-07"), ("2014-09-22","2014-09-24"),
    ("2016-06-01","2016-06-07"), ("2018-10-08","2018-10-14"),
    ("2020-03-02","2020-03-08"), ("2022-08-01","2022-08-07"),
    ("2024-04-08","2024-04-14"), ("2026-06-01","2026-06-07"),
]
PROFILES = [("szse","sz"), ("sse","sh")]
KEYWORDS = [("ORDER_CONTRACT","重大合同"), ("BID_WIN","中标"),
            ("EARNINGS_FORECAST","业绩预告")]
MAX_PER_STRATUM = 2
MAX_PDFS = 36
MAX_PDF_BYTES = 12 * 1024 * 1024
TIMEOUT = 30

def payload(column, plate, start, end, keyword, page_num=1):
    return {
        "pageNum":str(page_num), "pageSize":str(PAGE_SIZE), "column":column,
        "tabName":"fulltext", "plate":plate, "stock":"", "searchkey":keyword,
        "secid":"", "category":"", "trade":"",
        "seDate":f"{start}~{end}", "sortName":"", "sortType":"",
        "isHLtitle":"true",
    }

def query_page(column, plate, start, end, keyword, page_num=1):
    req = Request(ENDPOINT, data=urlencode(payload(
        column, plate, start, end, keyword, page_num)).encode(), headers={
        "User-Agent":"Mozilla/5.0 (compatible; MainWavePDFSample/2.0)",
        "Accept":"application/json, text/plain, */*",
        "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
        "Referer":"https://www.cninfo.com.cn/", "Origin":"https://www.cninfo.com.cn",
    })
    with urlopen(req, timeout=TIMEOUT) as response:
        return response.status, json.loads(response.read().decode("utf-8"))

def pagination_plan(data, max_pages=MAX_PAGES):
    raw_total = data.get("totalAnnouncement")
    if raw_total in (None, ""): raw_total = data.get("totalRecordNum")
    if raw_total in (None, ""): raw_total = data.get("total", 0)
    total = int(raw_total or 0)
    raw_pages = data.get("totalpages")
    if raw_pages in (None, ""): raw_pages = data.get("totalPages")
    server_pages = int(raw_pages) if raw_pages not in (None, "") else (math.ceil(total/PAGE_SIZE) if total else 1)
    expected_pages = max(1, server_pages, math.ceil(total/PAGE_SIZE) if total else 1)
    return total, server_pages, expected_pages, min(expected_pages, max_pages), expected_pages <= max_pages

def clean_title(value):
    value = html.unescape(re.sub(r"</?em>", "", value or "", flags=re.I))
    return re.sub(r"\s+", " ", value).strip()

def title_match(kind, title):
    title = clean_title(title)
    # Exclude legal/review materials that mention a catalyst but are not issuer
    # business-event disclosures. Keep this conservative and auditable.
    exclusions = {
        "ORDER_CONTRACT": r"律师事务所|法律意见书|独立董事意见|保荐机构|核查意见|专项法律意见|审计报告",
        "BID_WIN": r"律师事务所|法律意见书|独立董事意见|保荐机构|核查意见|招标代理机构.*说明",
        "EARNINGS_FORECAST": r"业绩说明会|投资者说明会|说明会预告|业绩交流会",
    }
    if re.search(exclusions[kind], title):
        return False
    patterns = {
        "ORDER_CONTRACT":r"重大.{0,8}合同|合同.{0,8}重大|签署.{0,8}合同|签订.{0,8}合同",
        "BID_WIN":r"中标|预中标|中标候选",
        "EARNINGS_FORECAST":r"业绩预告|业绩快报|业绩预增|业绩预减|业绩修正",
    }
    return bool(re.search(patterns[kind], title))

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

def normalize_row(row, kind, column, start, end, keyword):
    title = clean_title(row.get("announcementTitle") or row.get("title") or "")
    path = row.get("adjunctUrl") or ""
    published, quality = time_quality(row.get("announcementTime"))
    return {
        "kind":kind, "keyword":keyword, "exchange":column,
        "window_start":start, "window_end":end, "era":era_bucket(int(start[:4])),
        "code":row.get("secCode"), "name":row.get("secName"), "title":title,
        "announcement_id":row.get("announcementId"),
        "published_shanghai":published, "time_quality":quality,
        "pdf_path":path, "pdf_url":PDF_BASE + path.lstrip("/") if path else "",
        "title_match":title_match(kind,title),
    }

def collect_candidates():
    candidates, query_errors, query_audit = [], [], []
    for start, end in WINDOWS:
        for column, plate in PROFILES:
            for kind, keyword in KEYWORDS:
                audit = {"start":start,"end":end,"exchange":column,"kind":kind,
                         "keyword":keyword,"pages_fetched":0,"records_fetched":0,
                         "title_matches":0,"pdf_paths_valid":0,"pagination_complete":False}
                records = []
                try:
                    status, first = query_page(column,plate,start,end,keyword,1)
                    if status != 200: raise RuntimeError(f"HTTP {status}")
                    total, server_pages, expected_pages, planned_pages, uncapped = pagination_plan(first)
                    rows = first.get("announcements") or []
                    if not isinstance(rows,list): raise ValueError("page 1 announcements is not a list")
                    records.extend(rows); audit["pages_fetched"] = 1
                    page_error = None
                    for page in range(2, planned_pages+1):
                        time.sleep(0.25)
                        try:
                            page_status, page_data = query_page(column,plate,start,end,keyword,page)
                            if page_status != 200: raise RuntimeError(f"HTTP {page_status}")
                            page_rows = page_data.get("announcements") or []
                            if not isinstance(page_rows,list): raise ValueError("announcements is not a list")
                            records.extend(page_rows); audit["pages_fetched"] += 1
                        except (HTTPError,URLError,TimeoutError,ValueError,TypeError,RuntimeError) as exc:
                            page_error = f"page {page}: {type(exc).__name__}: {exc}"
                            break
                    audit.update({"http_status":status,"total_hits":total,
                        "server_reported_pages":server_pages,"expected_pages":expected_pages,
                        "planned_pages":planned_pages,"page_cap_applied":not uncapped,
                        "records_fetched":len(records),"page_error":page_error,
                        "pagination_complete":bool(uncapped and page_error is None
                            and audit["pages_fetched"] == expected_pages and len(records) >= total)})
                    normalized = [normalize_row(r,kind,column,start,end,keyword) for r in records]
                    matches = [r for r in normalized if r["title_match"]]
                    valid = [r for r in matches if r["pdf_path"].lower().endswith(".pdf")]
                    audit.update({"title_matches":len(matches),"pdf_paths_valid":len(valid),
                        "sample_titles":[r["title"] for r in matches[:3]]})
                    candidates.extend(valid)
                    if page_error:
                        query_errors.append({"start":start,"exchange":column,"kind":kind,"error":page_error})
                except (HTTPError,URLError,TimeoutError,ValueError,TypeError,RuntimeError) as exc:
                    audit.update({"error":f"{type(exc).__name__}: {exc}"})
                    query_errors.append({"start":start,"exchange":column,"kind":kind,"error":audit["error"]})
                query_audit.append(audit)
                print(f"{start} {column} {kind}: {audit['records_fetched']}/{audit.get('total_hits',0)} rows; {audit['title_matches']} title hits; pages {audit['pages_fetched']}/{audit.get('expected_pages',0)}",flush=True)
                time.sleep(0.35)
    unique = {}
    for item in candidates:
        key = str(item.get("announcement_id") or (item["code"],item["pdf_path"]))
        unique.setdefault(key,item)
    return list(unique.values()), query_errors, query_audit

def category_coverage_gate(candidates, query_audit):
    result = {}
    for kind, _ in KEYWORDS:
        rows = [x for x in candidates if x["kind"] == kind]
        audits = [x for x in query_audit if x["kind"] == kind]
        nonempty = [x for x in audits if x.get("total_hits",0) > 0]
        incomplete = [x for x in nonempty if not x.get("pagination_complete")]
        result[kind] = {
            "unique_pdf_candidates":len(rows),
            "queries":len(audits),
            "nonempty_queries":len(nonempty),
            "complete_nonempty_queries":sum(bool(x.get("pagination_complete")) for x in nonempty),
            "incomplete_nonempty_queries":len(incomplete),
            "status":"PASS" if rows and nonempty and not incomplete else "BLOCKED",
        }
    return result

def select_stratified(candidates):
    groups = {}
    for item in candidates:
        groups.setdefault((item["kind"],item["era"],item["exchange"]),[]).append(item)
    selected = []
    for key in sorted(groups):
        rows = sorted(groups[key],key=lambda x:hashlib.sha256(
            str(x.get("announcement_id") or x["pdf_path"]).encode()).hexdigest())
        selected.extend(rows[:MAX_PER_STRATUM])
    return selected[:MAX_PDFS], {"/".join(k):len(v) for k,v in groups.items()}

def download_pdf(url):
    req = Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; MainWavePDFSample/2.0)",
                               "Referer":"https://www.cninfo.com.cn/"})
    with urlopen(req,timeout=TIMEOUT) as response:
        content_type = response.headers.get("Content-Type","")
        data = response.read(MAX_PDF_BYTES+1)
    if len(data)>MAX_PDF_BYTES: raise ValueError("PDF exceeds 12 MiB safety limit")
    if not data.startswith(b"%PDF"): raise ValueError(f"response is not a PDF (content-type={content_type})")
    return data

def snippets_for(text, pattern, radius=100, limit=4):
    out, seen = [], set()
    for match in re.finditer(pattern,text,re.I):
        start,end=max(0,match.start()-radius),min(len(text),match.end()+radius)
        snippet=re.sub(r"\s+"," ",text[start:end]).strip()
        if snippet not in seen: seen.add(snippet); out.append(snippet)
        if len(out)>=limit: break
    return out

def semantic_stage_candidate(text, kind):
    """Conservative low-confidence stage candidate; explicit negation blocks execution labels."""
    def evidence(label, match, trigger=None):
        a,b=max(0,match.start()-70),min(len(text),match.end()+100)
        return {"label":label,"confidence":"LOW_RULE_BASED_NOT_GOLD",
                "trigger":trigger or match.group(0),
                "evidence":re.sub(r"\s+"," ",text[a:b]).strip()}

    def affirmative_contract_match(pattern):
        # Reject local negation such as “尚未签署正式合同” and “合同尚未签订”.
        negative = re.compile(r"尚未|未能|未曾|并未|没有|尚无|未签", re.I)
        for match in re.finditer(pattern, text, re.I):
            left=text[max(0,match.start()-18):match.start()]
            right=text[match.end():min(len(text),match.end()+18)]
            if negative.search(left) or negative.search(match.group(0)) or re.search(r"^(?:.{0,8})(?:尚未|未能|未曾|并未|没有|尚无)",right):
                continue
            return match
        return None

    if kind == "BID_WIN":
        failed=re.search(r"未中标|流标|撤销中标|终止中标|放弃中标",text,re.I)
        if failed: return evidence("FAILED_OR_WITHDRAWN",failed)
        # Explicitly received award notice outranks later wording that a contract is not yet signed.
        not_received=re.search(r"(?:尚未|尚未能|未能|尚未收到|未收到|未获得|未取得|尚不能获得|能否获得).{0,24}(?:中标通知书|中标结果)",text,re.I)
        # Merely mentioning a notice is not proof it was received; require an affirmative receipt verb.
        received=re.search(r"(?:收到|已收到|正式收到).{0,20}(?:中标通知书|《中标通知书》)",text,re.I)
        if received and not not_received:
            return evidence("FORMAL_AWARD_NOTICE",received)
        pre=re.search(r"预中标|中标候选人|第一中标候选人|候选人公示|尚未收到中标通知书",text,re.I)
        if pre: return evidence("PREQUALIFIED_CANDIDATE",pre)
        # Only affirmative completion wording qualifies. Bare future/planned wording
        # such as “后续签署项目合同” must never be promoted to an executed contract.
        signed=affirmative_contract_match(r"(?:已|已经).{0,12}(?:签署|签订|签约|订立).{0,30}合同|(?:签署了|签订了|完成签署|完成签订).{0,30}合同")
        if signed: return evidence("CONTRACT_SIGNED_AFTER_AWARD",signed)
        any_bid=re.search(r"中标",text,re.I)
        if any_bid: return evidence("UNCERTAIN",any_bid)
    elif kind == "ORDER_CONTRACT":
        # Do not treat boilerplate rights/remedies (e.g. “有权解除合同”) as an actual event.
        change=re.search(r"(?:公司|本公司|双方|甲乙双方|交易双方).{0,20}(?:决定|已|协商一致|同意).{0,8}(?:解除|终止|变更).{0,8}合同|合同.{0,8}(?:已解除|已终止|已变更)",text,re.I)
        if change: return evidence("CONTRACT_CHANGE_OR_TERMINATION",change)
        progress=re.search(r"合同履行进展|履行进展|累计收款|阶段验收|交付进展",text,re.I)
        if progress: return evidence("CONTRACT_PROGRESS",progress)
        framework=re.search(r"框架协议|框架合同|框架招标|意向协议",text,re.I)
        if framework: return evidence("FRAMEWORK_ONLY",framework)
        bid=re.search(r"预中标|中标候选人|中标通知书|中标公告",text,re.I)
        if bid: return evidence("BID_RELATED_NOT_CONTRACT",bid)
        # Only affirmative completion wording qualifies. Bare future/planned wording
        # such as “后续签署项目合同” must never be promoted to an executed contract.
        signed=affirmative_contract_match(r"(?:已|已经).{0,12}(?:签署|签订|签约|订立).{0,30}合同|(?:签署了|签订了|完成签署|完成签订).{0,30}合同")
        if signed: return evidence("MATERIAL_CONTRACT_SIGNED",signed)
    elif kind == "EARNINGS_FORECAST":
        # Classify by the document's opening/title area, not references buried
        # in a forecast explaining when audited/formal figures will be disclosed.
        front=text[:1000]
        for label,pattern in [
            ("FORECAST_REVISION",r"业绩预告.{0,12}(?:修正|更正)|(?:修正|更正).{0,12}业绩预告"),
            ("EARNINGS_FLASH",r"业绩快报"),
            ("FIRST_FORECAST",r"业绩预告|业绩预增|业绩预减"),
            ("FORMAL_REPORT",r"(?:20\d{2}年)?(?:年度报告|半年度报告|第一季度报告|第二季度报告|第三季度报告|第四季度报告|季度报告)")]:
            match=re.search(pattern,front,re.I)
            if match: return evidence(label,match)
    else:
        raise ValueError(f"Unsupported catalyst kind: {kind}")
    return {"label":"UNCERTAIN","confidence":"LOW_RULE_BASED_NOT_GOLD",
            "trigger":None,"evidence":""}

def extract_fields(pages, kind):
    """Extract low-confidence, page-linked evidence; never convert snippets into gold labels."""
    patterns = {
      "ORDER_CONTRACT":{
        "contract_amount":r"(?:合同(?:总)?金额|合同价款|交易金额|中标金额)[^。；]{0,100}",
        "revenue_ratio":r"(?:营业收入|营业总收入)[^。；]{0,80}(?:%|百分之)",
        "customer_or_counterparty":r"(?:客户名称|合同相对方|买方|采购人|甲方)[：:为是 ]{0,12}[^，。；]{2,60}",
        "performance_term":r"(?:履约期限|合同履行期限|合同履行期|交货期限|交货时间|供货期|服务期限|项目周期|工期)[^。；]{0,100}",
        "related_party":r"(?:关联交易|关联方|不存在关联关系)[^。；]{0,80}"},
      "BID_WIN":{
        "bid_stage":r"(?:中标候选人公示|预中标|中标通知书|正式中标|中标结果|中标公示|收到中标通知)[^。；]{0,100}",
        "project_amount":r"(?:中标金额|项目金额|合同金额|投标报价)[^。；]{0,100}",
        "project_owner":r"(?:招标人|采购人|项目业主|建设单位)[：:为是 ]{0,12}[^，。；]{2,60}",
        "performance_term":r"(?:工期|交付期|履约期限|合同履行期限|合同履行期|交货期限|交货时间|供货期|项目周期)[^。；]{0,80}"},
      "EARNINGS_FORECAST":{
        "profit_range":r"(?:归属于上市公司股东的净利润|净利润)[^。；]{0,120}",
        "forecast_net_profit":r"(?:归属于上市公司股东的净利润|归属于母公司所有者的净利润|归属于母公司股东的净利润|归母净利润)[^。；]{0,180}",
        "forecast_deducted_profit":r"(?:(?:归属于上市公司股东的)?扣除非经常性损益(?:后的|的)?净利润|扣非(?:归母)?净利润)[^。；]{0,160}",
        "year_on_year":r"(?:同比增长|同比下降|同比变动|同比增加|同比减少)[^。；]{0,80}",
        "forecast_yoy_context":r"(?:同比(?:增长|下降|变动|增加|减少)|(?:与|较)上年同期相比|比上年同期(?:增长|下降|增加|减少|上升)?)[^。；]{0,120}",
        "profit_turnaround":r"(?:扭亏为盈|继续亏损|实现盈利|由盈转亏|由亏转盈)[^。；]{0,80}",
        "non_recurring":r"(?:非经常性损益|扣除非经常性损益)[^。；]{0,100}",
        "forecast_reason":r"(?:业绩变动原因|业绩预告原因|主要原因|变动原因)[^。；]{0,160}",
        "forecast_audit_status":r"(?:未经审计|未经注册会计师(?:预)?审计|未经会计师事务所(?:预)?审计|已经审计|已审计)[^。；]{0,80}",
        "revision":r"(?:修正前|修正后|业绩预告修正|更正后)[^。；]{0,100}"}}
    fields = {}
    for name,pattern in patterns[kind].items():
        matches=[]
        for page_no,page in enumerate(pages,1):
            # PDF extractors often insert line breaks inside tables and labels.
            normalized = re.sub(r"\s+", " ", page).strip()
            if kind == "EARNINGS_FORECAST" and name == "forecast_reason":
                header = r"(?:业绩变动主要原因说明|业绩变动主要原因|业绩变动原因说明|业绩变动原因|业绩预告原因|业绩变化的主要原因|本期业绩变化的主要原因|业绩预亏的主要原因|业绩预告更正的主要原因)"
                for hit in re.finditer(header, normalized, re.I):
                    tail = normalized[hit.start():min(len(normalized), hit.start()+280)]
                    stop = re.search(r"(?:四、其他说明|五、|四、|（四）|\(四\)|四\.)", tail[hit.end()-hit.start():])
                    if stop:
                        tail = tail[:hit.end()-hit.start()+stop.start()]
                    snippet = re.sub(r"\s+", " ", tail).strip()
                    if snippet:
                        matches.append({"page":page_no,"evidence":snippet})
                    if len(matches)>=2: break
            else:
                for snippet in snippets_for(normalized,pattern,limit=2):
                    if kind == "EARNINGS_FORECAST" and name == "forecast_deducted_profit":
                        # A statement that the metric was not disclosed is not a value-bearing field hit.
                        if re.search(r"(?:未|尚未|暂无|未单独)(?:披露|提供|列示|说明)[^。；]{0,30}(?:扣非|扣除非经常性损益)", snippet):
                            continue
                    matches.append({"page":page_no,"evidence":snippet})
        fields[name]={"status":"FOUND" if matches else "NOT_FOUND_IN_EXTRACTED_TEXT",
                      "confidence":"LOW_RULE_BASED","evidence":matches[:4]}
    fields["semantic_stage_candidate"] = semantic_stage_candidate("\n".join(pages), kind)
    return fields

def main():
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise SystemExit("pypdf missing; workflow must install requirements") from exc
    candidates,query_errors,query_audit=collect_candidates()
    category_gate=category_coverage_gate(candidates,query_audit)
    gate_pass=all(x["status"]=="PASS" for x in category_gate.values())
    selected,strata=select_stratified(candidates) if gate_pass else ([],{})
    results=[]
    if gate_pass:
        for index,item in enumerate(selected,1):
            result=dict(item)
            try:
                import io
                raw=download_pdf(item["pdf_url"]); reader=PdfReader(io.BytesIO(raw),strict=False)
                pages=[page.extract_text() or "" for page in reader.pages]
                readable=sum(bool(x.strip()) for x in pages)
                result.update({"download_status":"OK","pdf_bytes":len(raw),"pdf_pages":len(pages),
                    "readable_pages":readable,
                    "pdf_readability":"TEXT_READABLE" if readable else "NO_EXTRACTABLE_TEXT",
                    "fields":extract_fields(pages,item["kind"]) if readable else {}})
            except Exception as exc:
                result.update({"download_status":"FAILED_OR_UNREADABLE","error":f"{type(exc).__name__}: {exc}"})
            results.append(result)
            print(f"[{index}/{len(selected)}] {item['kind']} {item['code']} {result.get('download_status')}",flush=True)
            time.sleep(0.3)
    readable=[x for x in results if x.get("pdf_readability")=="TEXT_READABLE"]
    field_stats={}
    for kind,_ in KEYWORDS:
        subset=[x for x in readable if x["kind"]==kind]
        names=sorted({f for x in subset for f in x.get("fields",{})})
        semantic_labels={}
        for x in subset:
            label=x.get("fields",{}).get("semantic_stage_candidate",{}).get("label","MISSING")
            semantic_labels[label]=semantic_labels.get(label,0)+1
        field_stats[kind]={"sampled":sum(x["kind"]==kind for x in results),"text_readable":len(subset),
            "fields":{name:{"found":(
                sum(x.get("fields",{}).get(name,{}).get("status")=="FOUND" for x in subset)
                if name!="semantic_stage_candidate" else
                sum(x.get("fields",{}).get(name,{}).get("label") not in (None,"UNCERTAIN","MISSING") for x in subset)),
                "coverage_denominator":len(subset),"coverage":"descriptive_only_not_accuracy"} for name in names},
            "semantic_stage_candidate_label_counts":semantic_labels}
    report={
      "status":"BOUNDED_CNINFO_PDF_SAMPLE_EXPLORATORY" if gate_pass else "BLOCKED_CATEGORY_COVERAGE_OR_PAGINATION",
      "sampling":{"windows":WINDOWS,"page_size":PAGE_SIZE,"max_pages_per_query":MAX_PAGES,
        "max_per_stratum":MAX_PER_STRATUM,"max_pdfs":MAX_PDFS,
        "strata_candidate_counts":strata,"unique_candidates":len(candidates),
        "category_coverage_gate":category_gate,"query_audit":query_audit},
      "query_errors":query_errors,
      "summary":{"selected":len(results),"downloaded":sum(x.get("download_status")=="OK" for x in results),
        "text_readable":len(readable),"no_extractable_text":sum(x.get("pdf_readability")=="NO_EXTRACTABLE_TEXT" for x in results),
        "failed_or_unreadable":sum(x.get("download_status")=="FAILED_OR_UNREADABLE" for x in results)},
      "field_coverage":field_stats,"results":results,
      "limitations":["Metadata queries are bounded to listed historical windows, not a complete historical census.",
        "Any category with no candidate or incomplete nonempty pagination blocks PDF sampling.",
        "Rule-based snippets are evidence locators, not verified semantic extraction.",
        "Coverage is not accuracy; no claim of catalyst materiality, causality, or profitability.",
        "DATE_ONLY and CLOCK_TIME_UNVERIFIED are preserved; no inferred intraday ordering."]}
    Path("output").mkdir(exist_ok=True)
    Path("output/CNINFO-PDF-SAMPLE-AUDIT.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report["summary"],ensure_ascii=False),flush=True)
    if not gate_pass: raise SystemExit("BLOCKED: category coverage/pagination gate failed; see audit artifact")

if __name__=="__main__": main()
