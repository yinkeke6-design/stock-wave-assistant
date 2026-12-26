#!/usr/bin/env python3
"""Download official CNINFO delisting/IPO notices and extract explicit effective dates."""
from __future__ import annotations
import argparse, hashlib, json, re
from io import BytesIO
from pathlib import Path
import requests
from pypdf import PdfReader

DATE = r"(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?"
OUT_PATTERNS = (
    re.compile(r"(?:终止上市日期|摘牌日期|终止上市日)\s*[：:为是]?\s*" + DATE),
    re.compile(r"(?:自|从|将于)\s*" + DATE + r".{0,60}(?:终止上市|摘牌)"),
    # BSE transfer-out notices use the precise wording "同意公司于 YYYY年M月D日在北交所终止上市".
    # The received/announcement date appears nearby but is not the effective delisting date.
    re.compile(r"(?:同意)?公司于\s*" + DATE + r"\s*(?:起\s*)?(?:在北京证券交易所|在北交所).{0,16}(?:终止上市|摘牌)"),
    re.compile(r"(?:公司股票|本公司股票).{0,40}(?:终止上市|摘牌).{0,30}(?:日期|时间)\s*[：:为是]?\s*" + DATE),
)
IPO_PATTERNS = (
    re.compile(r"(?<!终止)(?:上市日期|上市交易日期|挂牌日期|开始交易日期|上市时间|证券上市时间)\s*[：:为是]?\s*" + DATE),
    re.compile(r"(?:将于|自|从|于)\s*" + DATE + r".{0,80}(?<!终止)(?:在北京证券交易所上市|上市交易|挂牌上市)"),
)

def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def date_text(match) -> str:
    y, m, d = map(int, match.groups())
    from datetime import date
    return date(y, m, d).isoformat()

def _compact_pdf_text(text: str) -> str:
    # PDF extractors often split a single Chinese word across visual line wraps
    # (for example "终止\\n上市"). Remove layout whitespace before semantic matching.
    return re.sub(r"\s+", "", text)


def _extract_dates(text: str, patterns: tuple[re.Pattern, ...], field: str, status: str) -> dict:
    text = _compact_pdf_text(text)
    matches=[]
    for pattern in patterns:
        for match in pattern.finditer(text):
            try: value=date_text(match)
            except ValueError: continue
            start,end=max(0,match.start()-100),min(len(text),match.end()+100)
            matches.append({"date":value,"evidence":text[start:end].replace("\n"," ")})
    unique=sorted({m["date"] for m in matches})
    if len(unique)==1:
        return {field:unique[0],field+"_verified":True,field+"_evidence":[m for m in matches if m["date"]==unique[0]]}
    return {field:None,field+"_verified":False,field+"_evidence":matches,field+"_status":"conflicting_dates" if len(unique)>1 else status}

def extract_out_date(text: str) -> dict:
    return _extract_dates(text,OUT_PATTERNS,"outDate","no_explicit_effective_date")

def extract_bse_transition_ipo_date(text: str) -> dict:
    # For issuers converted from the NEEQ to BSE at the exchange's founding,
    # official transfer-out notices say "同年11月15日...身份转换为北交所上市公司".
    # Resolve "同年" only from the nearest preceding explicit four-digit year.
    compact = _compact_pdf_text(text)
    transition = re.search(
        r"同年(\d{1,2})月(\d{1,2})日.{0,80}(?:北京证券交易所设立|身份转换为北交所上市公司)",
        compact,
    )
    if not transition:
        return {"ipoDate": None, "ipoDate_verified": False, "ipoDate_evidence": [],
                "ipoDate_status": "no_explicit_bse_conversion_date"}
    preceding_years = re.findall(r"(20\d{2})年", compact[:transition.start()])
    if not preceding_years:
        return {"ipoDate": None, "ipoDate_verified": False, "ipoDate_evidence": [],
                "ipoDate_status": "same_year_without_preceding_year"}
    from datetime import date
    year = int(preceding_years[-1])
    month, day = map(int, transition.groups())
    try:
        value = date(year, month, day).isoformat()
    except ValueError:
        return {"ipoDate": None, "ipoDate_verified": False, "ipoDate_evidence": [],
                "ipoDate_status": "invalid_bse_conversion_date"}
    return {
        "ipoDate": value,
        "ipoDate_verified": True,
        "ipoDate_evidence": [{
            "date": value,
            "evidence": compact[max(0, transition.start()-100):transition.end()+100],
            "basis": "explicit_same_year_bse_issuer_conversion_notice",
        }],
        "ipoDate_status": "verified_bse_exchange_conversion_date",
    }


def extract_ipo_date(text: str) -> dict:
    transition = extract_bse_transition_ipo_date(text)
    if transition.get("ipoDate_verified") is True:
        return transition
    return _extract_dates(text,IPO_PATTERNS,"ipoDate","no_explicit_first_listing_date")

def download_pdf(url: str, timeout: int = 30) -> bytes:
    response=requests.get(url,headers={"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/"},timeout=timeout)
    response.raise_for_status()
    raw=response.content
    if not raw.startswith(b"%PDF"):
        raise ValueError(f"CNINFO document is not a PDF: content_type={response.headers.get('Content-Type')!r}, bytes={len(raw)}")
    return raw

def _read_pdf(raw: bytes) -> tuple[str,int]:
    reader=PdfReader(BytesIO(raw))
    return "\n".join(page.extract_text() or "" for page in reader.pages),len(reader.pages)

def enrich(input_jsonl: Path, output: Path, downloader=download_pdf, ipo_input_jsonl: Path | None=None) -> dict:
    output.mkdir(parents=True,exist_ok=True)
    pdf_dir=output/"raw-pdfs";pdf_dir.mkdir(parents=True,exist_ok=True)
    errors=[];hashes=[];ipo_by_code={}
    if ipo_input_jsonl and ipo_input_jsonl.exists():
        for line_no,line in enumerate(ipo_input_jsonl.read_text(encoding="utf-8").splitlines(),1):
            if not line.strip():continue
            row=json.loads(line);code=str(row.get("code") or "")
            try:
                raw=downloader(str(row["document_url"]))
                text,pages=_read_pdf(raw)
                parsed=extract_ipo_date(text)
                item={**parsed,"source_ipo_pdf_sha256":sha256(raw),"source_ipo_pdf_pages":pages,"source_ipo_document_url":row.get("document_url")}
                ipo_by_code.setdefault(code,[]).append(item)
                pdf_path=pdf_dir/f"{code}-{row.get('announcement_id','ipo')}-ipo.pdf"
                pdf_path.write_bytes(raw)
                hashes.append({"code":code,"kind":"ipo","sha256":sha256(raw),"path":str(pdf_path.relative_to(output))})
            except Exception as exc:
                errors.append({"kind":"ipo","line":line_no,"code":code,"error":f"{type(exc).__name__}: {exc}"})
    enriched=[]
    for line_no,line in enumerate(input_jsonl.read_text(encoding="utf-8").splitlines(),1):
        if not line.strip():continue
        row=json.loads(line);code=str(row.get("code") or "")
        title=str(row.get("announcement_title") or "")
        risk_notice=any(term in title for term in ("风险提示","可能被","可能因","风险警示","风险公告"))
        final_notice=any(term in title for term in ("终止上市","终止挂牌","摘牌","退市公告","退市决定")) and not risk_notice
        if not final_notice:
            enriched.append({
                **row,"outDate":None,"outDate_verified":False,
                "outDate_status":"risk_warning_or_nonfinal_notice",
                "ipoDate":None,"ipoDate_verified":False,
                "ipoDate_status":"not_required_for_nonfinal_notice",
            })
            continue
        try:
            raw=downloader(str(row["document_url"]))
            text,pages=_read_pdf(raw)
            parsed=extract_out_date(text)
            pdf_path=pdf_dir/f"{code}-{row.get('announcement_id','doc')}-delist.pdf"
            pdf_path.write_bytes(raw)
            matches=ipo_by_code.get(code,[])
            ipo_dates=sorted({m["ipoDate"] for m in matches if m.get("ipoDate_verified")})
            if len(ipo_dates)==1:
                ipo_fields={"ipoDate":ipo_dates[0],"ipoDate_verified":True,"ipoDate_evidence":[m for m in matches if m.get("ipoDate")==ipo_dates[0]]}
            elif not ipo_dates:
                # Some transfer-out notices also preserve the issuer's explicit
                # BSE founding-day conversion date. Use that first-party evidence
                # rather than leaving a valid BSE admission date UNKNOWN.
                transition_ipo=extract_bse_transition_ipo_date(text)
                if transition_ipo.get("ipoDate_verified") is True:
                    ipo_fields={
                        **transition_ipo,
                        "ipoDate_evidence":transition_ipo.get("ipoDate_evidence",[]),
                        "source_ipo_pdf_sha256":sha256(raw),
                        "source_ipo_pdf_pages":pages,
                        "source_ipo_document_url":row.get("document_url"),
                        "ipo_date_evidence_kind":"bse_transition_date_in_official_delisting_notice",
                    }
                else:
                    ipo_fields={"ipoDate":None,"ipoDate_verified":False,"ipoDate_evidence":matches,"ipoDate_status":"no_explicit_first_listing_date"}
            else:
                ipo_fields={"ipoDate":None,"ipoDate_verified":False,"ipoDate_evidence":matches,"ipoDate_status":"conflicting_dates"}
            enriched.append({
                **row,**parsed,**ipo_fields,
                "source_pdf_sha256":sha256(raw),"source_pdf_bytes":len(raw),"source_pdf_pages":pages,
                "source_pdf_text_chars":len(text),"source_pdf_path":str(pdf_path.relative_to(output)),
                "source_pdf_extraction":"pypdf",
            })
            hashes.append({"code":code,"kind":"delisting","sha256":sha256(raw),"path":str(pdf_path.relative_to(output))})
        except Exception as exc:
            errors.append({"kind":"delisting","line":line_no,"code":code,"error":f"{type(exc).__name__}: {exc}"})
            enriched.append({**row,"outDate":None,"outDate_verified":False,"outDate_status":"pdf_fetch_or_extract_failed","ipoDate":None,"ipoDate_verified":False})
    jsonl="".join(json.dumps(r,ensure_ascii=False,sort_keys=True)+"\n" for r in enriched).encode()
    (output/"bse_delisted_candidates_enriched.jsonl").write_bytes(jsonl)
    manifest={
        "schema":"longxing.bse-delisted-candidate-date-enrichment.v2",
        "input_rows":len(enriched),
        "rows_with_verified_outDate":sum(r.get("outDate_verified") is True for r in enriched),
        "rows_with_verified_ipoDate":sum(r.get("ipoDate_verified") is True for r in enriched),
        "rows_without_verified_outDate":sum(r.get("outDate_verified") is not True for r in enriched),
        "rows_without_verified_ipoDate":sum(r.get("ipoDate_verified") is not True for r in enriched),
        "ipo_anchor_input":str(ipo_input_jsonl) if ipo_input_jsonl else None,
        "errors":errors,"source_pdf_hashes":hashes,
        "output_jsonl":{"path":"bse_delisted_candidates_enriched.jsonl","rows":len(enriched),"sha256":sha256(jsonl)},
        "limitation":"Only explicit effective/first-listing date wording in official CNINFO PDF text is promoted; announcement publication dates are never substituted.",
    }
    (output/"bse_delisted_candidate_date_enrichment_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",required=True)
    parser.add_argument("--ipo-input")
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    report=enrich(Path(args.input),Path(args.output),ipo_input_jsonl=Path(args.ipo_input) if args.ipo_input else None)
    return 0 if not report["errors"] else 1

if __name__=="__main__":
    raise SystemExit(main())
