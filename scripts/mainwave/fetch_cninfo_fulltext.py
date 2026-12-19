#!/usr/bin/env python3
"""Fetch a pinned set of CNINFO PDFs and extract auditable full text.

Only static.cninfo.com.cn URLs are accepted. This is an evidence collection
step: extracted text is not automatically classified as a verified catalyst.
"""
from __future__ import annotations
import argparse, hashlib, json, time
from pathlib import Path
from urllib.parse import urlparse
import fitz
import requests

CATALOG = [
 {"id":"CD-2017-03-02-MA-REVIEW","date":"2017-03-02","url":"https://static.cninfo.com.cn/finalpage/2017-03-02/1203122414.PDF","priority":"2017 wave 6 pre-anchor acquisition review"},
 {"id":"CD-2017-04-20-EARNOUT","date":"2017-04-20","url":"https://static.cninfo.com.cn/finalpage/2017-04-20/1203334784.PDF","priority":"2017 wave 6 pre-anchor target 2016 earnout"},
 {"id":"CD-2013-11-28-PLACEMENT","date":"2013-11-28","url":"https://static.cninfo.com.cn/finalpage/2013-11-28/63310296.PDF","priority":"2013-14 wave placement plan"},
 {"id":"CD-2013-11-28-FEASIBILITY","date":"2013-11-28","url":"https://static.cninfo.com.cn/finalpage/2013-11-28/63310289.PDF","priority":"2013-14 placement use-of-proceeds feasibility"},
 {"id":"CD-2019-01-31-LOSS","date":"2019-01-31","url":"https://static.cninfo.com.cn/finalpage/2019-01-31/1205815339.PDF","priority":"2019 wave earnings warning"},
 {"id":"CD-2020-01-23-PROFIT","date":"2020-01-23","url":"https://static.cninfo.com.cn/finalpage/2020-01-23/1207282076.PDF","priority":"2019-20 wave earnings forecast"},
 {"id":"CD-2024-03-05-SANDISK","date":"2024-03-05","url":"https://static.cninfo.com.cn/finalpage/2024-03-05/1219231093.PDF","priority":"2024 acquisition announcement"},
 {"id":"CD-2024-10-01-CLOSING","date":"2024-10-01","url":"https://static.cninfo.com.cn/finalpage/2024-10-01/1221329169.PDF","priority":"2024 acquisition closing"},
 {"id":"CD-2025-04-09-RESULTS","date":"2025-04-09","url":"https://static.cninfo.com.cn/finalpage/2025-04-09/1223031694.PDF","priority":"2025 wave earnings and Q1 operations"},
 {"id":"CD-2025-04-21-COOPERATION","date":"2025-04-21","url":"https://static.cninfo.com.cn/finalpage/2025-04-21/1223174776.PDF","priority":"2025 wave cooperation announcement"},
]

def fetch_pdf(url: str, timeout: int = 45) -> bytes:
    host = urlparse(url).hostname or ""
    if host != "static.cninfo.com.cn" or not url.lower().endswith(".pdf"):
        raise ValueError("URL_NOT_ALLOWLISTED")
    response = requests.get(url, headers={"User-Agent":"Mozilla/5.0 (compatible; research-audit/1.0)", "Referer":"https://www.cninfo.com.cn/"}, timeout=timeout)
    response.raise_for_status()
    data = response.content
    if not data.startswith(b"%PDF"):
        raise ValueError("RESPONSE_NOT_PDF")
    return data

def extract_pdf(data: bytes) -> dict:
    doc = fitz.open(stream=data, filetype="pdf")
    pages = []
    for index, page in enumerate(doc):
        pages.append({"page": index + 1, "text": page.get_text("text").strip()})
    return {"page_count":len(pages), "pages":pages, "text":"\n\n".join(f"[PAGE {p['page']}]\n{p['text']}" for p in pages)}

def collect(catalog=CATALOG, sleep_seconds=0.4):
    rows=[]
    for item in catalog:
        row={**item, "status":"PENDING"}
        try:
            data=fetch_pdf(item["url"])
            parsed=extract_pdf(data)
            row.update({"status":"FULLTEXT_EXTRACTED" if parsed["text"].strip() else "EMPTY_TEXT", "sha256":hashlib.sha256(data).hexdigest(), "pdf_bytes":len(data), **parsed})
        except Exception as exc:
            row.update({"status":"FETCH_OR_PARSE_FAILED","error":f"{type(exc).__name__}: {exc}"})
        rows.append(row)
        if sleep_seconds: time.sleep(sleep_seconds)
    return {"schema_version":"changdian-cninfo-fulltext-evidence-v1","research_only":True,"causal_claims_made":False,"documents":rows,"summary":{"total":len(rows),"extracted":sum(x["status"]=="FULLTEXT_EXTRACTED" for x in rows),"failed":sum(x["status"]=="FETCH_OR_PARSE_FAILED" for x in rows),"empty_text":sum(x["status"]=="EMPTY_TEXT" for x in rows)}}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",default="output/CHANGDIAN-CNINFO-FULLTEXT.json")
    args=parser.parse_args()
    result=collect()
    target=Path(args.output); target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result["summary"],ensure_ascii=False))
if __name__=="__main__": main()
