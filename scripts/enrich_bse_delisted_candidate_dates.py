#!/usr/bin/env python3
"""Download CNINFO issuer delisting notices and extract explicit effective dates."""
from __future__ import annotations
import argparse, hashlib, json, re
from io import BytesIO
from pathlib import Path
import requests
from pypdf import PdfReader

DATE = r"(20\\d{2})\\s*[年./-]\\s*(\\d{1,2})\\s*[月./-]\\s*(\\d{1,2})\\s*日?"
PATTERNS = (
    re.compile(r"(?:终止上市日期|摘牌日期|终止上市日)\\s*[：:为是]?\\s*" + DATE),
    re.compile(r"(?:自|从)\\s*" + DATE + r"\\s*(?:起|日起).{0,40}(?:终止上市|摘牌)"),
    re.compile(r"(?:公司股票|本公司股票).{0,40}(?:终止上市|摘牌).{0,30}(?:日期|时间)\\s*[：:为是]?\\s*" + DATE),
)

def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def date_text(match) -> str:
    y, m, d = map(int, match.groups())
    from datetime import date
    return date(y, m, d).isoformat()

def extract_out_date(text: str) -> dict:
    matches = []
    for pattern in PATTERNS:
        for match in pattern.finditer(text):
            try:
                value = date_text(match)
            except ValueError:
                continue
            start, end = max(0, match.start()-100), min(len(text), match.end()+100)
            matches.append({"date": value, "evidence": text[start:end].replace("\\n", " ")})
    unique = sorted({m["date"] for m in matches})
    if len(unique) == 1:
        return {"outDate": unique[0], "outDate_verified": True, "outDate_evidence": [m for m in matches if m["date"] == unique[0]]}
    return {
        "outDate": None, "outDate_verified": False,
        "outDate_evidence": matches,
        "outDate_status": "conflicting_dates" if len(unique) > 1 else "no_explicit_effective_date",
    }

def download_pdf(url: str, timeout: int = 30) -> bytes:
    response = requests.get(url, headers={"User-Agent":"Mozilla/5.0","Referer":"https://www.cninfo.com.cn/"}, timeout=timeout)
    response.raise_for_status()
    raw = response.content
    if not raw.startswith(b"%PDF"):
        raise ValueError(f"CNINFO document is not a PDF: content_type={response.headers.get('Content-Type')!r}, bytes={len(raw)}")
    return raw

def enrich(input_jsonl: Path, output: Path, downloader=download_pdf) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    pdf_dir = output / "raw-pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    enriched, errors = [], []
    for line_no, line in enumerate(input_jsonl.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        code = str(row.get("code") or "")
        try:
            raw = downloader(str(row["document_url"]))
            pdf_path = pdf_dir / f"{code}-{row.get('announcement_id','doc')}.pdf"
            pdf_path.write_bytes(raw)
            reader = PdfReader(BytesIO(raw))
            text = "\\n".join(page.extract_text() or "" for page in reader.pages)
            dates = extract_out_date(text)
            enriched_row = {
                **row, **dates,
                "source_pdf_sha256": sha256(raw),
                "source_pdf_bytes": len(raw),
                "source_pdf_pages": len(reader.pages),
                "source_pdf_text_chars": len(text),
                "source_pdf_path": str(pdf_path.relative_to(output)),
                "source_pdf_extraction": "pypdf",
            }
            enriched.append(enriched_row)
        except Exception as exc:
            errors.append({"line": line_no, "code": code, "error": f"{type(exc).__name__}: {exc}"})
            enriched.append({**row, "outDate": None, "outDate_verified": False, "outDate_status": "pdf_fetch_or_extract_failed"})
    jsonl = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\\n" for r in enriched).encode()
    (output / "bse_delisted_candidates_enriched.jsonl").write_bytes(jsonl)
    manifest = {
        "schema": "longxing.bse-delisted-candidate-date-enrichment.v1",
        "input_rows": len(enriched), "rows_with_verified_outDate": sum(r.get("outDate_verified") is True for r in enriched),
        "rows_without_verified_outDate": sum(r.get("outDate_verified") is not True for r in enriched),
        "errors": errors, "source_pdf_hashes": [{"code":r.get("code"),"sha256":r.get("source_pdf_sha256"),"path":r.get("source_pdf_path")} for r in enriched if r.get("source_pdf_sha256")],
        "output_jsonl": {"path":"bse_delisted_candidates_enriched.jsonl","rows":len(enriched),"sha256":sha256(jsonl)},
        "limitation": "Only explicit effective-date wording in official CNINFO PDF text is promoted to outDate; publication dates are never substituted.",
    }
    (output / "bse_delisted_candidate_date_enrichment_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",required=True)
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    report=enrich(Path(args.input),Path(args.output))
    return 0 if not report["errors"] else 1

if __name__=="__main__":
    raise SystemExit(main())
